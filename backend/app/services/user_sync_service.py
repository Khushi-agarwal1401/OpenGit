"""Automatic per-user GitHub contribution reconciliation across NSOC & WOCS repos.

Runs automatically on GitHub OAuth sign-up/login, on initial dashboard load if
not yet synced, and after official website discovery syncs. Uses GitHub's
search API so a contributor's PRs and assignments across 100+ monitored
repositories are discovered and scored in seconds.
"""
import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.security import decrypt_token
from app.db.base import AsyncSessionLocal
from app.models.issue import Issue, IssueAssignment
from app.models.project import SyncRun
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.services import github_service
from app.services.contribution_service import (
    evaluate_merged_pr,
    link_pr_to_issues,
    sync_assignments,
    upsert_issue,
    upsert_pull_request,
)

logger = get_logger(__name__)

_user_sync_locks: dict[uuid.UUID, asyncio.Lock] = {}


def _get_user_lock(user_id: uuid.UUID) -> asyncio.Lock:
    lock = _user_sync_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _user_sync_locks[user_id] = lock
    return lock


async def get_user_active_repo_ids(
    db: AsyncSession, user_id: uuid.UUID
) -> set[uuid.UUID]:
    """Return monitored repository IDs where the user has PRs or assignments."""
    pr_repos = select(PullRequest.repository_id).where(PullRequest.author_id == user_id)
    assigned_repos = (
        select(Issue.repository_id)
        .join(IssueAssignment, IssueAssignment.issue_id == Issue.id)
        .where(IssueAssignment.user_id == user_id)
    )
    rows = (await db.execute(union(pr_repos, assigned_repos))).scalars().all()
    return set(rows)


async def sync_open_issues_for_repos(
    db: AsyncSession,
    *,
    repo_ids: set[uuid.UUID],
    access_token: str | None,
    max_pages: int = 1,
) -> int:
    """Fetch and upsert open issues for the specified monitored repositories."""
    if not repo_ids:
        return 0
    repos = (
        await db.execute(
            select(Repository).where(
                Repository.id.in_(repo_ids),
                Repository.is_monitored.is_(True),
            )
        )
    ).scalars().all()
    if not repos:
        return 0

    sem = asyncio.Semaphore(8)

    async def _fetch_repo_issues(repo: Repository) -> tuple[Repository, list[dict]]:
        async with sem:
            try:
                items = await github_service.fetch_open_issues(
                    access_token,
                    repo.owner,
                    repo.name,
                    max_pages=max_pages,
                )
                return repo, items
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "repo_open_issues_fetch_failed",
                    repo=repo.full_name,
                    error=str(exc),
                )
                return repo, []

    results = await asyncio.gather(*[_fetch_repo_issues(repo) for repo in repos])
    synced_count = 0
    for repo, items in results:
        for item in items:
            await upsert_issue(
                db,
                repository=repo,
                data=item,
                access_token=access_token,
                backfill_history=False,
            )
            synced_count += 1
        repo.last_synced_at = datetime.now(timezone.utc)
    await db.flush()
    return synced_count


async def sync_user_project_open_issues(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    my_projects: bool = True,
    repository_id: uuid.UUID | None = None,
    max_pages: int = 1,
) -> dict[str, int]:
    """On-demand sync of open issues for projects the user is working on."""
    gh_account = (
        await db.execute(select(GithubAccount).where(GithubAccount.user_id == user_id))
    ).scalar_one_or_none()
    access_token: str | None = None
    if gh_account is not None:
        try:
            access_token = decrypt_token(gh_account.access_token_encrypted)
        except Exception:  # noqa: BLE001
            access_token = None

    if repository_id is not None:
        target_ids = {repository_id}
    elif my_projects:
        target_ids = await get_user_active_repo_ids(db, user_id)
    else:
        monitored_ids = (
            await db.execute(select(Repository.id).where(Repository.is_monitored.is_(True)))
        ).scalars().all()
        target_ids = set(monitored_ids[:25])

    open_synced = await sync_open_issues_for_repos(
        db,
        repo_ids=target_ids,
        access_token=access_token,
        max_pages=max_pages,
    )
    await db.commit()
    return {
        "repositories_synced": len(target_ids),
        "open_issues_synced": open_synced,
    }


async def reconcile_user_contributions(
    db: AsyncSession, user_id: uuid.UUID
) -> dict[str, Any]:
    """Fetch and reconcile all GitHub PRs and open assignments for a user."""
    lock = _get_user_lock(user_id)
    async with lock:
        user = (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()
        if user is None:
            return {"prs_synced": 0, "prs_merged": 0, "projects_matched": 0, "issues_assigned": 0}

        gh_account = (
            await db.execute(
                select(GithubAccount).where(GithubAccount.user_id == user_id)
            )
        ).scalar_one_or_none()
        if gh_account is None:
            return {"prs_synced": 0, "prs_merged": 0, "projects_matched": 0, "issues_assigned": 0}

        try:
            access_token = decrypt_token(gh_account.access_token_encrypted)
        except Exception:  # noqa: BLE001
            access_token = None

        monitored = (
            await db.execute(
                select(Repository).where(Repository.is_monitored.is_(True))
            )
        ).scalars().all()
        repo_by_full_name = {repo.full_name.lower(): repo for repo in monitored}
        if not repo_by_full_name:
            return {"prs_synced": 0, "prs_merged": 0, "projects_matched": 0, "issues_assigned": 0}

        username = gh_account.github_username
        try:
            pr_search_items = await github_service.search_user_pull_requests(
                access_token, username
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "user_pr_search_failed",
                username=username,
                error=str(exc),
            )
            return {"prs_synced": 0, "prs_merged": 0, "projects_matched": 0, "issues_assigned": 0}

        matched_pr_items: list[tuple[Repository, dict]] = []
        for item in pr_search_items:
            repo_url = item.get("repository_url") or ""
            full_name = repo_url.replace("https://api.github.com/repos/", "").lower()
            repo = repo_by_full_name.get(full_name)
            if repo is not None:
                matched_pr_items.append((repo, item))

        # Fetch full PR payloads concurrently for exact merged / merged_by fields
        sem = asyncio.Semaphore(10)

        async def _fetch_full_pr(repo: Repository, item: dict) -> tuple[Repository, dict]:
            number = item.get("number")
            async with sem:
                try:
                    full_pr = await github_service.get_pull_request(
                        access_token, repo.owner, repo.name, int(number)
                    )
                    return repo, full_pr
                except Exception:  # noqa: BLE001
                    pr_meta = item.get("pull_request") or {}
                    merged_at = pr_meta.get("merged_at")
                    return repo, {
                        "id": item.get("id") or 0,
                        "number": number,
                        "title": item.get("title") or "",
                        "body": item.get("body"),
                        "state": item.get("state") or "open",
                        "html_url": item.get("html_url"),
                        "user": item.get("user") or {"login": username},
                        "merged": bool(merged_at),
                        "merged_at": merged_at,
                        "created_at": item.get("created_at"),
                        "updated_at": item.get("updated_at"),
                    }

        detailed_prs = await asyncio.gather(
            *[_fetch_full_pr(repo, item) for repo, item in matched_pr_items]
        )

        prs_merged = 0
        matched_repo_ids: set[uuid.UUID] = set()
        for repo, pr_data in detailed_prs:
            pr = await upsert_pull_request(db, repository=repo, data=pr_data)
            if pr.author_id is None:
                pr.author_id = user.id
            await link_pr_to_issues(
                db,
                repository=repo,
                pr=pr,
                access_token=access_token,
            )
            if pr.is_merged:
                prs_merged += 1
                await evaluate_merged_pr(db, pr)
            matched_repo_ids.add(repo.id)

        # Also reconcile open issues assigned to this user
        issues_assigned = 0
        try:
            assigned_items = await github_service.search_user_assigned_issues(
                access_token, username
            )
            for item in assigned_items:
                repo_url = item.get("repository_url") or ""
                full_name = repo_url.replace("https://api.github.com/repos/", "").lower()
                repo = repo_by_full_name.get(full_name)
                if repo is None:
                    continue
                issue = await upsert_issue(
                    db,
                    repository=repo,
                    data=item,
                    access_token=access_token,
                    actor=username,
                    backfill_history=False,
                )
                await sync_assignments(
                    db,
                    issue=issue,
                    assignees_data=item.get("assignees") or [{"login": username}],
                    verified=True,
                    source="github_search",
                )
                matched_repo_ids.add(repo.id)
                issues_assigned += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("user_assigned_issues_sync_failed", username=username, error=str(exc))

        # Populate open unassigned issues in projects the user is working on
        # so the Issue Explorer & AI Commentor works right after sign-up.
        open_issues_synced = await sync_open_issues_for_repos(
            db,
            repo_ids=matched_repo_ids,
            access_token=access_token,
            max_pages=1,
        )

        user.last_contributions_synced_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info(
            "user_contributions_reconciled",
            username=username,
            prs_synced=len(detailed_prs),
            prs_merged=prs_merged,
            projects_matched=len(matched_repo_ids),
            issues_assigned=issues_assigned,
            open_issues_synced=open_issues_synced,
        )
        return {
            "prs_synced": len(detailed_prs),
            "prs_merged": prs_merged,
            "projects_matched": len(matched_repo_ids),
            "issues_assigned": issues_assigned,
            "open_issues_synced": open_issues_synced,
        }


async def run_post_auth_reconciliation(user_id: uuid.UUID) -> None:
    """Background task launched right after GitHub OAuth sign-up/login."""
    from app.services.project_sync_service import sync_program_websites

    try:
        async with AsyncSessionLocal() as db:
            has_sync = (await db.execute(select(SyncRun.id).limit(1))).first()
            if has_sync is None:
                await sync_program_websites(
                    db,
                    trigger_type="initial_setup",
                    triggered_by_id=user_id,
                    enqueue_issue_sync=False,
                )
            await reconcile_user_contributions(db, user_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "post_auth_reconciliation_failed",
            user_id=str(user_id),
            error=str(exc),
        )
