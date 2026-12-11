"""Tests for automatic background updates (A3: 30m user/repo sync & 12h website sync)."""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.project import SyncRun
from app.models.user import GithubAccount, User
from app.services import scheduler_service
from app.tasks.celery_app import celery_app


def test_celery_beat_schedule_and_docker_compose_configured():
    schedule = celery_app.conf.beat_schedule
    assert schedule["reconcile-all-monitored-repositories"]["schedule"] == 30 * 60.0
    assert schedule["sync-official-program-websites"]["schedule"] == 12 * 3600.0

    compose_path = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "celery -A app.tasks.celery_app beat -l info" in compose_text
    assert 'IN_PROCESS_SCHEDULER_ENABLED: "false"' in compose_text
    assert compose_text.count('DB_DISABLE_POOL: "true"') >= 4


@pytest.mark.asyncio
async def test_due_website_sync_skips_recent_and_runs_when_stale(engine):
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def _test_session():
        async with session_factory() as s:
            yield s

    mock_sync = AsyncMock(return_value=[])
    with (
        patch.object(scheduler_service, "AsyncSessionLocal", _test_session),
        patch(
            "app.services.project_sync_service.sync_program_websites",
            mock_sync,
        ),
    ):
        # 1. Empty SyncRun -> triggers initial_setup
        ran = await scheduler_service.run_due_website_sync_once()
        assert ran is True
        assert mock_sync.call_count == 1
        assert mock_sync.call_args.kwargs["trigger_type"] == "initial_setup"

        # 2. Insert recent SyncRun (1 hour ago) -> skipped (< 12h)
        async with session_factory() as s:
            s.add(
                SyncRun(
                    program_slug="nsoc",
                    trigger_type="scheduled",
                    status="completed",
                    started_at=datetime.now(timezone.utc) - timedelta(hours=1),
                )
            )
            await s.commit()

        ran_recent = await scheduler_service.run_due_website_sync_once()
        assert ran_recent is False
        assert mock_sync.call_count == 1

        # 3. Make latest SyncRun stale (13 hours ago) -> runs scheduled
        async with session_factory() as s:
            from sqlalchemy import update

            await s.execute(
                update(SyncRun).values(
                    started_at=datetime.now(timezone.utc) - timedelta(hours=13)
                )
            )
            await s.commit()

        ran_stale = await scheduler_service.run_due_website_sync_once()
        assert ran_stale is True
        assert mock_sync.call_count == 2
        assert mock_sync.call_args.kwargs["trigger_type"] == "scheduled"


@pytest.mark.asyncio
async def test_due_contributions_sync_refreshes_stale_users_only(engine):
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    async with session_factory() as s:
        fresh_user = User(
            email="fresh@example.com",
            username="freshuser",
            is_active=True,
            last_contributions_synced_at=now - timedelta(minutes=5),
        )
        stale_user = User(
            email="stale@example.com",
            username="staleuser",
            is_active=True,
            last_contributions_synced_at=now - timedelta(minutes=45),
        )
        never_synced_user = User(
            email="new@example.com",
            username="newuser",
            is_active=True,
            last_contributions_synced_at=None,
        )
        s.add_all([fresh_user, stale_user, never_synced_user])
        await s.flush()
        s.add_all([
            GithubAccount(
                user_id=fresh_user.id,
                github_user_id=101,
                github_username="freshuser",
                access_token_encrypted="enc",
            ),
            GithubAccount(
                user_id=stale_user.id,
                github_user_id=102,
                github_username="staleuser",
                access_token_encrypted="enc",
            ),
            GithubAccount(
                user_id=never_synced_user.id,
                github_user_id=103,
                github_username="newuser",
                access_token_encrypted="enc",
            ),
        ])
        await s.commit()
        expected_due = {stale_user.id, never_synced_user.id}

    @asynccontextmanager
    async def _test_session():
        async with session_factory() as s:
            yield s

    synced_ids: list = []

    async def _fake_reconcile(db: AsyncSession, uid):
        synced_ids.append(uid)
        return {"prs_synced": 0}

    with (
        patch.object(scheduler_service, "AsyncSessionLocal", _test_session),
        patch(
            "app.services.user_sync_service.reconcile_user_contributions",
            side_effect=_fake_reconcile,
        ),
    ):
        count = await scheduler_service.run_due_contributions_sync_once()

    assert count == 2
    assert set(synced_ids) == expected_due
