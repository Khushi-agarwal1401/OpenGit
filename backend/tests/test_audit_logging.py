"""Tests ensuring admin actions persist AuditLog entries."""
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user, get_db, get_github_account
from app.main import app
from app.models.audit import AuditLog
from app.models.program import Program, ProgramYear
from app.models.user import GithubAccount, User


@pytest.mark.asyncio
async def test_admin_program_and_repository_changes_record_audit_logs(
    db: AsyncSession,
    nsoc_program: Program,
    nsoc_year: ProgramYear,
    contributor_user: User,
):
    admin_user = User(
        email="admin@example.com",
        username="adminuser",
        is_active=True,
        is_admin=True,
    )
    db.add(admin_user)
    await db.flush()

    gh_account = (
        await db.execute(
            select(GithubAccount).where(GithubAccount.user_id == contributor_user.id)
        )
    ).scalar_one()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: admin_user
    app.dependency_overrides[get_current_admin] = lambda: admin_user
    app.dependency_overrides[get_github_account] = lambda: gh_account

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. Update program
            res = await client.patch(
                f"/api/v1/programs/{nsoc_program.id}",
                json={"description": "Updated NSOC description"},
            )
            assert res.status_code == 200

            # 2. Create program year
            res = await client.post(
                f"/api/v1/programs/{nsoc_program.id}/years",
                json={"year": 2026, "label": "2026", "is_active": True},
            )
            assert res.status_code == 201
            new_year_id = res.json()["id"]

            # 3. Create scoring rule
            res = await client.post(
                f"/api/v1/programs/{nsoc_program.id}/years/{new_year_id}/rules",
                json={"difficulty_level": "level 1", "points": 3},
            )
            assert res.status_code == 201
            rule_id = res.json()["id"]

            # 4. Update scoring rule
            res = await client.patch(
                f"/api/v1/programs/{nsoc_program.id}/years/{new_year_id}/rules/{rule_id}",
                json={"points": 4},
            )
            assert res.status_code == 200

            # 5. Delete scoring rule
            res = await client.delete(
                f"/api/v1/programs/{nsoc_program.id}/years/{new_year_id}/rules/{rule_id}",
            )
            assert res.status_code == 204

            # 6. Add, update, and remove repository
            with (
                patch(
                    "app.api.v1.repositories.decrypt_token",
                    return_value="ghp_test_token",
                ),
                patch(
                    "app.api.v1.repositories.github_service.get_repository",
                    AsyncMock(
                        return_value={
                            "id": 555001,
                            "html_url": "https://github.com/org/audit-repo",
                            "description": "Audit repo",
                        }
                    ),
                ),
                patch(
                    "app.api.v1.repositories.github_service.register_webhook",
                    AsyncMock(return_value={"id": 777001}),
                ),
                patch(
                    "app.api.v1.repositories.github_service.delete_webhook",
                    AsyncMock(return_value=None),
                ),
                patch(
                    "app.api.v1.repositories.sync_repository_issues.delay",
                    MagicMock(),
                ),
                patch(
                    "app.api.v1.repositories.sync_repository_pull_requests.delay",
                    MagicMock(),
                ),
            ):
                res = await client.post(
                    "/api/v1/repositories",
                    json={
                        "program_year_id": str(nsoc_year.id),
                        "owner": "org",
                        "name": "audit-repo",
                        "register_webhook": True,
                    },
                )
                assert res.status_code == 201
                repo_id = res.json()["id"]

                res = await client.patch(
                    f"/api/v1/repositories/{repo_id}",
                    json={"is_monitored": False},
                )
                assert res.status_code == 200

                res = await client.delete(f"/api/v1/repositories/{repo_id}")
                assert res.status_code == 204

        logs = (
            await db.execute(select(AuditLog).order_by(AuditLog.created_at.asc()))
        ).scalars().all()
        actions = [entry.action for entry in logs]

        assert actions == [
            "program.update",
            "program_year.create",
            "scoring_rule.create",
            "scoring_rule.update",
            "scoring_rule.delete",
            "repository.monitor",
            "repository.update",
            "repository.unmonitor",
        ]
        assert all(entry.actor_id == admin_user.id for entry in logs)
        assert logs[0].before_state == {
            "name": "NSOC",
            "description": None,
            "website_url": None,
            "rules_url": None,
            "official_leaderboard_url": None,
            "is_active": True,
        }
        assert logs[0].after_state == {
            "name": "NSOC",
            "description": "Updated NSOC description",
            "website_url": None,
            "rules_url": None,
            "official_leaderboard_url": None,
            "is_active": True,
        }
        assert logs[3].before_state == {"points": 3}
        assert logs[3].after_state == {"points": 4}
    finally:
        app.dependency_overrides.clear()
