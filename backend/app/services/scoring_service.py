"""
Points and scoring engine.

This module contains the authoritative logic for awarding points.
All rules described in the spec are enforced here and in tests.

Design invariants:
- Points come from maintainer-applied GitHub labels ONLY.
- AI difficulty estimates NEVER trigger point awards.
- One award per issue, enforced by DB unique constraint + INSERT ON CONFLICT.
- Program year is resolved from the repository mapping, never external input.
- Historical awards are immutable: changing rules does not alter snapshots.
"""
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.db.atomic import insert_ignore_returning
from app.models.award import ManualReviewFlag, PointAward
from app.models.issue import Issue, IssueLabel, IssueLabelEvent
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.pull_request import IssuePullRequest, PullRequest
from app.models.repository import Repository

logger = get_logger(__name__)

# Maintainer labels that represent difficulty levels (normalized).
DIFFICULTY_LEVELS = {"level 1", "level 2", "level 3", "easy", "medium", "hard"}
_LEVEL_PATTERN = re.compile(r"^level[\s:_-]*([123])$", re.IGNORECASE)
_DIFFICULTY_TO_CANONICAL_LEVEL = {
    "easy": "level 1",
    "medium": "level 2",
    "hard": "level 3",
}
_CANONICAL_TO_DIFFICULTY_WORD = {v: k for k, v in _DIFFICULTY_TO_CANONICAL_LEVEL.items()}

# Manual-review reason codes shared with the ingestion layer.
REASON_NO_PR_LINK = "no_pr_link"
REASON_AUTHOR_NOT_CONNECTED = "pr_author_not_registered"


def normalize_label(label: str) -> str:
    """Trim whitespace, lowercase, and canonicalize compact level variants."""
    cleaned = label.strip().lower()
    match = _LEVEL_PATTERN.match(cleaned)
    if match:
        return f"level {match.group(1)}"
    return cleaned


def _extract_difficulty_labels(label_names: list[str]) -> set[str]:
    """Return only normalized labels that match difficulty level patterns."""
    return {normalize_label(label) for label in label_names if normalize_label(label) in DIFFICULTY_LEVELS}


async def resolve_authoritative_difficulty(
    db: AsyncSession,
    issue_id: uuid.UUID,
    at_time: datetime,
    current_labels: list[str],
    history_synced_at: datetime | None = None,
    pr_labels: list[str] | None = None,
) -> tuple[Optional[str], str]:
    """
    Determine the authoritative difficulty label at a point in time.

    The immutable label event log is authoritative because labels can be
    changed after a PR is merged. Current issue labels—and, when the issue
    never carried a difficulty label, maintainer-applied GitHub PR labels—are
    used as fallbacks.

    Returns ``(difficulty_label_or_None, reason_code)`` where reason_code is
    one of ``ok``, ``no_label``, ``conflicting_labels``, ``ambiguous_history``.
    """
    result = await db.execute(
        select(IssueLabelEvent)
        .where(
            IssueLabelEvent.issue_id == issue_id,
            IssueLabelEvent.occurred_at <= at_time,
        )
        .order_by(IssueLabelEvent.occurred_at, IssueLabelEvent.id)
    )
    events = result.scalars().all()

    effective: set[str] = set()
    had_difficulty_event = False
    for event in events:
        normalized = normalize_label(event.label_name)
        if normalized in DIFFICULTY_LEVELS:
            had_difficulty_event = True
        if event.event_type == "labeled":
            effective.add(normalized)
        elif event.event_type == "unlabeled":
            effective.discard(normalized)

    history_difficulty = effective.intersection(DIFFICULTY_LEVELS)

    if events:
        if len(history_difficulty) == 1:
            return history_difficulty.pop(), "ok"
        if len(history_difficulty) > 1:
            return None, "conflicting_labels"
        # Respect explicit removal of a difficulty label before merge.
        if had_difficulty_event:
            return None, "no_label"
        pr_difficulty = _extract_difficulty_labels(pr_labels or [])
        if len(pr_difficulty) == 1:
            return pr_difficulty.pop(), "ok"
        if len(pr_difficulty) > 1:
            return None, "conflicting_labels"
        return None, "no_label"

    # No event history. If tracking began only after the merge, we cannot
    # reconstruct which labels applied then.
    if history_synced_at is not None and at_time < history_synced_at:
        logger.warning(
            "label_history_started_after_merge",
            issue_id=str(issue_id),
            merge_time=at_time.isoformat(),
            history_started=history_synced_at.isoformat(),
        )
        return None, "ambiguous_history"

    current_difficulty = _extract_difficulty_labels(current_labels)
    if len(current_difficulty) == 1:
        return current_difficulty.pop(), "ok"
    if len(current_difficulty) > 1:
        return None, "conflicting_labels"

    pr_difficulty = _extract_difficulty_labels(pr_labels or [])
    if len(pr_difficulty) == 1:
        return pr_difficulty.pop(), "ok"
    if len(pr_difficulty) > 1:
        return None, "conflicting_labels"
    return None, "no_label"


async def try_award_points(
    db: AsyncSession,
    pull_request: PullRequest,
    issue: Issue,
    contributor_user_id: uuid.UUID,
) -> Optional[PointAward]:
    """
    Attempt to award points for a merged, linked PR.

    The insert is atomic (ON CONFLICT DO NOTHING on point_awards.issue_id), so
    concurrent webhook deliveries cannot create duplicate awards. The caller
    owns the surrounding transaction and must commit it.
    """
    if not pull_request.is_merged or pull_request.merged_at is None:
        logger.info("skip_award_pr_not_merged", pr_id=str(pull_request.id))
        return None

    if pull_request.author_id != contributor_user_id:
        logger.warning(
            "skip_award_author_mismatch",
            pr_id=str(pull_request.id),
            pr_author=str(pull_request.author_id),
            requester=str(contributor_user_id),
        )
        await _flag_manual_review(
            db,
            issue_id=issue.id,
            pr_id=pull_request.id,
            reason="pr_author_mismatch",
        )
        return None

    if pull_request.repository_id != issue.repository_id:
        await _flag_manual_review(
            db,
            issue_id=issue.id,
            pr_id=pull_request.id,
            reason="repository_mismatch",
        )
        return None

    # A PR may only award points for an issue it is explicitly linked to.
    link_result = await db.execute(
        select(IssuePullRequest).where(
            IssuePullRequest.issue_id == issue.id,
            IssuePullRequest.pull_request_id == pull_request.id,
        )
    )
    link = link_result.scalar_one_or_none()
    if link is None:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason="no_pr_link"
        )
        return None
    if link.validation_status != "valid":
        await _flag_manual_review(
            db,
            issue_id=issue.id,
            pr_id=pull_request.id,
            reason=f"ambiguous_pr_link:{link.validation_status}",
        )
        return None

    repo_result = await db.execute(
        select(Repository).where(Repository.id == issue.repository_id)
    )
    repository = repo_result.scalar_one_or_none()
    if repository is None or not repository.is_monitored:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason="repo_not_configured"
        )
        return None

    py_result = await db.execute(
        select(ProgramYear)
        .options()
        .where(ProgramYear.id == repository.program_year_id)
    )
    program_year = py_result.scalar_one_or_none()
    if program_year is None:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason="repo_not_configured"
        )
        return None

    program_result = await db.execute(
        select(Program).where(Program.id == program_year.program_id)
    )
    program = program_result.scalar_one_or_none()
    if program is None or not program.is_active:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason="unsupported_program"
        )
        return None

    # Always read labels from the database rather than relying on a possibly
    # stale relationship loaded by a caller.
    labels_result = await db.execute(
        select(IssueLabel.name).where(IssueLabel.issue_id == issue.id)
    )
    current_label_names = list(labels_result.scalars().all())

    difficulty_label, reason = await resolve_authoritative_difficulty(
        db=db,
        issue_id=issue.id,
        at_time=pull_request.merged_at,
        current_labels=current_label_names,
        history_synced_at=issue.label_history_synced_at,
        pr_labels=getattr(pull_request, "labels", None),
    )

    if reason != "ok" or difficulty_label is None:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason=reason
        )
        logger.info(
            "skip_award_bad_label",
            issue_id=str(issue.id),
            reason=reason,
        )
        return None

    rule_result = await db.execute(
        select(ScoringRule).where(ScoringRule.program_year_id == program_year.id)
    )
    rules_by_level = {
        normalize_label(r.difficulty_level): r
        for r in rule_result.scalars().all()
    }
    scoring_rule = rules_by_level.get(difficulty_label)
    if scoring_rule is None:
        alias = _DIFFICULTY_TO_CANONICAL_LEVEL.get(
            difficulty_label
        ) or _CANONICAL_TO_DIFFICULTY_WORD.get(difficulty_label)
        if alias:
            scoring_rule = rules_by_level.get(alias)
    if scoring_rule is None:
        await _flag_manual_review(
            db, issue_id=issue.id, pr_id=pull_request.id, reason="no_scoring_rule"
        )
        return None

    award_id = uuid.uuid4()
    stmt = insert_ignore_returning(
        PointAward,
        {
            "id": award_id,
            "issue_id": issue.id,
            "pull_request_id": pull_request.id,
            "user_id": contributor_user_id,
            "program_id": program.id,
            "program_year_id": program_year.id,
            "scoring_rule_id": scoring_rule.id,
            "difficulty_label": difficulty_label,
            "points_awarded": scoring_rule.points,
        },
        conflict_columns=["issue_id"],
        dialect_name=db.get_bind().dialect.name,
    )
    try:
        result = await db.execute(stmt)
        inserted_id = result.scalar_one_or_none()
    except IntegrityError:
        # Defensive fallback for databases without ON CONFLICT support.
        await db.rollback()
        logger.info(
            "skip_award_duplicate",
            issue_id=str(issue.id),
            msg="issue already has an award",
        )
        return None

    if inserted_id is None:
        logger.info(
            "skip_award_duplicate",
            issue_id=str(issue.id),
            msg="issue already has an award (concurrent delivery?)",
        )
        return None

    await db.flush()
    awarded = await db.get(PointAward, inserted_id)

    # Resolve any stale pending label/link review flags for this issue/PR.
    stale_flags = (
        await db.execute(
            select(ManualReviewFlag).where(
                ManualReviewFlag.status == "pending",
                or_(
                    ManualReviewFlag.issue_id == issue.id,
                    ManualReviewFlag.pull_request_id == pull_request.id,
                ),
            )
        )
    ).scalars().all()
    if stale_flags:
        now = datetime.now(timezone.utc)
        for flag in stale_flags:
            flag.status = "resolved"
            flag.resolved_at = now

    logger.info(
        "points_awarded",
        issue_id=str(issue.id),
        pr_id=str(pull_request.id),
        user_id=str(contributor_user_id),
        points=scoring_rule.points,
        label=difficulty_label,
    )
    return awarded


async def evaluate_merged_pull_request(
    db: AsyncSession,
    pull_request: PullRequest,
    contributor_user_id: uuid.UUID | None,
) -> list[PointAward]:
    """Evaluate every issue linked to a merged PR.

    A merged PR with no linked issue is explicitly flagged for manual review,
    never silently awarded.
    """
    if not pull_request.is_merged or pull_request.merged_at is None:
        return []
    if contributor_user_id is None:
        await _flag_manual_review(
            db, pr_id=pull_request.id, reason="pr_author_not_registered"
        )
        return []

    links_result = await db.execute(
        select(IssuePullRequest).where(
            IssuePullRequest.pull_request_id == pull_request.id
        )
    )
    links = links_result.scalars().all()
    if not links:
        await _flag_manual_review(db, pr_id=pull_request.id, reason="no_pr_link")
        return []

    awards: list[PointAward] = []
    for link in links:
        issue_result = await db.execute(select(Issue).where(Issue.id == link.issue_id))
        issue = issue_result.scalar_one_or_none()
        if issue is None:
            await _flag_manual_review(
                db, pr_id=pull_request.id, reason="linked_issue_missing"
            )
            continue
        award = await try_award_points(
            db=db,
            pull_request=pull_request,
            issue=issue,
            contributor_user_id=contributor_user_id,
        )
        if award is not None:
            awards.append(award)
    return awards


async def _flag_manual_review(
    db: AsyncSession,
    issue_id: uuid.UUID | None = None,
    pr_id: uuid.UUID | None = None,
    reason: str = "unknown",
    details: str | None = None,
) -> ManualReviewFlag:
    """Create at most one pending flag for the same subject and reason."""
    existing_result = await db.execute(
        select(ManualReviewFlag).where(
            ManualReviewFlag.issue_id == issue_id,
            ManualReviewFlag.pull_request_id == pr_id,
            ManualReviewFlag.reason == reason,
            ManualReviewFlag.status == "pending",
        )
    )
    existing = existing_result.scalar_one_or_none()
    if existing is not None:
        return existing

    flag = ManualReviewFlag(
        issue_id=issue_id,
        pull_request_id=pr_id,
        reason=reason,
        details=details,
    )
    db.add(flag)
    await db.flush()
    return flag


def flag_manual_review(*args, **kwargs):
    """Public alias for ingestion code."""
    return _flag_manual_review(*args, **kwargs)


async def award_points_manually(
    db: AsyncSession,
    *,
    issue: Issue,
    pull_request: PullRequest,
    difficulty_label: str,
    reviewed_by_id: uuid.UUID | None,
    note: str | None = None,
) -> PointAward:
    """Award points after a maintainer resolves an ambiguous review.

    The administrator may only choose a difficulty label that already exists on
    the issue. This keeps the "maintainer label" rule intact while letting a
    human resolve conflicting or ambiguous labels and links. The award is still
    attributed to the PR author and still enforces one award per issue.
    """
    normalized = normalize_label(difficulty_label)
    if normalized not in DIFFICULTY_LEVELS:
        raise ValueError("difficulty_label must be 'level 1', 'level 2', or 'level 3'")

    label_result = await db.execute(
        select(IssueLabel.name).where(IssueLabel.issue_id == issue.id)
    )
    labels = {normalize_label(name) for name in label_result.scalars().all()}
    if normalized not in labels:
        raise ValueError(
            "The selected difficulty label is not present on the issue. "
            "A maintainer must add it on GitHub first."
        )

    if not pull_request.is_merged or pull_request.merged_at is None:
        raise ValueError("Points can only be awarded for a merged pull request.")
    if pull_request.repository_id != issue.repository_id:
        raise ValueError("The pull request and issue must be in the same repository.")
    if pull_request.author_id is None:
        raise ValueError("The pull request author has not signed in to this tracker.")

    repository = (
        await db.execute(select(Repository).where(Repository.id == issue.repository_id))
    ).scalar_one_or_none()
    if repository is None or not repository.is_monitored:
        raise ValueError("The issue's repository is not monitored by this tracker.")

    program_year = (
        await db.execute(
            select(ProgramYear).where(ProgramYear.id == repository.program_year_id)
        )
    ).scalar_one_or_none()
    if program_year is None:
        raise ValueError("The repository is not mapped to a program year.")
    program = (
        await db.execute(select(Program).where(Program.id == program_year.program_id))
    ).scalar_one_or_none()
    if program is None or not program.is_active:
        raise ValueError("The repository belongs to an inactive or missing program.")

    all_rules = {
        normalize_label(r.difficulty_level): r
        for r in (
            await db.execute(
                select(ScoringRule).where(ScoringRule.program_year_id == program_year.id)
            )
        ).scalars().all()
    }
    scoring_rule = all_rules.get(normalized) or all_rules.get(
        _DIFFICULTY_TO_CANONICAL_LEVEL.get(normalized, "")
    ) or all_rules.get(
        _CANONICAL_TO_DIFFICULTY_WORD.get(normalized, "")
    )
    if scoring_rule is None:
        raise ValueError("No scoring rule exists for that label in this program year.")

    existing = (
        await db.execute(select(PointAward).where(PointAward.issue_id == issue.id))
    ).scalar_one_or_none()
    if existing is not None:
        raise ValueError("This issue already has an award; awards are immutable.")

    link = (
        await db.execute(
            select(IssuePullRequest).where(
                IssuePullRequest.issue_id == issue.id,
                IssuePullRequest.pull_request_id == pull_request.id,
            )
        )
    ).scalar_one_or_none()
    if link is None:
        link = IssuePullRequest(
            issue_id=issue.id,
            pull_request_id=pull_request.id,
            link_source="manual",
            validation_status="valid",
            validated_at=datetime.now(timezone.utc),
        )
        db.add(link)
    else:
        link.validation_status = "valid"
        link.validated_at = datetime.now(timezone.utc)
    await db.flush()

    award_id = uuid.uuid4()
    stmt = insert_ignore_returning(
        PointAward,
        {
            "id": award_id,
            "issue_id": issue.id,
            "pull_request_id": pull_request.id,
            "user_id": pull_request.author_id,
            "program_id": program.id,
            "program_year_id": program_year.id,
            "scoring_rule_id": scoring_rule.id,
            "difficulty_label": normalized,
            "points_awarded": scoring_rule.points,
            "award_note": note,
        },
        conflict_columns=["issue_id"],
        dialect_name=db.get_bind().dialect.name,
    )
    result = await db.execute(stmt)
    inserted_id = result.scalar_one_or_none()
    if inserted_id is None:
        raise ValueError("This issue already has an award; awards are immutable.")

    await db.flush()
    awarded = await db.get(PointAward, inserted_id)

    flags = (
        await db.execute(
            select(ManualReviewFlag).where(
                ManualReviewFlag.issue_id == issue.id,
                ManualReviewFlag.status == "pending",
            )
        )
    ).scalars().all()
    now = datetime.now(timezone.utc)
    for flag in flags:
        flag.status = "resolved"
        flag.reviewed_by_id = reviewed_by_id
        flag.resolved_at = now

    return awarded


async def get_user_points_summary(
    db: AsyncSession,
    user_id: uuid.UUID,
    program_slug: str | None = None,
    year: int | None = None,
) -> list[dict]:
    """Per-program-year totals. NSOC and WOCS are never combined."""
    query = (
        select(
            Program.slug.label("program_slug"),
            Program.name.label("program_name"),
            ProgramYear.year.label("program_year"),
            ProgramYear.label.label("year_label"),
            func.sum(PointAward.points_awarded).label("total_points"),
            func.count(PointAward.id).label("contributions"),
        )
        .join(Program, Program.id == PointAward.program_id)
        .join(ProgramYear, ProgramYear.id == PointAward.program_year_id)
        .where(PointAward.user_id == user_id)
    )
    if program_slug:
        query = query.where(func.lower(Program.slug) == program_slug.lower())
    if year is not None:
        query = query.where(ProgramYear.year == year)
    result = await db.execute(
        query.group_by(Program.slug, Program.name, ProgramYear.year, ProgramYear.label)
        .order_by(Program.slug, ProgramYear.year)
    )
    rows = result.mappings().all()
    return [
        {
            "program_slug": row["program_slug"],
            "program_name": row["program_name"],
            "program_year": int(row["program_year"]),
            "year_label": row["year_label"],
            "total_points": int(row["total_points"] or 0),
            "contributions": int(row["contributions"] or 0),
        }
        for row in rows
    ]
