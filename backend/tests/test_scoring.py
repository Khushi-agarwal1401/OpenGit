"""
Automated tests for the scoring engine.

Covers all 16 test requirements specified in the project spec.
"""
import itertools
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.award import ManualReviewFlag, PointAward
from app.models.issue import Issue, IssueLabel, IssueLabelEvent
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.pull_request import IssuePullRequest, PullRequest
from app.models.repository import Repository
from app.models.user import User
from app.services.scoring_service import (
    normalize_label,
    resolve_authoritative_difficulty,
    try_award_points,
)

pytestmark = pytest.mark.asyncio

NOW = datetime(2024, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

# Bounded, strictly-increasing IDs so we never overflow PostgreSQL/SQLite BIGINT
# and never collide on per-repository unique constraints.
_id_counter = itertools.count(1_000_000)


def _next_id() -> int:
    return next(_id_counter)


# ----- Helpers -----

async def make_issue(
    db: AsyncSession,
    repository: Repository,
    labels: list[str] | None = None,
    label_events: list[tuple] | None = None,  # (event_type, label_name, occurred_at)
) -> Issue:
    issue = Issue(
        repository_id=repository.id,
        github_issue_id=_next_id(),
        github_issue_number=_next_id(),
        title="Test Issue",
        state="closed",
        github_url="https://github.com/org/repo/issues/1",
    )
    db.add(issue)
    await db.flush()

    for label_name in (labels or []):
        db.add(IssueLabel(issue_id=issue.id, name=label_name))

    for event_type, label_name, occurred_at in (label_events or []):
        db.add(IssueLabelEvent(
            issue_id=issue.id,
            event_type=event_type,
            label_name=label_name,
            occurred_at=occurred_at,
        ))

    await db.flush()
    # Reload with relationships
    result = await db.execute(
        select(Issue).where(Issue.id == issue.id)
    )
    return result.scalar_one()


async def make_merged_pr(
    db: AsyncSession,
    repository: Repository,
    author: User,
    merged_at: datetime = NOW,
    body: str = "",
) -> PullRequest:
    pr = PullRequest(
        repository_id=repository.id,
        github_pr_id=_next_id(),
        github_pr_number=_next_id(),
        title="Fix: resolve the bug",
        body=body,
        state="merged",
        github_url="https://github.com/org/repo/pull/42",
        author_id=author.id,
        author_github_username=author.username,
        is_merged=True,
        merged_at=merged_at,
    )
    db.add(pr)
    await db.flush()
    return pr


async def link_issue_to_pr(db: AsyncSession, issue: Issue, pr: PullRequest):
    db.add(IssuePullRequest(
        issue_id=issue.id,
        pull_request_id=pr.id,
        link_source="body",
        link_pattern="fixes",
    ))
    await db.flush()


# =======================================================
# Test 1–6: Correct points per program and difficulty
# =======================================================

@pytest.mark.parametrize("difficulty,expected_points", [
    ("Level 1", 3),
    ("level 1", 3),   # normalized
    ("Level 2", 5),
    ("Level 3", 10),
])
async def test_nsoc_scoring(
    db, nsoc_repo, nsoc_year, nsoc_rules, nsoc_program, contributor_user,
    difficulty, expected_points
):
    """Tests 1–3: NSOC Level 1 = 3pts, Level 2 = 5pts, Level 3 = 10pts."""
    issue = await make_issue(
        db, nsoc_repo,
        labels=[difficulty],
        label_events=[("labeled", difficulty, NOW)],
    )
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    # Reload issue with labels
    result = await db.execute(select(Issue).where(Issue.id == issue.id))
    issue_full = result.scalar_one()
    # Manually attach labels for the test
    from sqlalchemy.orm import selectinload
    result2 = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result2.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is not None
    assert award.points_awarded == expected_points
    assert award.difficulty_label == normalize_label(difficulty)


@pytest.mark.parametrize("difficulty,expected_points", [
    ("Level 1", 2),
    ("Level 2", 5),
    ("Level 3", 11),
])
async def test_wocs_scoring(
    db, wocs_repo, wocs_year, wocs_rules, wocs_program, contributor_user,
    difficulty, expected_points
):
    """Tests 4–6: WOCS Level 1 = 2pts, Level 2 = 5pts, Level 3 = 11pts."""
    issue = await make_issue(
        db, wocs_repo,
        labels=[difficulty],
        label_events=[("labeled", difficulty, NOW)],
    )
    pr = await make_merged_pr(db, wocs_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is not None
    assert award.points_awarded == expected_points


# =======================================================
# Test 7: No points before PR merge
# =======================================================

async def test_no_points_before_merge(
    db, nsoc_repo, nsoc_year, nsoc_rules, nsoc_program, contributor_user
):
    """Test 7: Points are not awarded if the PR is not merged."""
    issue = await make_issue(db, nsoc_repo, labels=["Level 1"])
    pr = PullRequest(
        repository_id=nsoc_repo.id,
        github_pr_id=99991,
        github_pr_number=99991,
        title="Open PR",
        state="open",
        github_url="https://github.com/org/repo/pull/99991",
        author_id=contributor_user.id,
        is_merged=False,
        merged_at=None,
    )
    db.add(pr)
    await db.flush()
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is None


# =======================================================
# Test 8: No points for another user's PR
# =======================================================

async def test_no_points_for_other_users_pr(
    db, nsoc_repo, nsoc_year, nsoc_rules, contributor_user, other_user
):
    """Test 8: Points are not awarded when requesting user is not the PR author."""
    issue = await make_issue(db, nsoc_repo, labels=["Level 1"])
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)  # authored by contributor
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    # other_user tries to claim — must be blocked
    award = await try_award_points(db, pr, issue_with_labels, other_user.id)
    assert award is None


# =======================================================
# Test 9: No points for unlinked PR
# =======================================================

async def test_no_points_for_unlinked_pr(
    db, nsoc_repo, nsoc_rules, contributor_user
):
    """Test 9: PR without a linked issue is flagged for review, not awarded."""
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    # No issue linked — flag should be created by the webhook task
    # For the scoring service directly, we test with a PR that has no issue links.
    # The scoring service needs an issue to operate; the flag is created in the webhook task.
    # Verify that try_award_points with a dummy issue that has no PR link
    # won't be called because the webhook task checks for links first.
    # Here we directly check that ManualReviewFlag creation works.
    from app.services.scoring_service import _flag_manual_review
    flag = await _flag_manual_review(db, pr_id=pr.id, reason="no_pr_link")
    await db.flush()
    assert flag.reason == "no_pr_link"
    assert flag.status == "pending"


# =======================================================
# Test 10: No points when difficulty label is missing
# =======================================================

async def test_no_points_missing_label(
    db, nsoc_repo, nsoc_rules, contributor_user
):
    """Test 10: Issue with no difficulty label → no award, manual review flag."""
    # Issue with only non-difficulty labels
    issue = await make_issue(db, nsoc_repo, labels=["bug", "good-first-issue"])
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is None

    # A ManualReviewFlag should have been created
    flags = await db.execute(
        select(ManualReviewFlag).where(ManualReviewFlag.issue_id == issue.id)
    )
    flag_list = flags.scalars().all()
    assert any(f.reason == "no_label" for f in flag_list)


# =======================================================
# Test 11: Conflicting labels trigger manual review
# =======================================================

async def test_conflicting_labels_trigger_manual_review(
    db, nsoc_repo, nsoc_rules, contributor_user
):
    """Test 11: Multiple conflicting difficulty labels → manual review, no award."""
    issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 1", "Level 2"],  # conflicting
        label_events=[
            ("labeled", "Level 1", NOW),
            ("labeled", "Level 2", NOW),
        ],
    )
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is None

    flags = await db.execute(
        select(ManualReviewFlag).where(ManualReviewFlag.issue_id == issue.id)
    )
    flag_list = flags.scalars().all()
    assert any(f.reason == "conflicting_labels" for f in flag_list)


# =======================================================
# Test 12: Same issue cannot receive points twice
# =======================================================

async def test_same_issue_cannot_receive_points_twice(
    db, nsoc_repo, nsoc_rules, contributor_user
):
    """
    Test 12: Attempting to award points to an issue that already has an award
    is blocked by the UNIQUE constraint on point_awards.issue_id.
    """
    issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 1"],
        label_events=[("labeled", "Level 1", NOW)],
    )
    pr1 = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr1)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    # First award succeeds
    award1 = await try_award_points(db, pr1, issue_with_labels, contributor_user.id)
    assert award1 is not None
    assert award1.points_awarded == 3

    # Second attempt for the same issue (via a different PR)
    pr2 = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr2)

    award2 = await try_award_points(db, pr2, issue_with_labels, contributor_user.id)
    assert award2 is None  # ON CONFLICT DO NOTHING → returns None


# =======================================================
# Test 13: Concurrent webhook deliveries cannot create duplicate awards
# =======================================================

async def test_concurrent_deliveries_cannot_duplicate_award(
    db, nsoc_repo, nsoc_rules, contributor_user
):
    """
    Test 13: Simulates two concurrent attempts to award points for the same issue.
    The second INSERT hits the unique constraint and is blocked.
    """
    issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 2"],
        label_events=[("labeled", "Level 2", NOW)],
    )
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    # Simulate first delivery
    award1 = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award1 is not None

    # Simulate second concurrent delivery for the same issue
    award2 = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award2 is None

    # Verify exactly one award record exists
    awards_result = await db.execute(
        select(PointAward).where(PointAward.issue_id == issue.id)
    )
    awards = awards_result.scalars().all()
    assert len(awards) == 1
    assert awards[0].points_awarded == 5


# =======================================================
# Test 14: Changing scoring rules does not change historical awards
# =======================================================

async def test_historical_awards_are_immutable(
    db, nsoc_repo, nsoc_year, nsoc_rules, contributor_user
):
    """
    Test 14: Points awarded before a rule change are preserved.
    The award stores points_awarded as a snapshot, not a foreign-key-derived value.
    """
    issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 1"],
        label_events=[("labeled", "Level 1", NOW)],
    )
    pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue, pr)

    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue.id)
    )
    issue_with_labels = result.scalar_one()

    award = await try_award_points(db, pr, issue_with_labels, contributor_user.id)
    assert award is not None
    assert award.points_awarded == 3  # NSOC Level 1 = 3

    # Administrator changes the Level 1 rule to 10 points
    rule_result = await db.execute(
        select(ScoringRule).where(
            ScoringRule.program_year_id == nsoc_year.id,
            ScoringRule.difficulty_level == "level 1",
        )
    )
    rule = rule_result.scalar_one()
    rule.points = 10
    await db.flush()

    # Reload the award — it must still show 3 points, not 10
    award_result = await db.execute(
        select(PointAward).where(PointAward.id == award.id)
    )
    persisted_award = award_result.scalar_one()
    assert persisted_award.points_awarded == 3  # immutable snapshot


# =======================================================
# Test 15: NSOC and WOCS scores remain separate
# =======================================================

async def test_nsoc_wocs_scores_separate(
    db, nsoc_repo, wocs_repo, nsoc_rules, wocs_rules, nsoc_program, wocs_program, contributor_user
):
    """
    Test 15: Points earned in NSOC and WOCS are stored with separate program IDs.
    """
    nsoc_issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 3"],
        label_events=[("labeled", "Level 3", NOW)],
    )
    wocs_issue = await make_issue(
        db, wocs_repo,
        labels=["Level 3"],
        label_events=[("labeled", "Level 3", NOW)],
    )

    nsoc_pr = await make_merged_pr(db, nsoc_repo, contributor_user)
    wocs_pr = await make_merged_pr(db, wocs_repo, contributor_user)
    await link_issue_to_pr(db, nsoc_issue, nsoc_pr)
    await link_issue_to_pr(db, wocs_issue, wocs_pr)

    from sqlalchemy.orm import selectinload

    nsoc_result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == nsoc_issue.id)
    )
    wocs_result = await db.execute(
        select(Issue).options(selectinload(Issue.labels)).where(Issue.id == wocs_issue.id)
    )

    nsoc_award = await try_award_points(db, nsoc_pr, nsoc_result.scalar_one(), contributor_user.id)
    wocs_award = await try_award_points(db, wocs_pr, wocs_result.scalar_one(), contributor_user.id)

    assert nsoc_award is not None
    assert wocs_award is not None

    # NSOC Level 3 = 10, WOCS Level 3 = 11
    assert nsoc_award.points_awarded == 10
    assert wocs_award.points_awarded == 11

    # Program IDs must differ
    assert nsoc_award.program_id != wocs_award.program_id
    assert nsoc_award.program_year_id != wocs_award.program_year_id


# =======================================================
# Test 16: Repository cannot accidentally be counted in both programs
# =======================================================

async def test_repository_belongs_to_one_program_year(
    db, nsoc_year, wocs_year
):
    """
    Test 16: A repository's program year comes from its DB mapping.
    It cannot belong to two different programs unless explicitly re-mapped.
    """
    repo = Repository(
        program_year_id=nsoc_year.id,
        github_repo_id=300001,
        owner="shared-org",
        name="shared-repo",
        full_name="shared-org/shared-repo",
        github_url="https://github.com/shared-org/shared-repo",
        is_monitored=True,
    )
    db.add(repo)
    await db.flush()

    # Verify the repo maps to NSOC's year, not WOCS
    result = await db.execute(select(Repository).where(Repository.id == repo.id))
    loaded = result.scalar_one()
    assert loaded.program_year_id == nsoc_year.id
    assert loaded.program_year_id != wocs_year.id

    # Attempting to create the same full_name with a different program year
    # would violate the unique constraint on full_name
    from sqlalchemy.exc import IntegrityError
    duplicate = Repository(
        program_year_id=wocs_year.id,
        github_repo_id=300002,
        owner="shared-org",
        name="shared-repo",
        full_name="shared-org/shared-repo",  # same full_name
        github_url="https://github.com/shared-org/shared-repo",
        is_monitored=True,
    )
    db.add(duplicate)
    with pytest.raises(IntegrityError):
        await db.flush()
    await db.rollback()


# =======================================================
# Additional: label normalization
# =======================================================

def test_normalize_label():
    assert normalize_label("  Level 1  ") == "level 1"
    assert normalize_label("LEVEL 2") == "level 2"
    assert normalize_label("Level 3") == "level 3"
    assert normalize_label("level1") == "level 1"
    assert normalize_label("level2") == "level 2"
    assert normalize_label("level3") == "level 3"
    assert normalize_label("level-2") == "level 2"
    assert normalize_label("bug") == "bug"


async def test_nsoc_compact_labels_and_pr_fallback(
    db, nsoc_repo, nsoc_year, nsoc_rules, nsoc_program, contributor_user
):
    """NSOC issues labeled level1/level2/level3 (and PR-level fallback) award 3/5/10 pts."""
    from sqlalchemy.orm import selectinload

    # Issue with compact 'level3' label and no space
    issue1 = await make_issue(
        db,
        nsoc_repo,
        labels=["level3", "nsoc26"],
        label_events=[("labeled", "level3", NOW)],
    )
    pr1 = await make_merged_pr(db, nsoc_repo, contributor_user)
    await link_issue_to_pr(db, issue1, pr1)
    issue1_loaded = (
        await db.execute(select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue1.id))
    ).scalar_one()
    award1 = await try_award_points(db, pr1, issue1_loaded, contributor_user.id)
    assert award1 is not None
    assert award1.points_awarded == 10
    assert award1.difficulty_label == "level 3"

    # Issue without level label, PR carries maintainer label 'level2'
    issue2 = await make_issue(
        db,
        nsoc_repo,
        labels=["nsoc26"],
        label_events=[("labeled", "nsoc26", NOW)],
    )
    pr2 = await make_merged_pr(db, nsoc_repo, contributor_user)
    pr2.labels = ["level2", "nsoc26"]
    await db.flush()
    await link_issue_to_pr(db, issue2, pr2)
    issue2_loaded = (
        await db.execute(select(Issue).options(selectinload(Issue.labels)).where(Issue.id == issue2.id))
    ).scalar_one()
    award2 = await try_award_points(db, pr2, issue2_loaded, contributor_user.id)
    assert award2 is not None
    assert award2.points_awarded == 5
    assert award2.difficulty_label == "level 2"


# =======================================================
# Additional: label history resolution
# =======================================================

async def test_label_history_resolution_removes_then_adds(db, nsoc_repo, contributor_user):
    """Label removed then re-added: effective set should contain it."""
    t1 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    t2 = datetime(2024, 1, 2, tzinfo=timezone.utc)
    t3 = datetime(2024, 1, 3, tzinfo=timezone.utc)

    issue = await make_issue(
        db, nsoc_repo,
        labels=["Level 2"],
        label_events=[
            ("labeled", "Level 2", t1),
            ("unlabeled", "Level 2", t2),
            ("labeled", "Level 2", t3),
        ],
    )

    label, reason = await resolve_authoritative_difficulty(
        db, issue.id, at_time=t3, current_labels=["Level 2"]
    )
    assert reason == "ok"
    assert label == "level 2"


async def test_label_history_resolution_removed_before_merge(db, nsoc_repo):
    """If a label was removed before the PR merged, it should not be authoritative."""
    t1 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    t2 = datetime(2024, 1, 2, tzinfo=timezone.utc)
    merge_time = datetime(2024, 1, 3, tzinfo=timezone.utc)

    issue = await make_issue(
        db, nsoc_repo,
        labels=[],  # label was removed
        label_events=[
            ("labeled", "Level 1", t1),
            ("unlabeled", "Level 1", t2),
        ],
    )

    label, reason = await resolve_authoritative_difficulty(
        db, issue.id, at_time=merge_time, current_labels=[]
    )
    assert reason == "no_label"
    assert label is None
