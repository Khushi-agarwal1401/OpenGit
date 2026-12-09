"""GitHub webhook receiver.

Security and reliability:

* HMAC-SHA256 signature is validated before parsing or persistence.
* ``X-GitHub-Delivery`` is deduplicated atomically in PostgreSQL (unique
  constraint + ON CONFLICT DO NOTHING). Redis is a best-effort fast path only;
  a Redis outage never drops a delivery.
* Processing is delegated to a durable Celery queue. If enqueueing fails the
  delivery remains unprocessed and GitHub's retry can enqueue it again.
"""
import json
import uuid
from datetime import datetime, timezone

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import validate_github_signature
from app.db.base import get_db
from app.models.webhook import GithubWebhookDelivery
from app.tasks.webhook_tasks import process_webhook_event

logger = get_logger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

SUPPORTED_EVENTS = {"issues", "issue_comment", "pull_request", "ping"}

_redis: aioredis.Redis | None = None


async def _get_redis() -> aioredis.Redis | None:
    """Redis is optional. A cache outage must not stop webhook ingestion."""
    global _redis
    if not settings.REDIS_URL:
        return None
    try:
        if _redis is None:
            _redis = aioredis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
        await _redis.ping()
        return _redis
    except Exception as exc:  # pragma: no cover - depends on infrastructure
        logger.warning("webhook_redis_unavailable", error=str(exc))
        return None


def _delivery_insert(db: AsyncSession, values: dict):
    dialect = getattr(getattr(db, "bind", None), "dialect", None)
    dialect_name = dialect.name if dialect is not None else "postgresql"
    if dialect_name == "sqlite":
        return (
            sqlite_insert(GithubWebhookDelivery)
            .values(**values)
            .on_conflict_do_nothing(index_elements=["github_delivery_id"])
            .returning(GithubWebhookDelivery.id)
        )
    return (
        pg_insert(GithubWebhookDelivery)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["github_delivery_id"])
        .returning(GithubWebhookDelivery.id)
    )


def _enqueue(delivery_id: str, event_type: str, payload: dict) -> None:
    process_webhook_event.delay(delivery_id, event_type, payload)


@router.post("/github", status_code=202)
async def receive_github_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_hub_signature_256: str | None = Header(None, alias="X-Hub-Signature-256"),
    x_github_event: str | None = Header(None, alias="X-GitHub-Event"),
    x_github_delivery: str | None = Header(None, alias="X-GitHub-Delivery"),
):
    body = await request.body()

    if not settings.webhook_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub webhooks are not configured. Set GITHUB_WEBHOOK_SECRET.",
        )

    if not x_hub_signature_256:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Missing webhook signature"
        )
    if not validate_github_signature(body, x_hub_signature_256):
        logger.warning("webhook_invalid_signature", delivery_id=x_github_delivery)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid webhook signature"
        )

    if not x_github_delivery:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing X-GitHub-Delivery header",
        )

    event_type = x_github_event or "unknown"
    if event_type not in SUPPORTED_EVENTS:
        # Return 202 so GitHub does not retry events we intentionally ignore.
        return {"message": "Event ignored", "event": event_type}

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload"
        )

    if event_type == "ping":
        return {"message": "pong"}

    redis_client = await _get_redis()
    dedup_key = f"webhook:dedup:{x_github_delivery}"
    if redis_client is not None:
        try:
            if await redis_client.get(dedup_key):
                logger.debug("webhook_duplicate_redis", delivery_id=x_github_delivery)
                return {"message": "Duplicate delivery — already processed"}
        except Exception:
            pass

    delivery_id = uuid.uuid4()
    values = {
        "id": delivery_id,
        "github_delivery_id": x_github_delivery,
        "event_type": event_type,
        "payload": payload,
        "received_at": datetime.now(timezone.utc),
    }
    result = await db.execute(_delivery_insert(db, values))
    inserted_id = result.scalar_one_or_none()

    if inserted_id is None:
        # Another request won the insert race. Re-enqueue only when the first
        # attempt has not successfully completed; task processing is idempotent.
        existing = (
            await db.execute(
                select(GithubWebhookDelivery).where(
                    GithubWebhookDelivery.github_delivery_id == x_github_delivery
                )
            )
        ).scalar_one_or_none()
        if existing is not None and not existing.processed:
            try:
                _enqueue(existing.github_delivery_id, existing.event_type, existing.payload or {})
            except Exception as exc:
                logger.error("webhook_requeue_failed", delivery_id=x_github_delivery, error=str(exc))
                raise HTTPException(status_code=503, detail="Webhook queue unavailable")
        if existing is not None and existing.processed and redis_client is not None:
            try:
                await redis_client.setex(dedup_key, settings.WEBHOOK_DEDUP_TTL, "1")
            except Exception:
                pass
        return {"message": "Duplicate delivery — already recorded"}

    await db.commit()

    try:
        _enqueue(x_github_delivery, event_type, payload)
    except Exception as exc:
        logger.error("webhook_enqueue_failed", delivery_id=x_github_delivery, error=str(exc))
        # Leave the delivery unprocessed. GitHub retries, and the duplicate
        # branch above will enqueue it.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Webhook queue unavailable; delivery recorded for retry",
        )

    if redis_client is not None:
        try:
            await redis_client.setex(dedup_key, settings.WEBHOOK_DEDUP_TTL, "1")
        except Exception:
            pass

    logger.info("webhook_received", event=event_type, delivery_id=x_github_delivery)
    return {"message": "Webhook received", "delivery_id": x_github_delivery}
