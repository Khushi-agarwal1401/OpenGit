"""Shared issue/PR ingestion used by webhooks and periodic reconciliation.

Keeping this logic in one place means webhook and polling paths enforce the same
label-history, assignment-verification, and PR-link rules.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import decrypt_token
from app.models.issue import Issue, IssueAssignment, IssueLabel, IssueLabelEvent
from app.models.pull_request import IssuePullRequest, PullRequest
from app.models.repository import Repository
from app.models.user import GithubAccount
from app.models.webhook import GithubWebhookDelivery
from app.services import github_service
from app.services.scoring_service import (
    REASON_AUTHOR_NOT_CONNECTED,
    REASON_NO_PR_LINK,
    _flag_manual_review,
    try_award_points,
)

logger = get_logger(__name__)


def parse_github_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def find_github_account(db: AsyncSession, login: str | None) -> GithubAccount | None:
    if not login:
        return None
    result = await db.execute(
        select(GithubAccount).where(
            func.lower(GithubAccount.github_username) == login.lower()
        )
    )
    return result.scalar_one_or_none()


async def get_repository_by_full_name(
    db: AsyncSession, full_name: str, *, monitored_only: bool = True
) -> Repository | None:
    if not full_name:
        return None
    query = select(Repository).where(func.lower(Repository.full_name) == full_name.lower())
    if monitored_only:
        query = query.where(Repository.is_monitored.is_(True))
    return (await db.execute(query)).scalar_one_or_none()


async def _add_label_event(
    db: AsyncSession,
    *,
    issue_id: uuid.UUID,
    event_type: str,
    label_name: str,
    occurred_at: datetime,
    actor: str | None = None,
    delivery_id: uuid.UUID | None = None,
) -> None:
    """Add a label event, avoiding duplicates from webhook retries/re-syncs."""
    query = select(IssueLabelEvent.id).where(
        IssueLabelEvent.issue_id == issue_id,
        IssueLabelEvent.event_type == event_type,
        IssueLabelEvent.label_name == label_name,
        IssueLabelEvent.occurred_at == occurred_at,
    )
    if delivery_id is not None:
        query = query.where(IssueLabelEvent.webhook_delivery_id == delivery_id)
    if (await db.execute(query)).first() is not None:
        return
    db.add(
        IssueLabelEvent(
            issue_id=issue_id,
            event_type=event_type,
            label_name=label_name,
            actor_github_username=actor,
            occurred_at=occurred_at,
            webhook_delivery_id=delivery_id,
        )
    )


async def backfill_label_events(
    db: AsyncSession,
    *,
    issue: Issue,
    repository: Repository,
    access_token: str,
) -> int:
    """Backfill label history from GitHub's issue events timeline."""
    try:
        raw_events = await github_service.get_issue_events(
            access_token, repository.owner, repository.name, issue.github_issue_number
        )
    except Exception as exc:
        logger.warning(
            "label_history_backfill_failed",
            issue_id=str(issue.id),
            error=str(exc),
        )
        return 0

    added = 0
    for raw in raw_events:
        if raw.get("event") not in ("labeled", "unlabeled"):
            continue
        label_data = raw.get("label") or {}
        label_name = label_data.get("name")
        occurred_at = parse_github_datetime(raw.get("created_at"))
        if not label_name or occurred_at is None:
            continue
        before = (
            await db.execute(
                select(IssueLabelEvent.id).where(
                    IssueLabelEvent.issue_id == issue.id,
                    IssueLabelEvent.event_type == raw["event"],
                    IssueLabelEvent.label_name == label_name,
                    IssueLabelEvent.occurred_at == occurred_at,
                )
            )
        ).first()
        if before is not None:
            continue
        db.add(
            IssueLabelEvent(
                issue_id=issue.id,
                event_type=raw["event"],
                label_name=label_name,
                actor_github_username=(raw.get("actor") or {}).get("login"),
                occurred_at=occurred_at,
            )
        )
        added += 1
    if added:
        await db.flush()
    return added


async def sync_issue_labels(
    db: AsyncSession,
    *,
    issue: Issue,
    labels_data: Iterable[dict],
    occurred_at: datetime,
    actor: str | None = None,
    delivery_id: uuid.UUID | None = None,
    record_events: bool = True,
) -> None:
    incoming = {
        label.get("name", ""): label.get("color")
        for label in labels_data
        if label.get("name")
    }
    existing_result = await db.execute(
        select(IssueLabel).where(IssueLabel.issue_id == issue.id)
    )
    existing = list(existing_result.scalars().all())
    existing_by_name = {label.name: label for label in existing}

    for label in existing:
        if label.name not in incoming:
            await db.delete(label)
            if record_events:
                await _add_label_event(
                    db,
                    issue_id=issue.id,
                    event_type="unlabeled",
                    label_name=label.name,
                    occurred_at=occurred_at,
                    actor=actor,
                    delivery_id=delivery_id,
                )

    for name, color in incoming.items():
        if name in existing_by_name:
            existing_by_name[name].color = color
        else:
            db.add(IssueLabel(issue_id=issue.id, name=name, color=color))
            if record_events:
                await _add_label_event(
                    db,
                    issue_id=issue.id,
                    event_type="labeled",
                    label_name=name,
                    occurred_at=occurred_at,
                    actor=actor,
                    delivery_id=delivery_id,
                )
    await db.flush()


async def sync_assignments(
    db: AsyncSession,
    *,
    issue: Issue,
    assignees_data: Iterable[dict],
    maintainer: str | None = None,
    verified: bool = False,
    source: str = "webhook",
) -> None:
    """Reconcile current assignees with local users who have connected GitHub."""
    incoming_logins = {
        (assignee.get("login") or "").lower(): assignee.get("login")
        for assignee in assignees_data
        if assignee.get("login")
    }

    rows = (
        await db.execute(select(IssueAssignment).where(IssueAssignment.issue_id == issue.id))
    ).scalars().all()

    matched_user_ids: set[uuid.UUID] = set()
    for login_lower, login in incoming_logins.items():
        account = await find_github_account(db, login)
        if account is None:
            continue
        matched_user_ids.add(account.user_id)
        row = next(
            (item for item in rows if item.user_id == account.user_id),
            None,
        )
        if row is None:
            row = IssueAssignment(
                issue_id=issue.id,
                user_id=account.user_id,
                github_username=login,
                assigned_at=_now(),
                is_current=True,
                maintainer_github_username=maintainer,
                verified_at=_now() if verified else None,
                verification_source=source if verified else None,
            )
            db.add(row)
            rows.append(row)
        else:
            row.github_username = login
            row.is_current = True
            row.unassigned_at = None
            row.assigned_at = _now()
            if maintainer:
                row.maintainer_github_username = maintainer
            if verified:
                row.verified_at = _now()
                row.verification_source = source

    for row in rows:
        # Current GitHub assignees that are not connected users stay unlinked.
        if row.user_id not in matched_user_ids and row.is_current:
            row.is_current = False
            row.unassigned_at = _now()
    await db.flush()


async def upsert_issue(
    db: AsyncSession,
    *,
    repository: Repository,
    data: dict,
    access_token: str | None = None,
    delivery: GithubWebhookDelivery | None = None,
    actor: str | None = None,
    backfill_history: bool = True,
) -> Issue:
    """Create or update a local issue from GitHub API/webhook data."""
    issue_number = data.get("number")
    result = await db.execute(
        select(Issue)
        .options(selectinload(Issue.labels), selectinload(Issue.assignments))
        .where(
            Issue.repository_id == repository.id,
            Issue.github_issue_number == issue_number,
        )
    )
    issue = result.scalar_one_or_none()
    created = issue is None
    if issue is None:
        issue = Issue(
            repository_id=repository.id,
            github_issue_id=data.get("id") or 0,
            github_issue_number=issue_number,
            title=data.get("title") or "",
            state=data.get("state") or "open",
            github_url=data.get("html_url") or f"https://github.com/{repository.full_name}/issues/{issue_number}",
        )
        db.add(issue)
        await db.flush()

    issue.title = data.get("title") or issue.title
    issue.body = data.get("body", issue.body)
    issue.state = data.get("state") or issue.state
    issue.github_url = data.get("html_url") or issue.github_url
    issue.author_github_username = (data.get("user") or {}).get("login") or issue.author_github_username
    issue.created_at = parse_github_datetime(data.get("created_at")) or issue.created_at
    issue.updated_at = parse_github_datetime(data.get("updated_at")) or issue.updated_at
    issue.closed_at = parse_github_datetime(data.get("closed_at")) or issue.closed_at
    assignees = data.get("assignees") or []
    if not assignees and data.get("assignee"):
        assignees = [data["assignee"]]
    issue.is_assigned = bool(assignees)
    issue.assignee_github_username = (
        assignees[0].get("login")
        if assignees and isinstance(assignees[0], dict)
        else None
    )

    occurred_at = (
        parse_github_datetime(data.get("updated_at"))
        or issue.updated_at
        or _now()
    )
    await sync_issue_labels(
        db,
        issue=issue,
        labels_data=data.get("labels") or [],
        occurred_at=_aware(occurred_at) or _now(),
        actor=actor or (data.get("user") or {}).get("login"),
        delivery_id=delivery.id if delivery else None,
        record_events=not created,
    )

    if created:
        # Record the initial label set. This is necessarily approximate because
        # GitHub does not expose per-label timestamps on the issue object.
        initial_time = _aware(issue.created_at) or _aware(issue.updated_at) or _now()
        existing_events = (
            await db.execute(
                select(IssueLabelEvent.id).where(IssueLabelEvent.issue_id == issue.id)
            )
        ).first()
        if existing_events is None:
            for label in (data.get("labels") or []):
                if label.get("name"):
                    await _add_label_event(
                        db,
                        issue_id=issue.id,
                        event_type="labeled",
                        label_name=label["name"],
                        occurred_at=initial_time,
                        actor=issue.author_github_username,
                        delivery_id=delivery.id if delivery else None,
                    )

    await sync_assignments(
        db,
        issue=issue,
        assignees_data=assignees,
        maintainer=actor,
        verified=False,
        source="webhook" if delivery else "sync",
    )

    # A full label history is required to score old merges correctly. Backfill
    # it once, when possible, for newly discovered issues or missing histories.
    if access_token and backfill_history:
        event_count = (
            await db.execute(
                select(func.count(IssueLabelEvent.id)).where(
                    IssueLabelEvent.issue_id == issue.id
                )
            )
        ).scalar_one()
        if created or int(event_count or 0) <= len(data.get("labels") or []):
            await backfill_label_events(
                db,
                issue=issue,
                repository=repository,
                access_token=access_token,
            )

    await db.flush()
    return issue


async def upsert_pull_request(
    db: AsyncSession,
    *,
    repository: Repository,
    data: dict,
) -> PullRequest:
    pr_number = data.get("number")
    result = await db.execute(
        select(PullRequest).where(
            PullRequest.repository_id == repository.id,
            PullRequest.github_pr_number == pr_number,
        )
    )
    pr = result.scalar_one_or_none()
    merged = bool(data.get("merged") or data.get("merged_at"))
    author_login = (data.get("user") or {}).get("login")
    author_account = await find_github_account(db, author_login)
    pr_labels = [
        lbl.get("name") if isinstance(lbl, dict) else str(lbl)
        for lbl in (data.get("labels") or [])
        if (lbl.get("name") if isinstance(lbl, dict) else lbl)
    ]

    if pr is None:
        pr = PullRequest(
            repository_id=repository.id,
            github_pr_id=data.get("id") or 0,
            github_pr_number=pr_number,
            title=data.get("title") or "",
            body=data.get("body"),
            state="merged" if merged else (data.get("state") or "open"),
            github_url=data.get("html_url") or f"https://github.com/{repository.full_name}/pull/{pr_number}",
            author_id=author_account.user_id if author_account else None,
            author_github_username=author_login,
            is_merged=merged,
            merged_at=parse_github_datetime(data.get("merged_at")),
            merged_by_github_username=(data.get("merged_by") or {}).get("login"),
            labels=pr_labels,
            created_at=parse_github_datetime(data.get("created_at")),
            updated_at=parse_github_datetime(data.get("updated_at")),
        )
        db.add(pr)
        await db.flush()
    else:
        pr.title = data.get("title") or pr.title
        pr.body = data.get("body", pr.body)
        pr.state = "merged" if merged else (data.get("state") or pr.state)
        pr.github_url = data.get("html_url") or pr.github_url
        pr.is_merged = merged or pr.is_merged
        pr.merged_at = parse_github_datetime(data.get("merged_at")) or pr.merged_at
        pr.merged_by_github_username = (
            (data.get("merged_by") or {}).get("login") or pr.merged_by_github_username
        )
        if "labels" in data:
            pr.labels = pr_labels
        pr.created_at = parse_github_datetime(data.get("created_at")) or pr.created_at
        pr.updated_at = parse_github_datetime(data.get("updated_at")) or pr.updated_at
        if author_login:
            pr.author_github_username = author_login
        if author_account and not pr.author_id:
            pr.author_id = author_account.user_id

    await db.flush()
    return pr


async def link_pr_to_issues(
    db: AsyncSession,
    *,
    repository: Repository,
    pr: PullRequest,
    access_token: str | None = None,
) -> list[Issue]:
    """Create validated issue links from closing keywords in the PR text."""
    text = f"{pr.title}\n{pr.body or ''}"
    linked: list[Issue] = []

    for issue_number, pattern in github_service.extract_issue_links_from_text(text):
        issue = (
            await db.execute(
                select(Issue).where(
                    Issue.repository_id == repository.id,
                    Issue.github_issue_number == issue_number,
                )
            )
        ).scalar_one_or_none()

        if issue is None and access_token:
            try:
                raw_issue = await github_service.get_issue(
                    access_token, repository.owner, repository.name, issue_number
                )
                issue = await upsert_issue(
                    db,
                    repository=repository,
                    data=raw_issue,
                    access_token=access_token,
                    actor=None,
                )
            except Exception as exc:
                logger.warning(
                    "linked_issue_fetch_failed",
                    repo=repository.full_name,
                    issue_number=issue_number,
                    error=str(exc),
                )
        if issue is not None:
            linked.append(issue)
            await _ensure_issue_pr_link(db, issue=issue, pr=pr, source="body", pattern=pattern)

    for owner, repo_name, issue_number, pattern in github_service.extract_cross_repo_links(text):
        other_repo = await get_repository_by_full_name(db, f"{owner}/{repo_name}")
        if other_repo is None:
            logger.info(
                "cross_repo_link_unmonitored",
                repo=f"{owner}/{repo_name}",
                issue_number=issue_number,
            )
            continue
        issue = (
            await db.execute(
                select(Issue).where(
                    Issue.repository_id == other_repo.id,
                    Issue.github_issue_number == issue_number,
                )
            )
        ).scalar_one_or_none()
        if issue is not None:
            linked.append(issue)
            await _ensure_issue_pr_link(db, issue=issue, pr=pr, source="body", pattern=pattern)

    await db.flush()
    return linked


async def _ensure_issue_pr_link(
    db: AsyncSession,
    *,
    issue: Issue,
    pr: PullRequest,
    source: str,
    pattern: str,
) -> None:
    existing = (
        await db.execute(
            select(IssuePullRequest.id).where(
                IssuePullRequest.issue_id == issue.id,
                IssuePullRequest.pull_request_id == pr.id,
            )
        )
    ).first()
    if existing is None:
        db.add(
            IssuePullRequest(
                issue_id=issue.id,
                pull_request_id=pr.id,
                link_source=source,
                link_pattern=pattern,
            )
        )
        await db.flush()


async def evaluate_merged_pr(db: AsyncSession, pr: PullRequest) -> None:
    """Award points for every valid linked issue, or flag for manual review."""
    if not pr.is_merged:
        return

    links = (
        await db.execute(
            select(IssuePullRequest).where(IssuePullRequest.pull_request_id == pr.id)
        )
    ).scalars().all()

    if not links:
        await _flag_manual_review(
            db,
            pr_id=pr.id,
            reason=REASON_NO_PR_LINK,
            details="Merged PR has no closing-keyword link to an issue.",
        )
        return

    if pr.author_id is None:
        await _flag_manual_review(
            db,
            pr_id=pr.id,
            reason=REASON_AUTHOR_NOT_CONNECTED,
            details=f"PR author @{pr.author_github_username or 'unknown'} has not connected GitHub.",
        )
        return

    for link in links:
        issue = (
            await db.execute(
                select(Issue)
                .options(selectinload(Issue.labels))
                .where(Issue.id == link.issue_id)
            )
        ).scalar_one_or_none()
        if issue is None:
            continue
        await try_award_points(
            db,
            pull_request=pr,
            issue=issue,
            contributor_user_id=pr.author_id,
        )


async def process_issue_webhook(
    db: AsyncSession,
    *,
    repository: Repository,
    payload: dict,
    delivery: GithubWebhookDelivery,
) -> Issue | None:
    action = payload.get("action")
    issue_data = payload.get("issue") or {}
    if action == "deleted":
        return None

    sender = (payload.get("sender") or {}).get("login")
    account = await find_github_account(db, sender)
    access_token = None
    if account is not None:
        try:
            access_token = decrypt_token(account.access_token_encrypted)
        except Exception:
            access_token = None

    issue = await upsert_issue(
        db,
        repository=repository,
        data=issue_data,
        access_token=access_token,
        delivery=delivery,
        actor=sender,
    )

    if action in ("assigned", "unassigned"):
        assignee_login = ((payload.get("assignee") or {}).get("login") or "")
        assignee_account = await find_github_account(db, assignee_login)
        maintainer = sender if sender and sender.lower() != assignee_login.lower() else None

        verified = False
        if action == "assigned" and assignee_account is not None:
            try:
                token = decrypt_token(assignee_account.access_token_encrypted)
                latest = await github_service.get_issue(
                    token, repository.owner, repository.name, issue.github_issue_number
                )
                current_assignees = {
                    (a.get("login") or "").lower() for a in (latest.get("assignees") or [])
                }
                verified = assignee_login.lower() in current_assignees
                if not verified:
                    await _flag_manual_review(
                        db,
                        issue_id=issue.id,
                        reason="assignment_verification_failed",
                        details="GitHub API did not confirm the assignment.",
                    )
            except Exception as exc:
                logger.warning(
                    "assignment_verification_error",
                    issue_id=str(issue.id),
                    error=str(exc),
                )
                await _flag_manual_review(
                    db,
                    issue_id=issue.id,
                    reason="assignment_unverified",
                    details="Could not verify assignment with the GitHub API; webhook data was stored.",
                )

        if assignee_account is not None:
            await sync_assignments(
                db,
                issue=issue,
                assignees_data=issue_data.get("assignees") or [],
                maintainer=maintainer,
                verified=verified,
                source="webhook+api" if verified else "webhook",
            )

    return issue


async def process_pull_request_webhook(
    db: AsyncSession,
    *,
    repository: Repository,
    payload: dict,
    delivery: GithubWebhookDelivery,
) -> PullRequest:
    pr_data = payload.get("pull_request") or {}
    pr = await upsert_pull_request(db, repository=repository, data=pr_data)

    author_account = await find_github_account(db, (pr_data.get("user") or {}).get("login"))
    access_token = None
    if author_account is not None:
        try:
            access_token = decrypt_token(author_account.access_token_encrypted)
        except Exception:
            access_token = None

    await link_pr_to_issues(
        db,
        repository=repository,
        pr=pr,
        access_token=access_token,
    )

    action = payload.get("action")
    if action in ("closed", "edited", "opened", "reopened") and pr.is_merged:
        await evaluate_merged_pr(db, pr)
    return pr
