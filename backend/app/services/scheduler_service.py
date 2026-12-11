"""Automatic background update loops for 30-minute user/repo sync and 12-hour website sync.

Ensures scheduled updates run reliably even when OpenGit is started directly with
Uvicorn without separate Celery Beat / Redis worker processes. When Celery Beat is
used (e.g. Docker Compose), set ``IN_PROCESS_SCHEDULER_ENABLED=false`` on the API
container so Beat handles scheduling instead.
"""
import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import AsyncSessionLocal
from app.models.project import SyncRun
from app.models.user import GithubAccount, User

logger = get_logger(__name__)

_website_sync_lock = asyncio.Lock()
_contributions_sync_lock = asyncio.Lock()
_scheduler_tasks: list[asyncio.Task] = []


def _to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def run_due_website_sync_once() -> bool:
    """Run official website project discovery if no sync ran within WEBSITE_SYNC_INTERVAL_HOURS."""
    if _website_sync_lock.locked():
        return False

    async with _website_sync_lock:
        from app.services.project_sync_service import sync_program_websites

        async with AsyncSessionLocal() as db:
            latest_started = (
                await db.execute(select(func.max(SyncRun.started_at)))
            ).scalar_one_or_none()
            now = datetime.now(timezone.utc)
            latest_utc = _to_utc(latest_started)

            if latest_utc is not None:
                interval = timedelta(hours=max(1, int(settings.WEBSITE_SYNC_INTERVAL_HOURS)))
                if now - latest_utc < interval:
                    return False
                trigger_type = "scheduled"
            else:
                trigger_type = "initial_setup"

            logger.info("scheduled_website_sync_starting", trigger_type=trigger_type)
            await sync_program_websites(
                db,
                trigger_type=trigger_type,
                enqueue_issue_sync=False,
            )
            return True


async def run_due_contributions_sync_once() -> int:
    """Reconcile GitHub PRs, assignments, and open issues for users due a refresh."""
    if _contributions_sync_lock.locked():
        return 0

    async with _contributions_sync_lock:
        from app.services.user_sync_service import reconcile_user_contributions

        interval = timedelta(minutes=max(1, int(settings.SYNC_INTERVAL_MINUTES)))
        cutoff = datetime.now(timezone.utc) - interval

        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(User)
                    .join(GithubAccount, GithubAccount.user_id == User.id)
                    .where(User.is_active.is_(True))
                )
            ).scalars().all()

            due_user_ids = [
                u.id
                for u in rows
                if (
                    u.last_contributions_synced_at is None
                    or (_to_utc(u.last_contributions_synced_at) or datetime.min.replace(tzinfo=timezone.utc))
                    <= cutoff
                )
            ]

            synced = 0
            for uid in due_user_ids:
                try:
                    await reconcile_user_contributions(db, uid)
                    synced += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "scheduled_user_sync_failed",
                        user_id=str(uid),
                        error=str(exc),
                    )
            if synced:
                logger.info("scheduled_contributions_sync_complete", users_synced=synced)
            return synced


async def _website_sync_loop() -> None:
    interval_seconds = max(300.0, float(settings.WEBSITE_SYNC_INTERVAL_HOURS) * 3600.0)
    # Check periodically (every 15 min) so missed 12h windows run promptly after wake/restart.
    poll_seconds = min(900.0, interval_seconds)
    while True:
        try:
            await run_due_website_sync_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("website_sync_loop_error", error=str(exc))
        await asyncio.sleep(poll_seconds)


async def _contributions_sync_loop() -> None:
    interval_seconds = max(60.0, float(settings.SYNC_INTERVAL_MINUTES) * 60.0)
    # Wait one brief startup grace period so initial website sync can register repos first.
    await asyncio.sleep(15.0)
    while True:
        try:
            await run_due_contributions_sync_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("contributions_sync_loop_error", error=str(exc))
        await asyncio.sleep(min(300.0, interval_seconds))


def start_background_scheduler() -> list[asyncio.Task]:
    """Start non-blocking 12-hour website sync and 30-minute contribution sync loops."""
    stop_background_scheduler()
    if settings.AUTO_SYNC_ON_STARTUP:
        _scheduler_tasks.append(asyncio.create_task(_website_sync_loop()))
    _scheduler_tasks.append(asyncio.create_task(_contributions_sync_loop()))
    logger.info(
        "background_scheduler_started",
        website_interval_hours=settings.WEBSITE_SYNC_INTERVAL_HOURS,
        contributions_interval_minutes=settings.SYNC_INTERVAL_MINUTES,
    )
    return list(_scheduler_tasks)


def stop_background_scheduler() -> None:
    """Cancel active scheduler loops gracefully on application shutdown."""
    while _scheduler_tasks:
        task = _scheduler_tasks.pop()
        if not task.done():
            task.cancel()
