"""Celery tasks for processing GitHub webhook events.

Tasks are idempotent: duplicate deliveries and retries converge on the same
local state. Point awards are additionally protected by a database UNIQUE
constraint on point_awards.issue_id.
"""
import asyncio
import uuid
from datetime import datetime, timezone

from celery import shared_task
from sqlalchemy import select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import AsyncSessionLocal
from app.models.ai import AIIssueAnalysis
from app.models.issue import Issue
from app.models.webhook import GithubWebhookDelivery
from app.services.contribution_service import (
    get_repository_by_full_name,
    process_issue_webhook,
    process_pull_request_webhook,
)
from app.tasks.analysis_tasks import run_issue_analysis

logger = get_logger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def process_webhook_event(self, delivery_id: str, event_type: str, payload: dict):
    """Dispatcher used by the webhook receiver."""
    try:
        asyncio.run(_process_event(delivery_id, event_type, payload))
    except Exception as exc:
        logger.error("webhook_task_failed", delivery_id=delivery_id, error=str(exc))
        raise self.retry(exc=exc)


async def _process_event(delivery_id: str, event_type: str, payload: dict) -> None:
    async with AsyncSessionLocal() as db:
        delivery = (
            await db.execute(
                select(GithubWebhookDelivery).where(
                    GithubWebhookDelivery.github_delivery_id == delivery_id
                )
            )
        ).scalar_one_or_none()
        if delivery is None:
            logger.warning("webhook_delivery_not_found", delivery_id=delivery_id)
            return

        if delivery.processed:
            return

        try:
            repository = await get_repository_by_full_name(
                db, (payload.get("repository") or {}).get("full_name", "")
            )
            if repository is None:
                delivery.processed = True
                delivery.processed_at = datetime.now(timezone.utc)
                await db.commit()
                logger.debug("webhook_unmonitored_repo", delivery_id=delivery_id)
                return

            delivery.repository_id = repository.id
            issue = None
            if event_type == "issues":
                issue = await process_issue_webhook(
                    db, repository=repository, payload=payload, delivery=delivery
                )
            elif event_type == "pull_request":
                await process_pull_request_webhook(
                    db, repository=repository, payload=payload, delivery=delivery
                )
            elif event_type == "issue_comment":
                # Comments are not required for scoring; closing keywords are
                # read from PR bodies. We record the delivery for audit only.
                pass

            delivery.processed = True
            delivery.processed_at = datetime.now(timezone.utc)
            delivery.error = None
            await db.commit()

            if issue is not None:
                await _maybe_queue_analysis(issue.id)
        except Exception as exc:
            await db.rollback()
            delivery = (
                await db.execute(
                    select(GithubWebhookDelivery).where(
                        GithubWebhookDelivery.github_delivery_id == delivery_id
                    )
                )
            ).scalar_one_or_none()
            if delivery is not None:
                delivery.error = str(exc)[:1000]
                await db.commit()
            raise


async def _maybe_queue_analysis(issue_id: uuid.UUID) -> None:
    """Queue AI analysis for eligible open, unassigned issues."""
    if not settings.ai_configured:
        return
    async with AsyncSessionLocal() as db:
        issue = (
            await db.execute(select(Issue).where(Issue.id == issue_id))
        ).scalar_one_or_none()
        if issue is None or issue.state != "open" or issue.is_assigned:
            return
        existing = (
            await db.execute(
                select(AIIssueAnalysis.id).where(AIIssueAnalysis.issue_id == issue_id)
            )
        ).first()
        if existing is not None:
            return
        try:
            run_issue_analysis.delay(str(issue_id), None)
        except Exception as exc:
            logger.warning("analysis_enqueue_failed", issue_id=str(issue_id), error=str(exc))
