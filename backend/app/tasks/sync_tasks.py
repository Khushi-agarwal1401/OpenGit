"""Celery tasks for periodic GitHub reconciliation.

Webhooks are the primary real-time mechanism. These tasks fill gaps after
downtime, missed deliveries, or rate limits. They never override maintainer
label history with fabricated data.
"""
import asyncio
import uuid
from datetime import datetime, timezone

from celery import shared_task
from sqlalchemy import select

from app.core.logging import get_logger
from app.core.security import decrypt_token
from app.db.base import AsyncSessionLocal
from app.models.ai import AIIssueAnalysis
from app.models.issue import Issue
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.services import github_service
from app.services.contribution_service import (
    process_issue_webhook,
    upsert_issue,
    upsert_pull_request,
    link_pr_to_issues,
    evaluate_merged_pr,
)
from app.tasks.analysis_tasks import run_issue_analysis

logger = get_logger(__name__)


async def _resolve_account(db, preferred_user_id: str | None) -> GithubAccount | None:
    if preferred_user_id:
        try:
            user_id = uuid.UUID(preferred_user_id)
        except (ValueError, TypeError):
            user_id = None
        if user_id is not None:
            account = (
                await db.execute(
                    select(GithubAccount).where(GithubAccount.user_id == user_id)
                )
            ).scalar_one_or_none()
            if account is not None:
                return account

    admin_id = (
        await db.execute(
            select(User.id)
            .join(GithubAccount, GithubAccount.user_id == User.id)
            .where(User.is_admin.is_(True), User.is_active.is_(True))
            .limit(1)
        )
    ).scalar_one_or_none()
    if admin_id is not None:
        return (
            await db.execute(
                select(GithubAccount).where(GithubAccount.user_id == admin_id)
            )
        ).scalar_one_or_none()
    return (await db.execute(select(GithubAccount).limit(1))).scalar_one_or_none()


@shared_task(bind=True, max_retries=2, default_retry_delay=120)
def sync_repository_issues(self, repository_id: str, admin_user_id: str | None = None):
    """Reconcile open issues and label history for one repository."""
    try:
        asyncio.run(_sync_issues(uuid.UUID(repository_id), admin_user_id))
    except Exception as exc:
        logger.error("sync_issues_failed", repository_id=repository_id, error=str(exc))
        raise self.retry(exc=exc)


async def _sync_issues(repository_id: uuid.UUID, admin_user_id: str | None) -> None:
    async with AsyncSessionLocal() as db:
        repository = (
            await db.execute(select(Repository).where(Repository.id == repository_id))
        ).scalar_one_or_none()
        if repository is None or not repository.is_monitored:
            return

        account = await _resolve_account(db, admin_user_id)
        access_token = (
            decrypt_token(account.access_token_encrypted)
            if account is not None
            else None
        )
        actor = account.github_username if account is not None else None

        raw_issues = await github_service.fetch_open_issues(
            access_token, repository.owner, repository.name
        )
        for raw in raw_issues:
            await upsert_issue(
                db,
                repository=repository,
                data=raw,
                access_token=access_token,
                actor=actor,
            )

        repository.last_synced_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info(
            "sync_issues_complete",
            repository_id=str(repository_id),
            count=len(raw_issues),
        )

        # Queue advisory analysis for eligible issues that have none.
        for raw in raw_issues:
            if raw.get("assignees"):
                continue
            issue = (
                await db.execute(
                    select(Issue).where(
                        Issue.repository_id == repository.id,
                        Issue.github_issue_number == raw.get("number"),
                    )
                )
            ).scalar_one_or_none()
            if issue is None:
                continue
            existing = (
                await db.execute(
                    select(AIIssueAnalysis.id).where(AIIssueAnalysis.issue_id == issue.id)
                )
            ).first()
            if existing is None:
                try:
                    run_issue_analysis.delay(str(issue.id), None)
                except Exception as exc:
                    logger.warning("analysis_enqueue_failed", issue_id=str(issue.id), error=str(exc))
                    break


@shared_task(bind=True, max_retries=2, default_retry_delay=120)
def sync_repository_pull_requests(self, repository_id: str, admin_user_id: str | None = None):
    """Reconcile pull requests and awards for one repository."""
    try:
        asyncio.run(_sync_pull_requests(uuid.UUID(repository_id), admin_user_id))
    except Exception as exc:
        logger.error("sync_prs_failed", repository_id=repository_id, error=str(exc))
        raise self.retry(exc=exc)


async def _sync_pull_requests(repository_id: uuid.UUID, admin_user_id: str | None) -> None:
    async with AsyncSessionLocal() as db:
        repository = (
            await db.execute(select(Repository).where(Repository.id == repository_id))
        ).scalar_one_or_none()
        if repository is None or not repository.is_monitored:
            return

        account = await _resolve_account(db, admin_user_id)
        access_token = (
            decrypt_token(account.access_token_encrypted)
            if account is not None
            else None
        )

        raw_prs = await github_service.fetch_pull_requests(
            access_token, repository.owner, repository.name, state="all"
        )
        for raw in raw_prs:
            pr = await upsert_pull_request(db, repository=repository, data=raw)
            await link_pr_to_issues(
                db,
                repository=repository,
                pr=pr,
                access_token=access_token,
            )
            if pr.is_merged:
                await evaluate_merged_pr(db, pr)

        repository.last_synced_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info(
            "sync_prs_complete",
            repository_id=str(repository_id),
            count=len(raw_prs),
        )


@shared_task
def sync_all_repositories():
    """Periodic fallback for every monitored repository and active contributor."""
    from app.services.user_sync_service import reconcile_user_contributions

    async def _run():
        async with AsyncSessionLocal() as db:
            repos = (
                await db.execute(
                    select(Repository.id).where(Repository.is_monitored.is_(True))
                )
            ).scalars().all()
            user_ids = (
                await db.execute(
                    select(User.id)
                    .join(GithubAccount, GithubAccount.user_id == User.id)
                    .where(User.is_active.is_(True))
                )
            ).scalars().all()

            for repo_id in repos:
                sync_repository_issues.delay(str(repo_id), None)
                sync_repository_pull_requests.delay(str(repo_id), None)

            for uid in user_ids:
                try:
                    await reconcile_user_contributions(db, uid)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "periodic_user_reconcile_failed",
                        user_id=str(uid),
                        error=str(exc),
                    )

    asyncio.run(_run())


@shared_task(bind=True, max_retries=2, default_retry_delay=300)
def sync_official_websites(
    self,
    program_slug: str | None = None,
    trigger_type: str = "scheduled",
    triggered_by_id: str | None = None,
):
    """Discover projects from official NSOC and WOCS websites every 12 hours."""
    from app.services.project_sync_service import sync_program_websites

    async def _run():
        async with AsyncSessionLocal() as db:
            slugs = [program_slug] if program_slug else None
            actor_id = uuid.UUID(triggered_by_id) if triggered_by_id else None
            await sync_program_websites(
                db,
                program_slugs=slugs,
                trigger_type=trigger_type,
                triggered_by_id=actor_id,
                enqueue_issue_sync=True,
            )

    try:
        asyncio.run(_run())
    except Exception as exc:
        logger.error("sync_official_websites_failed", error=str(exc))
        raise self.retry(exc=exc)
