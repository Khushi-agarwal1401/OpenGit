"""Leaderboard endpoints — separate per program and program year.

NSOC and WOCS are never combined, and scores never mix across program years.
All queries are portable SQLAlchemy ORM constructs (PostgreSQL and SQLite).
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.models.award import PointAward
from app.models.program import Program, ProgramYear
from app.models.user import GithubAccount, User
from app.schemas.common import LeaderboardEntrySchema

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
                ProgramYear.year,
                ProgramYear.label,
                func.count(PointAward.id).label("awards"),
            )
            .join(ProgramYear, ProgramYear.program_id == Program.id)
            .outerjoin(PointAward, PointAward.program_year_id == ProgramYear.id)
            .order_by(Program.slug, ProgramYear.year.desc())
            .group_by(Program.slug, Program.name, ProgramYear.year, ProgramYear.label)
        )
    ).all()
    return [
        {
            "program_slug": row.slug,
            "program_name": row.name,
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
            .order_by(total_points.desc(), GithubAccount.github_username.asc())
            .limit(limit)
        )
    ).all()

    return [
        {
            "rank": index + 1,
            "github_username": row.github_username,
            "avatar_url": row.avatar_url,
            "total_points": int(row.total_points or 0),
            "contributions": int(row.contributions or 0),
        }
        for index, row in enumerate(rows)
    ]
