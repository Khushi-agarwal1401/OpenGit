"""Contribution tracking endpoints — assignments, pull requests, points.

Every list endpoint supports the same ``program_slug`` and ``year`` filters so
NSOC and WOCS (and separate program years) are never mixed accidentally.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.models.award import ManualReviewFlag, PointAward
from app.models.issue import Issue, IssueAssignment, IssueLabel
from app.models.program import Program, ProgramYear
from app.models.pull_request import IssuePullRequest, PullRequest
from app.models.repository import Repository
from app.models.user import User
from app.schemas.common import (
    ContributionHistorySchema,
    IssueSchema,
    PointAwardSchema,
    PointsSummarySchema,
    PullRequestHistorySchema,
)
from app.services.scoring_service import DIFFICULTY_LEVELS, get_user_points_summary, normalize_label

router = APIRouter(prefix="/contributions", tags=["contributions"])

REPO_LOAD = (
    selectinload(Repository.program_year).selectinload(ProgramYear.program)
)

PR_LOAD = (
    selectinload(PullRequest.repository).selectinload(Repository.program_year).selectinload(
        ProgramYear.program
    ),
    selectinload(PullRequest.point_award),
    selectinload(PullRequest.manual_review_flags),
    selectinload(PullRequest.issue_links)
    .selectinload(IssuePullRequest.issue)
    .selectinload(Issue.labels),
    selectinload(PullRequest.issue_links)
    .selectinload(IssuePullRequest.issue)
    .selectinload(Issue.point_award),
)

AWARD_LOAD = (
    selectinload(PointAward.program),
    selectinload(PointAward.program_year),
    selectinload(PointAward.issue),
    selectinload(PointAward.pull_request),
)

REASON_EXPLANATIONS = {
    "no_label": "The linked issue has no maintainer difficulty label.",
    "conflicting_labels": "The linked issue has more than one difficulty label.",
    "ambiguous_history": "The issue's difficulty label at merge time could not be confirmed.",
    "no_pr_link": "No valid issue link was found for this pull request.",
    "multiple_prs": "More than one pull request claims this issue; a maintainer must choose.",
    "ambiguous_pr_link": "The issue link is ambiguous and needs maintainer review.",
    "pr_author_mismatch": "The pull request author differs from the linked issue's contributor.",
    "pr_author_not_registered": "The pull request author has not signed in to this tracker.",
    "no_scoring_rule": "No scoring rule exists for the issue's difficulty label and program year.",
    "repo_not_configured": "The repository is not mapped to a supported program year.",
    "unsupported_program": "The repository belongs to a program that this tracker does not score.",
    "repository_mismatch": "The pull request and issue belong to different repositories.",
    "linked_issue_missing": "The linked issue is no longer available.",
}


def _apply_program_filters(query, program_slug: Optional[str], year: Optional[int]):
    if program_slug:
        query = query.where(func.lower(Program.slug) == program_slug.strip().lower())
    if year is not None:
        query = query.where(ProgramYear.year == year)
    return query


def _award_payload(award: PointAward) -> dict:
    issue = award.__dict__.get("issue")
    pull_request = award.__dict__.get("pull_request")
    program = award.__dict__.get("program")
    program_year = award.__dict__.get("program_year")
    return {
        "id": award.id,
        "issue_id": award.issue_id,
        "pull_request_id": award.pull_request_id,
        "user_id": award.user_id,
        "program_id": award.program_id,
        "program_year_id": award.program_year_id,
        "difficulty_label": award.difficulty_label,
        "points_awarded": award.points_awarded,
        "awarded_at": award.awarded_at,
        "award_note": award.award_note,
        "program_slug": getattr(program, "slug", None),
        "program_name": getattr(program, "name", None),
        "program_year": getattr(program_year, "year", None),
        "issue_number": getattr(issue, "github_issue_number", None),
        "issue_title": getattr(issue, "title", None),
        "pull_request_number": getattr(pull_request, "github_pr_number", None),
        "github_url": getattr(issue, "github_url", None),
    }


def _difficulty_labels(issue: Issue | None) -> list[str]:
    if issue is None:
        return []
    return [
        label.name
        for label in issue.labels
        if normalize_label(label.name) in DIFFICULTY_LEVELS
    ]


def _pull_request_status(pr: PullRequest) -> tuple[str, str]:
    """Return a stable status code plus a human explanation for the UI."""
    if pr.point_award is not None:
        award = pr.point_award
        return (
            "awarded",
            f"Awarded {award.points_awarded} points for {award.difficulty_label}.",
        )
    if not pr.is_merged:
        return (
            "not_merged",
            "Points are awarded only after this pull request is merged.",
        )

    pending_flags = [
        flag for flag in pr.manual_review_flags if flag.status == "pending"
    ]
    if pending_flags:
        reason = pending_flags[0].reason.split(":", 1)[0]
        explanation = REASON_EXPLANATIONS.get(
            reason, f"Manual review required ({reason})."
        )
        return ("manual_review", explanation)

    valid_links = [
        link for link in pr.issue_links if link.validation_status == "valid"
    ]
    if not valid_links:
        return (
            "no_linked_issue",
            "No valid linked issue was found, so no points can be awarded.",
        )

    return (
        "pending_label",
        "Merged with a linked issue, but no valid maintainer difficulty label "
        "has been recorded for the program year.",
    )


def _pull_request_payload(pr: PullRequest) -> dict:
    status, explanation = _pull_request_status(pr)
    linked_issues = []
    for link in sorted(pr.issue_links, key=lambda item: item.issue_id.int):
        issue = link.issue
        if issue is None:
            continue
        linked_issues.append(
            {
                "issue_id": issue.id,
                "github_issue_number": issue.github_issue_number,
                "title": issue.title,
                "state": issue.state,
                "difficulty_labels": _difficulty_labels(issue),
                "award": (
                    _award_payload(issue.point_award)
                    if issue.point_award is not None
                    else None
                ),
            }
        )

    return {
        "id": pr.id,
        "github_pr_number": pr.github_pr_number,
        "title": pr.title,
        "state": pr.state,
        "is_merged": pr.is_merged,
        "merged_at": pr.merged_at,
        "created_at": pr.created_at,
        "github_url": pr.github_url,
        "repository_full_name": pr.repository_full_name,
        "program_slug": pr.program_slug,
        "program_year": pr.program_year,
        "linked_issues": linked_issues,
        "award": _award_payload(pr.point_award) if pr.point_award else None,
        "points_status": status,
        "points_explanation": explanation,
    }


async def _load_awards(
    db: AsyncSession,
    user_id: uuid.UUID,
    program_slug: Optional[str],
    year: Optional[int],
    limit: int = 200,
) -> list[PointAward]:
    query = (
        select(PointAward)
        .options(*AWARD_LOAD)
        .join(Program, Program.id == PointAward.program_id)
        .join(ProgramYear, ProgramYear.id == PointAward.program_year_id)
        .where(PointAward.user_id == user_id)
    )
    query = _apply_program_filters(query, program_slug, year)
    result = await db.execute(
        query.order_by(PointAward.awarded_at.desc()).limit(limit)
    )
    return list(result.scalars().all())


@router.post("/me/sync", summary="Reconcile my GitHub PRs and assignments across NSOC/WOCS")
async def sync_my_contributions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.user_sync_service import reconcile_user_contributions

    return await reconcile_user_contributions(db, current_user.id)


async def _background_refresh_user(user_id: uuid.UUID) -> None:
    from app.db.base import AsyncSessionLocal
    from app.services.user_sync_service import reconcile_user_contributions

    try:
        async with AsyncSessionLocal() as bg_db:
            await reconcile_user_contributions(bg_db, user_id)
    except Exception:  # noqa: BLE001
        pass


async def _ensure_user_synced(db: AsyncSession, current_user: User) -> None:
    if settings.APP_ENV.lower() == "test":
        return

    from app.services.user_sync_service import reconcile_user_contributions

    last_synced = current_user.last_contributions_synced_at
    if last_synced is None:
        await reconcile_user_contributions(db, current_user.id)
        return

    if last_synced.tzinfo is None:
        last_synced = last_synced.replace(tzinfo=timezone.utc)
    max_age = timedelta(minutes=max(1, int(settings.SYNC_INTERVAL_MINUTES)))
    if datetime.now(timezone.utc) - last_synced >= max_age:
        asyncio.create_task(_background_refresh_user(current_user.id))


@router.get("/me", summary="Overview of my contributions")
async def get_my_overview(
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_user_synced(db, current_user)
    assignment_query = (
        select(func.count(IssueAssignment.id))
        .join(Issue, Issue.id == IssueAssignment.issue_id)
        .join(Repository, Repository.id == Issue.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(
            IssueAssignment.user_id == current_user.id,
            IssueAssignment.is_current.is_(True),
        )
    )
    assignment_query = _apply_program_filters(
        assignment_query, program_slug, year
    )
    assigned_issues = (await db.execute(assignment_query)).scalar_one()

    pr_query = (
        select(PullRequest)
        .options(
            selectinload(PullRequest.repository)
            .selectinload(Repository.program_year)
            .selectinload(ProgramYear.program)
        )
        .join(Repository, Repository.id == PullRequest.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(PullRequest.author_id == current_user.id)
    )
    pr_query = _apply_program_filters(pr_query, program_slug, year)
    all_prs = list((await db.execute(pr_query)).scalars().all())
    merged_prs = [pr for pr in all_prs if pr.is_merged]
    distinct_repos = {pr.repository_id for pr in all_prs}
    nsoc_repos = {pr.repository_id for pr in all_prs if pr.program_slug == "nsoc"}
    wocs_repos = {pr.repository_id for pr in all_prs if pr.program_slug == "wocs"}
    nsoc_merged = sum(1 for pr in merged_prs if pr.program_slug == "nsoc")
    wocs_merged = sum(1 for pr in merged_prs if pr.program_slug == "wocs")

    points_summary = await get_user_points_summary(
        db, current_user.id, program_slug=program_slug, year=year
    )
    total_points = sum(p["total_points"] for p in points_summary)

    repo_query = (
        select(Program.slug, func.count(Repository.id))
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(Repository.is_monitored.is_(True))
        .group_by(Program.slug)
    )
    if year is not None:
        repo_query = repo_query.where(ProgramYear.year == year)
    repo_rows = (await db.execute(repo_query)).all()
    monitored_repositories = {
        slug: int(count) for slug, count in repo_rows
    }

    active_programs = (
        await db.execute(
            select(Program)
            .where(Program.is_active.is_(True))
            .order_by(Program.name.asc())
        )
    ).scalars().all()
    points_by_slug: dict[str, int] = {}
    for p in points_summary:
        slug_key = p["program_slug"]
        points_by_slug[slug_key] = points_by_slug.get(slug_key, 0) + int(p["total_points"])

    programs_breakdown = []
    for prog in active_programs:
        if program_slug and prog.slug.lower() != program_slug.lower():
            continue
        prog_prs = [pr for pr in all_prs if pr.program_slug == prog.slug]
        prog_merged = sum(1 for pr in merged_prs if pr.program_slug == prog.slug)
        prog_repos = {pr.repository_id for pr in prog_prs}
        programs_breakdown.append(
            {
                "id": str(prog.id),
                "slug": prog.slug,
                "name": prog.name,
                "verification_status": prog.verification_status,
                "official_leaderboard_url": prog.official_leaderboard_url,
                "monitored_repositories": monitored_repositories.get(prog.slug, 0),
                "projects_worked_on": len(prog_repos),
                "pull_requests_opened": len(prog_prs),
                "pull_requests_merged": prog_merged,
                "total_points": points_by_slug.get(prog.slug, 0),
            }
        )

    unassigned_query = (
        select(func.count(Issue.id))
        .join(Repository, Repository.id == Issue.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(
            Repository.is_monitored.is_(True),
            Issue.state == "open",
            Issue.is_assigned.is_(False),
        )
    )
    unassigned_query = _apply_program_filters(
        unassigned_query, program_slug, year
    )
    open_unassigned_issues = (await db.execute(unassigned_query)).scalar_one()

    return {
        "assigned_issues": int(assigned_issues or 0),
        "pull_requests_opened": len(all_prs),
        "pull_requests_merged": len(merged_prs),
        "nsoc_pull_requests_merged": nsoc_merged,
        "wocs_pull_requests_merged": wocs_merged,
        "projects_worked_on": len(distinct_repos),
        "nsoc_projects_worked_on": len(nsoc_repos),
        "wocs_projects_worked_on": len(wocs_repos),
        "total_points": total_points,
        "points_by_program": points_summary,
        "programs_breakdown": programs_breakdown,
        "monitored_repositories": monitored_repositories,
        "monitored_nsoc_repositories": monitored_repositories.get("nsoc", 0),
        "monitored_wocs_repositories": monitored_repositories.get("wocs", 0),
        "open_unassigned_issues": int(open_unassigned_issues or 0),
        "awards_count": sum(p["contributions"] for p in points_summary),
        "last_contributions_synced_at": current_user.last_contributions_synced_at,
    }


@router.get("/me/assignments", response_model=List[IssueSchema])
async def get_my_assignments(
    is_current: bool = True,
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = (
        select(Issue)
        .options(selectinload(Issue.labels), selectinload(Issue.repository).selectinload(
            Repository.program_year
        ).selectinload(ProgramYear.program))
        .join(IssueAssignment, IssueAssignment.issue_id == Issue.id)
        .join(Repository, Repository.id == Issue.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(
            IssueAssignment.user_id == current_user.id,
            IssueAssignment.is_current.is_(is_current),
        )
    )
    query = _apply_program_filters(query, program_slug, year)
    result = await db.execute(query.order_by(IssueAssignment.assigned_at.desc()))
    return result.scalars().unique().all()


@router.get("/me/pull-requests", response_model=List[PullRequestHistorySchema])
async def get_my_pull_requests(
    state: Optional[str] = Query(None, pattern="^(open|closed|merged|all)$"),
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _ensure_user_synced(db, current_user)
    query = (
        select(PullRequest)
        .options(*PR_LOAD)
        .join(Repository, Repository.id == PullRequest.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(PullRequest.author_id == current_user.id)
    )
    if state and state != "all":
        if state == "merged":
            query = query.where(PullRequest.is_merged.is_(True))
        else:
            query = query.where(PullRequest.state == state)
    query = _apply_program_filters(query, program_slug, year)
    result = await db.execute(
        query.order_by(PullRequest.created_at.desc().nullslast()).limit(500)
    )
    prs = result.scalars().unique().all()
    return [_pull_request_payload(pr) for pr in prs]


@router.get("/me/points", response_model=List[PointsSummarySchema])
async def get_my_points(
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_user_points_summary(
        db, current_user.id, program_slug=program_slug, year=year
    )


@router.get("/me/awards", response_model=List[PointAwardSchema])
async def get_my_awards(
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    limit: int = Query(200, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    awards = await _load_awards(
        db, current_user.id, program_slug, year, limit=limit
    )
    return [_award_payload(award) for award in awards]


@router.get("/me/history", response_model=ContributionHistorySchema)
async def get_my_history(
    program_slug: Optional[str] = None,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Full contribution history with an explanation for every points status."""
    await _ensure_user_synced(db, current_user)
    pr_query = (
        select(PullRequest)
        .options(*PR_LOAD)
        .join(Repository, Repository.id == PullRequest.repository_id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(PullRequest.author_id == current_user.id)
    )
    pr_query = _apply_program_filters(pr_query, program_slug, year)
    prs = (
        await db.execute(
            pr_query.order_by(PullRequest.created_at.desc().nullslast()).limit(500)
        )
    ).scalars().unique().all()

    awards = await _load_awards(db, current_user.id, program_slug, year)
    return {
        "pull_requests": [_pull_request_payload(pr) for pr in prs],
        "awards": [_award_payload(award) for award in awards],
    }


@router.post("/me/pull-requests/{pr_id}/ai-assist")
async def assist_my_pull_request(
    pr_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Advisory Gemini PR assistance comparing PR changes against its linked issue."""
    from fastapi import HTTPException
    from app.services import gemini_service

    if not settings.ai_configured:
        raise HTTPException(
            status_code=503,
            detail="AI PR assistance is not configured. Set GEMINI_API_KEY.",
        )

    pr = (
        await db.execute(
            select(PullRequest)
            .options(*PR_LOAD)
            .where(PullRequest.id == pr_id, PullRequest.author_id == current_user.id)
        )
    ).scalar_one_or_none()
    if pr is None:
        raise HTTPException(status_code=404, detail="Pull request not found")

    linked_issue = pr.issue_links[0].issue if pr.issue_links else None
    try:
        return await gemini_service.analyze_pull_request(
            pr_number=pr.github_pr_number,
            pr_title=pr.title,
            pr_body=pr.body or "",
            issue_number=linked_issue.github_issue_number if linked_issue else None,
            issue_title=linked_issue.title if linked_issue else "",
            issue_body=(linked_issue.body or "") if linked_issue else "",
            program_name=pr.program_slug or "",
            repository_full_name=pr.repository_full_name or "",
        )
    except gemini_service.GeminiConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except gemini_service.GeminiQuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini PR assistance failed: {exc}")
