"""Leaderboard endpoints — separate per program and program year.

NSOC and WOCS are never combined, and scores never mix across program years.
All queries are portable SQLAlchemy ORM constructs (PostgreSQL and SQLite).
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, get_db
from app.models.award import PointAward
from app.models.issue import Issue
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.pull_request import IssuePullRequest, PullRequest
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.schemas.common import LeaderboardEntrySchema
from app.services.scoring_service import (
    _CANONICAL_TO_DIFFICULTY_WORD,
    _DIFFICULTY_TO_CANONICAL_LEVEL,
    _extract_difficulty_labels,
    normalize_label,
)

router = APIRouter(prefix="/leaderboard", tags=["leaderboard"])


async def _resolve_program_year(
    db: AsyncSession, program_slug: str, year: int
) -> tuple[Program, ProgramYear]:
    result = await db.execute(
        select(Program, ProgramYear)
        .join(ProgramYear, ProgramYear.program_id == Program.id)
        .where(
            func.lower(Program.slug) == program_slug.strip().lower(),
            ProgramYear.year == year,
        )
    )
    row = result.first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No leaderboard exists for program '{program_slug}' in {year}.",
        )
    return row[0], row[1]


@router.get("/years", summary="Program years that have awarded points")
async def list_leaderboard_years(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Frontends use this to build year selectors without hard-coding values."""
    rows = (
        await db.execute(
            select(
                Program.slug,
                Program.name,
                Program.official_leaderboard_url,
                Program.verification_status,
                ProgramYear.year,
                ProgramYear.label,
                func.count(PointAward.id).label("awards"),
            )
            .join(ProgramYear, ProgramYear.program_id == Program.id)
            .outerjoin(PointAward, PointAward.program_year_id == ProgramYear.id)
            .where(Program.is_active.is_(True), Program.verification_status == "verified")
            .order_by(Program.slug, ProgramYear.year.desc())
            .group_by(
                Program.slug,
                Program.name,
                Program.official_leaderboard_url,
                Program.verification_status,
                ProgramYear.year,
                ProgramYear.label,
            )
        )
    ).all()
    return [
        {
            "program_slug": row.slug,
            "program_name": row.name,
            "official_leaderboard_url": row.official_leaderboard_url,
            "verification_status": row.verification_status,
            "year": int(row.year),
            "label": row.label,
            "awards": int(row.awards or 0),
        }
        for row in rows
    ]


@router.get("/{program_slug}/{year}", response_model=List[LeaderboardEntrySchema])
async def get_leaderboard(
    program_slug: str,
    year: int,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Return the leaderboard for one program and one program year."""
    if year < 2000 or year > 2100:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Year must be between 2000 and 2100.",
        )
    program, program_year = await _resolve_program_year(db, program_slug, year)
    if program.verification_status != "verified":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This program is pending verification and does not appear on public leaderboards yet.",
        )

    total_points = func.sum(PointAward.points_awarded).label("total_points")
    contributions = func.count(PointAward.id).label("contributions")
    rows = (
        await db.execute(
            select(
                GithubAccount.github_username,
                GithubAccount.avatar_url,
                total_points,
                contributions,
            )
            .join(User, User.id == PointAward.user_id)
            .join(GithubAccount, GithubAccount.user_id == User.id)
            .where(
                PointAward.program_id == program.id,
                PointAward.program_year_id == program_year.id,
            )
            .group_by(GithubAccount.github_username, GithubAccount.avatar_url)
        )
    ).all()

    by_user: dict[str, dict] = {}
    for row in rows:
        key = row.github_username.lower()
        by_user[key] = {
            "github_username": row.github_username,
            "avatar_url": row.avatar_url,
            "total_points": int(row.total_points or 0),
            "contributions": int(row.contributions or 0),
        }

    # Include public merged PR activity in monitored repos for contributors
    # who have not signed in yet (or whose awards are not created yet).
    awarded_rows = (
        await db.execute(
            select(PointAward.pull_request_id, PointAward.issue_id).where(
                PointAward.program_year_id == program_year.id
            )
        )
    ).all()
    awarded_pr_ids = {r[0] for r in awarded_rows}
    awarded_issue_ids = {r[1] for r in awarded_rows}

    rules = (
        await db.execute(
            select(ScoringRule).where(ScoringRule.program_year_id == program_year.id)
        )
    ).scalars().all()
    rules_map = {normalize_label(r.difficulty_level): int(r.points) for r in rules}

    if rules_map:
        public_prs = (
            await db.execute(
                select(PullRequest)
                .options(
                    selectinload(PullRequest.issue_links)
                    .selectinload(IssuePullRequest.issue)
                    .selectinload(Issue.labels)
                )
                .join(Repository, Repository.id == PullRequest.repository_id)
                .where(
                    Repository.program_year_id == program_year.id,
                    Repository.is_monitored.is_(True),
                    PullRequest.is_merged.is_(True),
                    PullRequest.author_github_username.is_not(None),
                )
            )
        ).scalars().all()

        for pr in public_prs:
            if pr.id in awarded_pr_ids:
                continue
            username = (pr.author_github_username or "").strip()
            if not username:
                continue

            matched_pts: int | None = None
            linked_issues = [
                lnk.issue
                for lnk in (pr.issue_links or [])
                if lnk.issue is not None and lnk.validation_status == "valid"
            ]
            if any(iss.id in awarded_issue_ids for iss in linked_issues):
                continue

            if len(linked_issues) == 1:
                iss = linked_issues[0]
                diffs = _extract_difficulty_labels([l.name for l in (iss.labels or [])])
                if not diffs and pr.labels:
                    diffs = _extract_difficulty_labels(list(pr.labels))
                if len(diffs) == 1:
                    lbl = diffs.pop()
                    matched_pts = (
                        rules_map.get(lbl)
                        if lbl in rules_map
                        else rules_map.get(_DIFFICULTY_TO_CANONICAL_LEVEL.get(lbl, ""))
                        or rules_map.get(_CANONICAL_TO_DIFFICULTY_WORD.get(lbl, ""))
                    )
            elif not linked_issues and pr.labels:
                diffs = _extract_difficulty_labels(list(pr.labels))
                if len(diffs) == 1:
                    lbl = diffs.pop()
                    matched_pts = (
                        rules_map.get(lbl)
                        if lbl in rules_map
                        else rules_map.get(_DIFFICULTY_TO_CANONICAL_LEVEL.get(lbl, ""))
                        or rules_map.get(_CANONICAL_TO_DIFFICULTY_WORD.get(lbl, ""))
                    )

            if matched_pts is not None:
                key = username.lower()
                entry = by_user.setdefault(
                    key,
                    {
                        "github_username": username,
                        "avatar_url": None,
                        "total_points": 0,
                        "contributions": 0,
                    },
                )
                entry["total_points"] += matched_pts
                entry["contributions"] += 1

    sorted_entries = sorted(
        by_user.values(),
        key=lambda e: (-e["total_points"], -e["contributions"], e["github_username"].lower()),
    )[:limit]

    return [
        {
            "rank": index + 1,
            "github_username": item["github_username"],
            "avatar_url": item["avatar_url"],
            "total_points": item["total_points"],
            "contributions": item["contributions"],
        }
        for index, item in enumerate(sorted_entries)
    ]
