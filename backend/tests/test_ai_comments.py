"""Tests for AI-powered context-aware GitHub comment generation and posting."""
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, get_github_account
from app.core.security import encrypt_token
from app.main import app
from app.models.ai import AIIssueAnalysis, AssignmentCommentDraft
from app.models.issue import Issue, IssueLabel
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.services import ai_service
from app.services.comment_workflow_service import (
    build_issue_snapshot,
    detect_substantial_issue_change,
)


def _mock_openai_response(payload: dict, model: str = "gpt-4o-mini"):
    return SimpleNamespace(
        model=model,
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=json.dumps(payload))
            )
        ],
    )


async def _make_open_issue(
    db: AsyncSession,
    repo: Repository,
    *,
    number: int = 101,
    title: str = "Login button does not submit after valid credentials",
    body: str = "Entering valid credentials and clicking Login in src/auth/login.tsx does nothing.",
    labels: list[str] | None = None,
) -> Issue:
    now = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    issue = Issue(
        repository_id=repo.id,
        github_issue_id=5000 + number,
        github_issue_number=number,
        title=title,
        body=body,
        state="open",
        github_url=f"https://github.com/{repo.full_name}/issues/{number}",
        is_assigned=False,
        updated_at=now,
    )
    db.add(issue)
    await db.flush()
    for lbl in labels or ["bug"]:
        db.add(IssueLabel(issue_id=issue.id, name=lbl))
    await db.flush()
    return issue


def test_quality_checks_reject_generic_timeline_claims_and_invented_files():
    # Generic boilerplate
    generic = ai_service.validate_generated_comment(
        comment_text="Please assign this issue to me.",
        comment_type="assignment_request",
        issue_title="Login button fails on submit",
        issue_body="Clicking login does not call the API.",
    )
    assert not generic["passed"]
    assert not generic["checks"]["non_generic"]

    # Unrealistic timeline
    timeline = ai_service.validate_generated_comment(
        comment_text=(
            "Hi! I will investigate the login button submission handler and fix it "
            "within an hour by tonight. Could you assign this to me?"
        ),
        comment_type="assignment_request",
        issue_title="Login button fails on submit",
        issue_body="Clicking login does not call the API.",
    )
    assert not timeline["passed"]
    assert not timeline["checks"]["no_unrealistic_timeline"]

    # Unverified experience / already completed work
    claims = ai_service.validate_generated_comment(
        comment_text=(
            "Hi! I have 8 years of experience and I already fixed this login bug. "
            "Could you assign this to me?"
        ),
        comment_type="assignment_request",
        issue_title="Login button fails on submit",
        issue_body="Clicking login does not call the API.",
    )
    assert not claims["passed"]
    assert not claims["checks"]["no_unverified_claims"]

    # Invented file path not present in context
    invented = ai_service.validate_generated_comment(
        comment_text=(
            "Hi! I'll investigate `src/secret/hallucinated.ts` to fix the login button. "
            "Could you assign this issue to me?"
        ),
        comment_type="assignment_request",
        issue_title="Login button fails on submit",
        issue_body="Clicking login in src/auth/login.tsx does not call the API.",
        referenced_files=["src/secret/hallucinated.ts"],
    )
    assert not invented["passed"]
    assert not invented["checks"]["no_invented_files"]

    # Grounded file path succeeds
    grounded = ai_service.validate_generated_comment(
        comment_text=(
            "Hi! I would like to work on this login issue. I'll inspect `src/auth/login.tsx` "
            "to trace why the submit handler is not firing and add a test. Could you please assign this to me?"
        ),
        comment_type="assignment_request",
        issue_title="Login button fails on submit",
        issue_body="Clicking login in src/auth/login.tsx does not call the API.",
        referenced_files=["src/auth/login.tsx"],
    )
    assert grounded["passed"]
    assert grounded["checks"]["no_invented_files"]


@pytest.mark.asyncio
async def test_ai_generation_uses_full_context_and_retries_bad_drafts():
    captured_prompts: list[str] = []
    call_count = 0

    async def fake_create(**kwargs):
        nonlocal call_count
        call_count += 1
        captured_prompts.append(kwargs["messages"][1]["content"])
        if call_count == 1:
            # First attempt promises an unrealistic timeline -> triggers auto-retry
            return _mock_openai_response(
                {
                    "comment_type": "assignment_request",
                    "comment": (
                        "Hi! I'll fix the pagination endpoint within an hour by tonight. "
                        "Could you assign this to me?"
                    ),
                    "problem_understood": "Users API lacks pagination",
                    "referenced_files": [],
                    "referenced_technologies": ["FastAPI"],
                }
            )
        return _mock_openai_response(
            {
                "comment_type": "assignment_request",
                "comment": (
                    "Hi! I would like to take up this issue. I'll investigate `backend/app/api/users.py` "
                    "to add page and per_page pagination consistent with existing API conventions and add tests. "
                    "Could you please assign this issue to me?"
                ),
                "problem_understood": "Users endpoint returns unpaginated list",
                "acceptance_criteria_summary": "Support page and per_page query parameters",
                "proposed_approach_summary": "Update users router query and add validation tests",
                "referenced_files": ["backend/app/api/users.py"],
                "referenced_technologies": ["FastAPI"],
                "maintainer_instructions_detected": ["Ask for assignment before opening a PR"],
                "existing_proposals_summary": "",
                "insufficient_info_reason": None,
            }
        )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=fake_create)))
    )

    with patch("app.services.ai_service._get_client", return_value=fake_client):
        result = await ai_service.generate_assignment_draft(
            issue_title="Add pagination to the users API",
            issue_body="The GET /users endpoint returns all rows. Add page and per_page params.",
            labels=["enhancement", "level 2"],
            skills_required=["Python", "FastAPI"],
            contributing_excerpt="Ask for assignment before opening a PR.",
            readme_excerpt="FastAPI service for user management.",
            existing_comments=[
                {
                    "user": {"login": "maintainer1"},
                    "author_association": "OWNER",
                    "body": "Please keep existing response keys intact.",
                }
            ],
            previous_attempts=["PR #12: Draft pagination attempt (state=closed, author=@olduser)"],
            code_context="--- backend/app/api/users.py ---\ndef list_users(): pass",
        )

    assert call_count == 2
    assert "backend/app/api/users.py" in result["comment"]
    assert "within an hour" not in result["comment"]
    assert result["quality_checks"]["passed"] is True
    assert "issue_comments" in result["quality_checks"]["context_sources_used"]
    assert "linked_pull_requests" in result["quality_checks"]["context_sources_used"]
    assert "source_code" in result["quality_checks"]["context_sources_used"]
    assert "maintainer1 (OWNER)" in captured_prompts[0]
    assert "PR #12" in captured_prompts[0]


@pytest.mark.asyncio
async def test_ai_generation_clarification_request_when_insufficient_info():
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=AsyncMock(
                    return_value=_mock_openai_response(
                        {
                            "comment_type": "clarification_request",
                            "comment": (
                                "Hi! I'm interested in helping with this, could you share steps to reproduce "
                                "and the expected behavior so I can understand the scope before requesting assignment?"
                            ),
                            "problem_understood": "Title mentions an error without details.",
                            "referenced_files": [],
                            "referenced_technologies": [],
                            "insufficient_info_reason": "No description, reproduction steps, or code context provided.",
                        }
                    )
                )
            )
        )
    )

    with patch("app.services.ai_service._get_client", return_value=fake_client):
        result = await ai_service.generate_assignment_draft(
            issue_title="App broken",
            issue_body="",
        )

    assert result["comment_type"] == "clarification_request"
    assert result["quality_checks"]["passed"] is True
    assert "?" in result["comment"]


def test_detect_substantial_issue_change():
    now = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    snapshot = build_issue_snapshot(
        title="Add dark mode support",
        body="Support dark mode in Tailwind theme variables and header toggle.",
        labels=["enhancement"],
        updated_at=now,
        comments=[{"id": 10, "body": "Initial note"}],
    )

    # Whitespace-only edit -> NOT substantial
    changed_minor, _ = detect_substantial_issue_change(
        snapshot,
        {
            "title": "Add dark mode support",
            "body": "Support dark mode in Tailwind theme variables and header toggle.  ",
            "labels": [{"name": "enhancement"}],
        },
        [{"id": 10, "body": "Initial note"}],
    )
    assert not changed_minor

    # Body rewrite -> substantial
    changed_body, reasons_body = detect_substantial_issue_change(
        snapshot,
        {
            "title": "Add dark mode support",
            "body": "Actually, implement a full custom CSS token compiler and migrate all charts to SVG.",
            "labels": [{"name": "enhancement"}],
        },
        [{"id": 10, "body": "Initial note"}],
    )
    assert changed_body
    assert any("description" in r.lower() for r in reasons_body)

    # New comment -> substantial
    changed_comment, reasons_comment = detect_substantial_issue_change(
        snapshot,
        {
            "title": "Add dark mode support",
            "body": "Support dark mode in Tailwind theme variables and header toggle.",
            "labels": [{"name": "enhancement"}],
        },
        [{"id": 10, "body": "Initial note"}, {"id": 11, "body": "I already opened a PR for this!"}],
    )
    assert changed_comment
    assert any("comment" in r.lower() for r in reasons_comment)


@pytest.mark.asyncio
async def test_end_to_end_draft_edit_approve_post_and_duplicate_block(
    db: AsyncSession,
    nsoc_repo: Repository,
    contributor_user: User,
):
    issue = await _make_open_issue(db, nsoc_repo, number=201)
    gh_account = (
        await db.execute(select(GithubAccount).where(GithubAccount.user_id == contributor_user.id))
    ).scalar_one()
    gh_account.access_token_encrypted = encrypt_token("ghp_test_token")
    await db.commit()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: contributor_user
    app.dependency_overrides[get_github_account] = lambda: gh_account

    live_issue_payload = {
        "number": 201,
        "title": issue.title,
        "body": issue.body,
        "state": "open",
        "assignees": [],
        "labels": [{"name": "bug"}],
        "updated_at": "2026-12-01T10:00:00Z",
    }

    draft_gen_mock = AsyncMock(
        side_effect=[
            {
                "comment": (
                    "Hi! I would like to work on the login button issue in `src/auth/login.tsx`. "
                    "I'll trace the form submission handler and add tests. Could you assign this to me?"
                ),
                "comment_type": "assignment_request",
                "model_used": "gpt-4o-mini",
                "generated_at": datetime.now(timezone.utc),
                "quality_checks": {"passed": True, "checks": {"relevant_to_issue": True}, "warnings": []},
            },
            {
                "comment": (
                    "Hello! I'm interested in investigating why the login button in `src/auth/login.tsx` "
                    "ignores valid credentials and adding regression tests. May I be assigned?"
                ),
                "comment_type": "assignment_request",
                "model_used": "gpt-4o-mini",
                "generated_at": datetime.now(timezone.utc),
                "quality_checks": {"passed": True, "checks": {"relevant_to_issue": True}, "warnings": []},
            },
        ]
    )

    try:
        with (
            patch("app.services.github_service.get_issue", AsyncMock(return_value=live_issue_payload)),
            patch("app.services.github_service.get_issue_comments", AsyncMock(return_value=[])),
            patch("app.services.github_service.get_repository_readme", AsyncMock(return_value="OpenGit README")),
            patch("app.services.github_service.get_repository_contributing", AsyncMock(return_value="Ask before PR")),
            patch("app.services.github_service.get_repository_code_context", AsyncMock(return_value="")),
            patch("app.services.github_service.get_issue_cross_referenced_prs", AsyncMock(return_value=[])),
            patch("app.services.ai_service.generate_assignment_draft", draft_gen_mock),
            patch(
                "app.services.github_service.post_issue_comment",
                AsyncMock(
                    return_value={
                        "id": 987654321,
                        "html_url": "https://github.com/nsoc-org/project-alpha/issues/201#issuecomment-987654321",
                    }
                ),
            ),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 1. Generate initial draft
                res1 = await client.post(f"/api/v1/issues/{issue.id}/assignment-draft")
                assert res1.status_code == 201
                d1 = res1.json()
                assert d1["model_used"] == "gpt-4o-mini"
                assert d1["approval_status"] == "pending"
                assert d1["posting_status"] == "not_posted"
                assert d1["issue_url"] == issue.github_url

                # 2. Regenerate produces a new draft and supersedes the old one
                res2 = await client.post(
                    f"/api/v1/issues/{issue.id}/assignment-draft",
                    json={"regenerate": True},
                )
                assert res2.status_code == 201
                d2 = res2.json()
                assert d2["id"] != d1["id"]

                # 3. Posting without approval fails
                unapproved = await client.post(
                    f"/api/v1/issues/{issue.id}/post-assignment-request/{d2['id']}",
                    json={"draft_text": d2["draft_text"], "approved": False},
                )
                assert unapproved.status_code == 400

                # 4. Edit and approve -> posts to GitHub and preserves original + final comment
                edited_text = d2["draft_text"] + " Thanks!"
                posted = await client.post(
                    f"/api/v1/issues/{issue.id}/post-assignment-request/{d2['id']}",
                    json={"draft_text": edited_text, "approved": True},
                )
                assert posted.status_code == 200
                p = posted.json()
                assert p["status"] == "posted"
                assert p["approval_status"] == "approved"
                assert p["posting_status"] == "posted"
                assert p["posted_comment_id"] == 987654321
                assert p["posted_comment_url"].endswith("#issuecomment-987654321")
                assert p["generated_comment"] == d2["draft_text"]
                assert p["final_comment"] == edited_text

                # 5. Duplicate generation / posting is blocked
                dup_gen = await client.post(f"/api/v1/issues/{issue.id}/assignment-draft")
                assert dup_gen.status_code == 409
                dup_post = await client.post(
                    f"/api/v1/issues/{issue.id}/post-assignment-request/{d2['id']}",
                    json={"draft_text": edited_text, "approved": True},
                )
                assert dup_post.status_code == 409
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_substantial_issue_change_before_posting_triggers_reanalysis_and_regeneration(
    db: AsyncSession,
    nsoc_repo: Repository,
    contributor_user: User,
):
    issue = await _make_open_issue(
        db,
        nsoc_repo,
        number=202,
        title="Add dark mode support",
        body="Add dark theme styling.",
    )
    gh_account = (
        await db.execute(select(GithubAccount).where(GithubAccount.user_id == contributor_user.id))
    ).scalar_one()
    gh_account.access_token_encrypted = encrypt_token("ghp_test_token")
    await db.commit()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: contributor_user
    app.dependency_overrides[get_github_account] = lambda: gh_account

    initial_gh_issue = {
        "number": 202,
        "title": "Add dark mode support",
        "body": "Add dark theme styling.",
        "state": "open",
        "assignees": [],
        "labels": [{"name": "enhancement"}],
        "updated_at": "2026-12-01T10:00:00Z",
    }
    updated_gh_issue = {
        "number": 202,
        "title": "Add dark mode and high-contrast theme support",
        "body": (
            "Requirements changed: implement both dark mode and WCAG high-contrast theme tokens "
            "using CSS custom properties in globals.css and persist user preference."
        ),
        "state": "open",
        "assignees": [],
        "labels": [{"name": "enhancement"}, {"name": "accessibility"}],
        "updated_at": (datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc) + timedelta(hours=1)).isoformat(),
    }

    post_comment_mock = AsyncMock()
    reanalyze_mock = AsyncMock(
        return_value={
            "plain_explanation": "Updated scope includes dark mode and high-contrast tokens.",
            "expected_outcome": "Both themes work and persist.",
            "skills_required": ["CSS", "React"],
            "difficulty_estimate": "Level 2",
            "implementation_approach": "Add CSS variables in globals.css.",
            "files_to_investigate": ["globals.css"],
            "complexity_assessment": "Moderate",
            "confidence_score": 0.9,
            "model_used": "gpt-4o-mini",
            "raw_response": {},
        }
    )
    draft_mock = AsyncMock(
        side_effect=[
            {
                "comment": "Hi! I'd like to add dark mode styling support. Could you assign this to me?",
                "comment_type": "assignment_request",
                "model_used": "gpt-4o-mini",
                "generated_at": datetime.now(timezone.utc),
                "quality_checks": {"passed": True, "checks": {}, "warnings": []},
            },
            {
                "comment": (
                    "Hi! I reviewed the updated requirements for dark mode and high-contrast CSS tokens "
                    "in `globals.css`. I'd like to implement both themes and persistence. Could you assign this to me?"
                ),
                "comment_type": "assignment_request",
                "model_used": "gpt-4o-mini",
                "generated_at": datetime.now(timezone.utc),
                "quality_checks": {"passed": True, "checks": {}, "warnings": []},
            },
        ]
    )

    try:
        with (
            patch(
                "app.services.github_service.get_issue",
                AsyncMock(side_effect=[initial_gh_issue, updated_gh_issue]),
            ),
            patch("app.services.github_service.get_issue_comments", AsyncMock(return_value=[])),
            patch("app.services.github_service.get_repository_readme", AsyncMock(return_value="")),
            patch("app.services.github_service.get_repository_contributing", AsyncMock(return_value="")),
            patch("app.services.github_service.get_repository_code_context", AsyncMock(return_value="")),
            patch("app.services.github_service.get_issue_cross_referenced_prs", AsyncMock(return_value=[])),
            patch("app.services.ai_service.analyze_issue", reanalyze_mock),
            patch("app.services.ai_service.generate_assignment_draft", draft_mock),
            patch("app.services.github_service.post_issue_comment", post_comment_mock),
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                res1 = await client.post(f"/api/v1/issues/{issue.id}/assignment-draft")
                assert res1.status_code == 201
                old_draft = res1.json()

                # Attempt to post -> detects substantial change, does NOT post, re-analyzes & regenerates
                res_post = await client.post(
                    f"/api/v1/issues/{issue.id}/post-assignment-request/{old_draft['id']}",
                    json={"draft_text": old_draft["draft_text"], "approved": True},
                )
                assert res_post.status_code == 409
                body = res_post.json()
                assert body["code"] == "issue_changed_substantially"
                assert "regenerated_draft" in body
                assert body["regenerated_draft"]["id"] != old_draft["id"]
                assert "high-contrast" in body["regenerated_draft"]["draft_text"]
                post_comment_mock.assert_not_awaited()
                reanalyze_mock.assert_awaited_once()

                # Old draft is marked stale / blocked_stale in DB
                old_row = (
                    await db.execute(
                        select(AssignmentCommentDraft).where(
                            AssignmentCommentDraft.id == uuid.UUID(old_draft["id"])
                        )
                    )
                ).scalar_one()
                assert old_row.status == "stale"
                assert old_row.posting_status == "blocked_stale"

                # Issue analysis was refreshed
                analysis_row = (
                    await db.execute(
                        select(AIIssueAnalysis).where(AIIssueAnalysis.issue_id == issue.id)
                    )
                ).scalar_one_or_none()
                assert analysis_row is not None
                assert "high-contrast" in (analysis_row.plain_explanation or "")
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_posting_blocked_if_issue_assigned_or_closed_on_github(
    db: AsyncSession,
    nsoc_repo: Repository,
    contributor_user: User,
):
    issue = await _make_open_issue(db, nsoc_repo, number=203)
    gh_account = (
        await db.execute(select(GithubAccount).where(GithubAccount.user_id == contributor_user.id))
    ).scalar_one()
    gh_account.access_token_encrypted = encrypt_token("ghp_test_token")
    draft = AssignmentCommentDraft(
        issue_id=issue.id,
        user_id=contributor_user.id,
        draft_text="Hi! I would like to investigate this issue and add tests. Please assign me.",
        generated_comment="Hi! I would like to investigate this issue and add tests. Please assign me.",
        status="pending",
        approval_status="pending",
        posting_status="not_posted",
    )
    db.add(draft)
    await db.commit()

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: contributor_user
    app.dependency_overrides[get_github_account] = lambda: gh_account

    try:
        with (
            patch(
                "app.services.github_service.get_issue",
                AsyncMock(
                    return_value={
                        "number": 203,
                        "title": issue.title,
                        "body": issue.body,
                        "state": "open",
                        "assignees": [{"login": "another_dev"}],
                    }
                ),
            ),
            patch("app.services.github_service.get_issue_comments", AsyncMock(return_value=[])),
            patch("app.services.github_service.post_issue_comment", AsyncMock()) as post_mock,
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                res = await client.post(
                    f"/api/v1/issues/{issue.id}/post-assignment-request/{draft.id}",
                    json={"draft_text": draft.draft_text, "approved": True},
                )
                assert res.status_code == 409
                assert "assigned" in res.json()["detail"].lower()
                post_mock.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()
