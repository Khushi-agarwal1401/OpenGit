"""Celery tasks for AI issue analysis."""
import asyncio
import uuid
from datetime import datetime, timezone

from celery import shared_task
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import decrypt_token
from app.db.base import AsyncSessionLocal
from app.models.ai import AIIssueAnalysis
from app.models.issue import Issue
from app.models.program import Program, ProgramYear
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.services import ai_service, github_service
from app.services.comment_workflow_service import compute_issue_content_hash

logger = get_logger(__name__)


@shared_task(bind=True, max_retries=2, default_retry_delay=60)
def run_issue_analysis(self, issue_id: str, requesting_user_id: str | None = None):
    """Analyze a GitHub issue and upsert the advisory result."""
    if not settings.ai_configured:
        logger.warning("analysis_skipped_ai_not_configured", issue_id=issue_id)
        return
    try:
        asyncio.run(_analyze_issue(uuid.UUID(issue_id), requesting_user_id))
    except Exception as exc:
        logger.error("analysis_task_failed", issue_id=issue_id, error=str(exc))
        raise self.retry(exc=exc)


async def _resolve_token_user_id(db, requesting_user_id: str | None) -> uuid.UUID | None:
    if requesting_user_id:
        try:
            requested = uuid.UUID(requesting_user_id)
        except (ValueError, TypeError):
            requested = None
        if requested is not None:
            account = (
                await db.execute(
                    select(GithubAccount).where(GithubAccount.user_id == requested)
                )
            ).scalar_one_or_none()
            if account is not None:
                return requested

    # Background analyses have no requesting user. Prefer an administrator with
    # a connected account, then any connected account.
    admin = (
        await db.execute(
            select(User.id)
            .join(GithubAccount, GithubAccount.user_id == User.id)
            .where(User.is_admin.is_(True), User.is_active.is_(True))
            .limit(1)
        )
    ).scalar_one_or_none()
    if admin is not None:
        return admin
    return (
        await db.execute(select(GithubAccount.user_id).limit(1))
    ).scalar_one_or_none()


async def _analyze_issue(issue_id: uuid.UUID, requesting_user_id: str | None) -> None:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Issue)
            .options(selectinload(Issue.labels), selectinload(Issue.label_events))
            .where(Issue.id == issue_id)
        )
        issue = result.scalar_one_or_none()
        if issue is None:
            logger.warning("analysis_issue_not_found", issue_id=str(issue_id))
            return

        repository = (
            await db.execute(
                select(Repository)
                .options(selectinload(Repository.program_year).selectinload(ProgramYear.program))
                .where(Repository.id == issue.repository_id)
            )
        ).scalar_one_or_none()
        if repository is None:
            return

        label_names = [label.name for label in issue.labels]
        content_hash = compute_issue_content_hash(issue.title, issue.body, label_names)
        existing = (
            await db.execute(
                select(AIIssueAnalysis).where(AIIssueAnalysis.issue_id == issue_id)
            )
        ).scalar_one_or_none()
        if existing is not None and existing.issue_content_hash == content_hash:
            logger.info("analysis_cache_hit", issue_id=str(issue_id))
            return

        token_user_id = await _resolve_token_user_id(db, requesting_user_id)
        access_token = None
        if token_user_id is not None:
            account = (
                await db.execute(
                    select(GithubAccount).where(GithubAccount.user_id == token_user_id)
                )
            ).scalar_one_or_none()
            if account is not None:
                try:
                    access_token = decrypt_token(account.access_token_encrypted)
                except Exception:
                    access_token = None

        comments_text: list[str] = []
        readme = ""
        contributing = ""
        code_context = ""
        if access_token:
            try:
                raw_comments = await github_service.get_issue_comments(
                    access_token, repository.owner, repository.name, issue.github_issue_number
                )
                comments_text = [c.get("body", "") for c in raw_comments if c.get("body")]
                readme = await github_service.get_repository_readme(
                    access_token, repository.owner, repository.name
                )
                contributing = await github_service.get_repository_contributing(
                    access_token, repository.owner, repository.name
                )
                code_context = await github_service.get_relevant_code_context(
                    access_token,
                    repository.owner,
                    repository.name,
                    issue.body or "",
                )
            except Exception as exc:
                logger.warning("analysis_context_fetch_error", error=str(exc))

        analysis_data = await ai_service.analyze_issue(
            title=issue.title,
            body=issue.body or "",
            labels=label_names,
            comments=comments_text,
            readme_excerpt=readme,
            contributing_excerpt=contributing,
            code_context=code_context,
            program_name=getattr(repository, "program_slug", "") or "",
            project_name=getattr(repository, "name", "") or "",
            repository_full_name=getattr(repository, "full_name", "") or "",
            repository_description=getattr(repository, "description", "") or "",
        )

        filtered = {
            field: value
            for field, value in analysis_data.items()
            if hasattr(AIIssueAnalysis, field)
        }
        filtered["issue_content_hash"] = content_hash

        if existing:
            for field, value in filtered.items():
                setattr(existing, field, value)
            existing.analyzed_at = datetime.now(timezone.utc)
        else:
            db.add(AIIssueAnalysis(issue_id=issue_id, **filtered))

        await db.commit()
        logger.info("analysis_complete", issue_id=str(issue_id))
