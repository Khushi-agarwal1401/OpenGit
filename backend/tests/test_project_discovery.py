"""Tests for official NSOC/WOCS website discovery, GitHub verification, sync, and APIs."""
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user, get_db
from app.main import app
from app.models.award import ManualReviewFlag, PointAward
from app.models.issue import Issue
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.project import (
    Project,
    ProjectRepositoryMapping,
    ProjectSourceRecord,
    SyncRun,
)
from app.models.pull_request import PullRequest
from app.models.repository import Repository
from app.models.user import User
from app.services import github_service
from app.services.project_sync_service import sync_program_websites
from app.services.user_sync_service import reconcile_user_contributions
from app.services.website_connectors import (
    DiscoveredProject,
    NSOCConnector,
    RobotsDisallowedError,
    WOCSConnector,
)
from app.tasks.celery_app import celery_app


def test_parse_github_owner_repo_strict():
    assert github_service.parse_github_owner_repo(
        "https://github.com/KanishJebaMathewM/dsa-studio.git/"
    ) == ("KanishJebaMathewM", "dsa-studio")
    assert github_service.parse_github_owner_repo(
        "https://github.com/Code-Social/fitfinder/issues"
    ) == ("Code-Social", "fitfinder")
    # Org-only / user profile / invalid URLs must never be guessed
    assert github_service.parse_github_owner_repo("https://github.com/lemma-work") is None
    assert github_service.parse_github_owner_repo("https://github.com/explore") is None
    assert github_service.parse_github_owner_repo("https://gitlab.com/org/repo") is None
    assert github_service.parse_github_owner_repo("my-project-name") is None


@pytest.mark.asyncio
async def test_verify_repository_checks_existence_and_issues_enabled():
    with patch(
        "app.services.github_service.get_repository",
        AsyncMock(
            return_value={
                "id": 123456,
                "name": "dsa-studio",
                "full_name": "KanishJebaMathewM/dsa-studio",
                "html_url": "https://github.com/KanishJebaMathewM/dsa-studio",
                "description": "DSA learning platform",
                "default_branch": "main",
                "language": "TypeScript",
                "visibility": "public",
                "private": False,
                "has_issues": True,
                "archived": False,
                "owner": {"login": "KanishJebaMathewM"},
            }
        ),
    ):
        ok = await github_service.verify_repository(
            None, "https://github.com/KanishJebaMathewM/dsa-studio"
        )
    assert ok["verified"] is True
    assert ok["status"] == "verified"
    assert ok["default_branch"] == "main"
    assert ok["language"] == "TypeScript"
    assert ok["visibility"] == "public"

    with patch(
        "app.services.github_service.get_repository",
        AsyncMock(
            return_value={
                "id": 123457,
                "name": "no-issues",
                "full_name": "org/no-issues",
                "has_issues": False,
                "archived": False,
                "private": False,
                "owner": {"login": "org"},
            }
        ),
    ):
        no_issues = await github_service.verify_repository(
            None, "https://github.com/org/no-issues"
        )
    assert no_issues["verified"] is False
    assert no_issues["status"] == "issues_disabled"

    with patch(
        "app.services.github_service.get_repository",
        AsyncMock(side_effect=github_service.GitHubNotFoundError("404")),
    ):
        missing = await github_service.verify_repository(
            None, "https://github.com/org/missing"
        )
    assert missing["verified"] is False
    assert missing["status"] == "inaccessible"


@pytest.mark.asyncio
async def test_nsoc_connector_paginates_and_respects_robots():
    page1 = {
        "statusCode": 200,
        "success": True,
        "data": {
            "projects": [
                {
                    "_id": "p1",
                    "title": "Project One",
                    "description": "First paginated project",
                    "githubLink": "https://github.com/org1/repo1",
                    "techStack": ["Python", "FastAPI"],
                    "admin": {"name": "Alice", "github": "alice-dev"},
                }
            ],
            "pagination": {"currentPage": 1, "totalPages": 2, "hasNext": True},
        },
    }
    page2 = {
        "statusCode": 200,
        "success": True,
        "data": {
            "projects": [
                {
                    "_id": "p2",
                    "title": "Project Two",
                    "description": "Second paginated project",
                    "githubLink": "https://github.com/org2/repo2",
                    "techStack": ["React"],
                    "admin": {"name": "Bob", "github": "https://github.com/bob-dev"},
                }
            ],
            "pagination": {"currentPage": 2, "totalPages": 2, "hasNext": False},
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="not found")
        if request.url.path == "/api/v1/projects":
            page = request.url.params.get("page", "1")
            return httpx.Response(200, json=page1 if page == "1" else page2)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with patch(
        "app.services.website_connectors._make_http_client",
        return_value=httpx.AsyncClient(transport=transport),
    ):
        projects = await NSOCConnector(
            source_url="https://www.nsoc.in/projects",
            api_url="https://api.nsoc.test/api/v1/projects",
        ).fetch_projects()

    assert len(projects) == 2
    assert projects[0].external_id == "p1"
    assert projects[0].admin_github == "alice-dev"
    assert projects[1].external_id == "p2"
    assert projects[1].admin_github == "bob-dev"
    assert projects[1].github_url == "https://github.com/org2/repo2"


@pytest.mark.asyncio
async def test_wocs_connector_extracts_rsc_and_follows_detail_page():
    rsc_payload = json.dumps(
        {
            "projects": [
                {
                    "id": "10",
                    "title": "TrustLayer AI",
                    "description": "Catch AI hallucinations.",
                    "tags": ["Python", "TypeScript"],
                    "difficulty": "Intermediate",
                    "repository": "https://github.com/sabeenaviklar/TrustLayer-AI",
                    "maintainers": [{"name": "Sabeena Viklar", "github": "sabeenaviklar"}],
                    "mentors": [{"name": "Mentor Two", "github": "mentor2"}],
                },
                {
                    "id": "11",
                    "title": "Detail Linked Project",
                    "description": "Repo is on the detail page.",
                    "tags": ["Go"],
                    "url": "/projects/detail-linked",
                },
            ]
        }
    )
    # Encode as Next.js self.__next_f.push([1, "..."])
    pushed = json.dumps([1, f'11:["$","$L11",null,{rsc_payload}]'])
    main_html = f"<html><body><script>self.__next_f.push({pushed})</script></body></html>"
    detail_html = (
        '<html><body><a href="https://github.com/detail-org/detail-repo">GitHub</a></body></html>'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if request.url.path == "/projects":
            return httpx.Response(200, text=main_html)
        if request.url.path == "/projects/detail-linked":
            return httpx.Response(200, text=detail_html)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with patch(
        "app.services.website_connectors._make_http_client",
        return_value=httpx.AsyncClient(transport=transport),
    ):
        projects = await WOCSConnector(
            source_url="https://woc.codesocial.tech/projects"
        ).fetch_projects()

    assert len(projects) == 2
    assert projects[0].name == "TrustLayer AI"
    assert projects[0].github_url == "https://github.com/sabeenaviklar/TrustLayer-AI"
    assert len(projects[0].mentors) == 2
    assert projects[1].name == "Detail Linked Project"
    assert projects[1].github_url == "https://github.com/detail-org/detail-repo"


@pytest.mark.asyncio
async def test_connector_refuses_when_robots_disallows():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /projects\n")
        return httpx.Response(200, text="")

    transport = httpx.MockTransport(handler)
    with patch(
        "app.services.website_connectors._make_http_client",
        return_value=httpx.AsyncClient(transport=transport),
    ):
        with pytest.raises(RobotsDisallowedError):
            await WOCSConnector(
                source_url="https://woc.codesocial.tech/projects"
            ).fetch_projects()


@pytest.mark.asyncio
async def test_sync_lifecycle_preserves_history_and_flags_repo_change(
    db: AsyncSession,
    contributor_user: User,
):
    now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)
    initial_projects = [
        DiscoveredProject(
            program_slug="nsoc",
            external_id="ext-1",
            name="Alpha Repo",
            description="Initial description",
            technologies=["Python", "FastAPI"],
            admin_name="Alice",
            admin_github="alice",
            mentors=[{"name": "Alice", "github": "alice", "role": "Project Admin"}],
            project_page_url="https://www.nsoc.in/projects#ext-1",
            source_url="https://www.nsoc.in/projects",
            github_url="https://github.com/nsoc-org/alpha",
            collected_at=now,
        ),
        DiscoveredProject(
            program_slug="nsoc",
            external_id="ext-2",
            name="Broken Repo Project",
            description="Unverified repo should not be monitored",
            technologies=["Rust"],
            project_page_url="https://www.nsoc.in/projects#ext-2",
            source_url="https://www.nsoc.in/projects",
            github_url="https://github.com/nsoc-org/missing",
            collected_at=now,
        ),
    ]

    async def fake_verify(token, url):
        if url == "https://github.com/nsoc-org/alpha":
            return {
                "verified": True,
                "status": "verified",
                "error": None,
                "github_repo_id": 7001,
                "owner": "nsoc-org",
                "name": "alpha",
                "full_name": "nsoc-org/alpha",
                "github_url": "https://github.com/nsoc-org/alpha",
                "description": "Alpha repo",
                "default_branch": "main",
                "language": "Python",
                "visibility": "public",
                "is_private": False,
                "has_issues": True,
            }
        return {
            "verified": False,
            "status": "inaccessible",
            "error": "Not found",
        }

    nsoc_connector = AsyncMock()
    nsoc_connector.source_url = "https://www.nsoc.in/projects"
    nsoc_connector.fetch_projects = AsyncMock(return_value=initial_projects)

    with (
        patch(
            "app.services.project_sync_service.get_connector_for_program",
            return_value=nsoc_connector,
        ),
        patch(
            "app.services.project_sync_service.github_service.verify_repository",
            side_effect=fake_verify,
        ),
        patch(
            "app.services.project_sync_service._trigger_issue_monitoring_for_repos"
        ) as issue_hook,
    ):
        runs = await sync_program_websites(
            db, program_slugs=["nsoc"], trigger_type="initial_setup"
        )

    assert len(runs) == 1
    assert runs[0].status == "completed"
    assert runs[0].projects_discovered == 2
    assert runs[0].projects_added == 2
    assert runs[0].repos_verified == 1
    assert runs[0].repos_failed_verification == 1
    issue_hook.assert_called_once()

    # Only the verified repo is monitored
    repos = (await db.execute(select(Repository))).scalars().all()
    assert len(repos) == 1
    assert repos[0].full_name == "nsoc-org/alpha"

    # Simulate historical contribution records tied to Alpha Repo
    prog = (await db.execute(select(Program).where(Program.slug == "nsoc"))).scalar_one()
    py = (await db.execute(select(ProgramYear).where(ProgramYear.program_id == prog.id))).scalar_one()
    rule = (
        await db.execute(select(ScoringRule).where(ScoringRule.program_year_id == py.id))
    ).scalars().first()
    issue = Issue(
        repository_id=repos[0].id,
        github_issue_id=901,
        github_issue_number=1,
        title="Historical issue",
        state="closed",
        github_url="https://github.com/nsoc-org/alpha/issues/1",
    )
    db.add(issue)
    await db.flush()
    pr = PullRequest(
        repository_id=repos[0].id,
        github_pr_id=902,
        github_pr_number=2,
        title="Fix #1",
        state="closed",
        github_url="https://github.com/nsoc-org/alpha/pull/2",
        author_id=contributor_user.id,
        is_merged=True,
    )
    db.add(pr)
    await db.flush()
    db.add(
        PointAward(
            issue_id=issue.id,
            pull_request_id=pr.id,
            user_id=contributor_user.id,
            program_id=prog.id,
            program_year_id=py.id,
            scoring_rule_id=rule.id,
            difficulty_label=rule.difficulty_level,
            points_awarded=rule.points,
        )
    )
    await db.commit()

    # Second sync:
    # - ext-1 changed description AND suspiciously changed repository URL!
    # - ext-2 disappeared from the website!
    updated_projects = [
        DiscoveredProject(
            program_slug="nsoc",
            external_id="ext-1",
            name="Alpha Repo",
            description="Updated description on website",
            technologies=["Python", "FastAPI", "Docker"],
            admin_name="Alice",
            admin_github="alice",
            project_page_url="https://www.nsoc.in/projects#ext-1",
            source_url="https://www.nsoc.in/projects",
            github_url="https://github.com/evil-hijack/alpha-clone",
            collected_at=now,
        ),
    ]
    nsoc_connector.fetch_projects = AsyncMock(return_value=updated_projects)

    with (
        patch(
            "app.services.project_sync_service.get_connector_for_program",
            return_value=nsoc_connector,
        ),
        patch(
            "app.services.project_sync_service.github_service.verify_repository",
            side_effect=fake_verify,
        ),
    ):
        runs2 = await sync_program_websites(
            db, program_slugs=["nsoc"], trigger_type="scheduled", enqueue_issue_sync=False
        )

    assert runs2[0].projects_updated == 1
    assert runs2[0].projects_deactivated == 1
    assert runs2[0].repos_flagged_change == 1

    # ext-2 is marked inactive (not deleted)
    ext2 = (
        await db.execute(select(Project).where(Project.external_id == "ext-2"))
    ).scalar_one()
    assert ext2.is_active is False
    assert ext2.inactive_at is not None

    # ext-1 is flagged_change and old repository mapping was NOT silently replaced
    ext1 = (
        await db.execute(select(Project).where(Project.external_id == "ext-1"))
    ).scalar_one()
    assert ext1.verification_status == "flagged_change"
    mappings = (
        await db.execute(
            select(ProjectRepositoryMapping).where(
                ProjectRepositoryMapping.project_id == ext1.id,
                ProjectRepositoryMapping.is_active.is_(True),
            )
        )
    ).scalars().all()
    assert len(mappings) == 1
    assert mappings[0].discovered_github_url == "https://github.com/nsoc-org/alpha"

    flag = (
        await db.execute(
            select(ManualReviewFlag).where(
                ManualReviewFlag.project_id == ext1.id,
                ManualReviewFlag.reason == "repository_url_changed",
            )
        )
    ).scalar_one()
    assert flag.status == "pending"

    # Historical point award is untouched
    awards = (await db.execute(select(PointAward))).scalars().all()
    assert len(awards) == 1


@pytest.mark.asyncio
async def test_projects_api_filters_sync_now_and_admin_auth(
    db: AsyncSession,
    contributor_user: User,
):
    admin_user = User(
        email="admin@example.com",
        username="adminuser",
        is_active=True,
        is_admin=True,
    )
    db.add(admin_user)
    await db.commit()

    wocs_connector = AsyncMock()
    wocs_connector.source_url = "https://woc.codesocial.tech/projects"
    wocs_connector.fetch_projects = AsyncMock(
        return_value=[
            DiscoveredProject(
                program_slug="wocs",
                external_id="w1",
                name="DeskBuddy",
                description="Study workspace for students",
                technologies=["JavaScript", "Web"],
                admin_name="Sabeena Viklar",
                admin_github="sabeenaviklar",
                mentors=[{"name": "Sabeena Viklar", "github": "sabeenaviklar", "role": "Mentor"}],
                difficulty="Beginner",
                project_page_url="https://woc.codesocial.tech/projects#project-w1",
                source_url="https://woc.codesocial.tech/projects",
                github_url="https://github.com/sabeenaviklar/deskBuddy",
                collected_at=datetime.now(timezone.utc),
            )
        ]
    )

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: contributor_user
    app.dependency_overrides[get_current_admin] = lambda: admin_user

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # Non-admin cannot trigger sync
            app.dependency_overrides[get_current_user] = lambda: contributor_user
            del app.dependency_overrides[get_current_admin]
            forbidden = await client.post("/api/v1/projects/sync", json={"program_slug": "wocs"})
            assert forbidden.status_code == 403

            # Admin triggers Sync Now
            app.dependency_overrides[get_current_admin] = lambda: admin_user
            with (
                patch(
                    "app.services.project_sync_service.get_connector_for_program",
                    return_value=wocs_connector,
                ),
                patch(
                    "app.services.project_sync_service.github_service.verify_repository",
                    AsyncMock(
                        return_value={
                            "verified": True,
                            "status": "verified",
                            "error": None,
                            "github_repo_id": 8888,
                            "owner": "sabeenaviklar",
                            "name": "deskBuddy",
                            "full_name": "sabeenaviklar/deskBuddy",
                            "github_url": "https://github.com/sabeenaviklar/deskBuddy",
                            "description": "DeskBuddy",
                            "default_branch": "main",
                            "language": "JavaScript",
                            "visibility": "public",
                            "is_private": False,
                            "has_issues": True,
                        }
                    ),
                ),
                patch("app.services.project_sync_service._trigger_issue_monitoring_for_repos"),
            ):
                sync_res = await client.post(
                    "/api/v1/projects/sync",
                    json={"program_slug": "wocs", "enqueue_issue_sync": False},
                )
            assert sync_res.status_code == 200
            runs = sync_res.json()
            assert len(runs) == 1
            assert runs[0]["program_slug"] == "wocs"
            assert runs[0]["projects_discovered"] == 1
            assert runs[0]["repos_verified"] == 1

            # Filter by program, technology, and search
            list_res = await client.get(
                "/api/v1/projects",
                params={"program_slug": "wocs", "technology": "JavaScript", "search": "DeskBuddy"},
            )
            assert list_res.status_code == 200
            data = list_res.json()
            assert data["total"] == 1
            assert data["items"][0]["name"] == "DeskBuddy"
            assert data["items"][0]["verified_repository"]["full_name"] == "sabeenaviklar/deskBuddy"
            assert "JavaScript" in data["available_technologies"]

            runs_res = await client.get("/api/v1/projects/sync-runs")
            assert runs_res.status_code == 200
            assert len(runs_res.json()) == 1
    finally:
        app.dependency_overrides.clear()


def test_celery_schedule_has_12_hour_website_sync():
    schedule = celery_app.conf.beat_schedule
    assert "sync-official-program-websites" in schedule
    entry = schedule["sync-official-program-websites"]
    assert entry["task"] == "app.tasks.sync_tasks.sync_official_websites"
    assert entry["schedule"] == 12 * 3600.0


@pytest.mark.asyncio
async def test_reconcile_user_contributions_syncs_nsoc_and_wocs_prs(
    db: AsyncSession,
    nsoc_repo: Repository,
    wocs_repo: Repository,
    contributor_user: User,
):
    from app.core.security import encrypt_token
    from app.models.pull_request import PullRequest
    from app.models.user import GithubAccount

    acct = (
        await db.execute(
            select(GithubAccount).where(GithubAccount.user_id == contributor_user.id)
        )
    ).scalar_one()
    acct.access_token_encrypted = encrypt_token("ghp_test_token")
    await db.commit()

    search_prs = [
        {
            "id": 1001,
            "number": 11,
            "title": "Add NSOC feature",
            "state": "closed",
            "repository_url": f"https://api.github.com/repos/{nsoc_repo.full_name}",
            "html_url": f"https://github.com/{nsoc_repo.full_name}/pull/11",
            "pull_request": {"merged_at": "2026-11-20T10:00:00Z"},
            "created_at": "2026-11-19T10:00:00Z",
        },
        {
            "id": 1002,
            "number": 22,
            "title": "Fix WOCS bug",
            "state": "closed",
            "repository_url": f"https://api.github.com/repos/{wocs_repo.full_name}",
            "html_url": f"https://github.com/{wocs_repo.full_name}/pull/22",
            "pull_request": {"merged_at": "2026-11-21T10:00:00Z"},
            "created_at": "2026-11-20T10:00:00Z",
        },
        {
            "id": 1003,
            "number": 33,
            "title": "Unmonitored repo PR",
            "state": "closed",
            "repository_url": "https://api.github.com/repos/other/unmonitored",
            "html_url": "https://github.com/other/unmonitored/pull/33",
            "pull_request": {"merged_at": "2026-11-22T10:00:00Z"},
        },
    ]

    async def fake_get_pr(token, owner, repo, pr_num):
        return {
            "id": 1000 + pr_num,
            "number": pr_num,
            "title": f"PR {pr_num}",
            "body": "",
            "state": "closed",
            "merged": True,
            "merged_at": "2026-11-20T10:00:00Z",
            "html_url": f"https://github.com/{owner}/{repo}/pull/{pr_num}",
            "user": {"login": acct.github_username},
        }

    with (
        patch("app.services.github_service.search_user_pull_requests", AsyncMock(return_value=search_prs)),
        patch("app.services.github_service.search_user_assigned_issues", AsyncMock(return_value=[])),
        patch("app.services.github_service.get_pull_request", AsyncMock(side_effect=fake_get_pr)),
        patch("app.services.github_service.fetch_open_issues", AsyncMock(return_value=[])),
    ):
        summary = await reconcile_user_contributions(db, contributor_user.id)

    assert summary["prs_synced"] == 2
    assert summary["prs_merged"] == 2
    assert summary["projects_matched"] == 2

    prs = (
        await db.execute(select(PullRequest).where(PullRequest.author_id == contributor_user.id))
    ).scalars().all()
    assert len(prs) == 2
    await db.refresh(contributor_user)
    assert contributor_user.last_contributions_synced_at is not None


async def test_list_issues_my_projects_and_compact_difficulty_filter(
    db: AsyncSession,
    nsoc_repo: Repository,
    wocs_repo: Repository,
    contributor_user: User,
):
    from httpx import ASGITransport, AsyncClient
    from app.api.deps import get_current_user
    from app.db.base import get_db
    from app.main import app
    from app.models.issue import Issue, IssueLabel
    from app.models.pull_request import PullRequest

    # User is only working on nsoc_repo (has a PR there), not wocs_repo.
    db.add(
        PullRequest(
            repository_id=nsoc_repo.id,
            github_pr_id=88001,
            github_pr_number=88,
            title="My NSOC PR",
            state="open",
            github_url=f"https://github.com/{nsoc_repo.full_name}/pull/88",
            author_id=contributor_user.id,
            author_github_username=contributor_user.username,
            is_merged=False,
        )
    )
    my_issue = Issue(
        repository_id=nsoc_repo.id,
        github_issue_id=99001,
        github_issue_number=99,
        title="Unassigned NSOC task",
        state="open",
        github_url=f"https://github.com/{nsoc_repo.full_name}/issues/99",
        is_assigned=False,
    )
    other_issue = Issue(
        repository_id=wocs_repo.id,
        github_issue_id=99002,
        github_issue_number=100,
        title="Unassigned WOCS task",
        state="open",
        github_url=f"https://github.com/{wocs_repo.full_name}/issues/100",
        is_assigned=False,
    )
    assigned_issue = Issue(
        repository_id=nsoc_repo.id,
        github_issue_id=99003,
        github_issue_number=101,
        title="Already assigned NSOC task",
        state="open",
        github_url=f"https://github.com/{nsoc_repo.full_name}/issues/101",
        is_assigned=True,
        assignee_github_username="someone_else",
    )
    db.add_all([my_issue, other_issue, assigned_issue])
    await db.flush()
    db.add_all([
        IssueLabel(issue_id=my_issue.id, name="level3"),
        IssueLabel(issue_id=other_issue.id, name="level 3"),
        IssueLabel(issue_id=assigned_issue.id, name="level3"),
    ])
    await db.commit()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_user] = lambda: contributor_user
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get(
                "/api/v1/issues",
                params={"my_projects": "true", "is_assigned": "false", "difficulty": "level 3"},
            )
            assert resp.status_code == 200
            items = resp.json()
            assert len(items) == 1
            assert items[0]["github_issue_number"] == 99
            assert items[0]["repository_full_name"] == nsoc_repo.full_name
    finally:
        app.dependency_overrides.clear()
