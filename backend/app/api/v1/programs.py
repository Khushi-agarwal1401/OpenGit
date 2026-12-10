"""Program, program year, and program-year scoring rule endpoints.

Scoring rules are deliberately scoped to a specific program year. Changing next
year's rules never mutates historical awards.
"""
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_db
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.user import User
from app.schemas.common import ProgramSchema, ProgramYearSchema, ScoringRuleSchema
from app.services.audit_service import record_audit

router = APIRouter(prefix="/programs", tags=["programs"])


class CreateProgramYearRequest(BaseModel):
    year: int = Field(ge=2000, le=2100)
    label: str | None = None
    is_active: bool = True


class CreateScoringRuleRequest(BaseModel):
    difficulty_level: str
    points: int = Field(ge=0, le=1000)


class UpdateScoringRuleRequest(BaseModel):
    points: int = Field(ge=0, le=1000)


class UpdateProgramRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    website_url: str | None = None
    is_active: bool | None = None


async def _get_program(db: AsyncSession, program_id: uuid.UUID) -> Program:
    program = (
        await db.execute(select(Program).where(Program.id == program_id))
    ).scalar_one_or_none()
    if program is None:
        raise HTTPException(status_code=404, detail="Program not found")
    return program


async def _get_year(
    db: AsyncSession, program_id: uuid.UUID, year_id: uuid.UUID
) -> ProgramYear:
    year = (
        await db.execute(
            select(ProgramYear).where(
                ProgramYear.id == year_id,
                ProgramYear.program_id == program_id,
            )
        )
    ).scalar_one_or_none()
    if year is None:
        raise HTTPException(status_code=404, detail="Program year not found for this program")
    return year


@router.get("", response_model=List[ProgramSchema])
async def list_programs(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Program).order_by(Program.name))
    return result.scalars().all()


@router.get("/{program_id}", response_model=ProgramSchema)
async def get_program(program_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    return await _get_program(db, program_id)


@router.patch("/{program_id}", response_model=ProgramSchema)
async def update_program(
    program_id: uuid.UUID,
    body: UpdateProgramRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    """Set administrative metadata. Official program URLs are never invented."""
    program = await _get_program(db, program_id)
    before = {
        "name": program.name,
        "description": program.description,
        "website_url": program.website_url,
        "is_active": program.is_active,
    }
    if body.name is not None:
        program.name = body.name
    if body.description is not None:
        program.description = body.description
    if body.website_url is not None:
        program.website_url = body.website_url
    if body.is_active is not None:
        program.is_active = body.is_active
    await record_audit(
        db,
        actor_id=current_user.id,
        action="program.update",
        entity_type="program",
        entity_id=program.id,
        before_state=before,
        after_state={
            "name": program.name,
            "description": program.description,
            "website_url": program.website_url,
            "is_active": program.is_active,
        },
    )
    await db.commit()
    await db.refresh(program)
    return program


@router.get("/{program_id}/years", response_model=List[ProgramYearSchema])
async def list_program_years(program_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    await _get_program(db, program_id)
    result = await db.execute(
        select(ProgramYear)
        .where(ProgramYear.program_id == program_id)
        .order_by(ProgramYear.year.desc())
    )
    return result.scalars().all()


@router.post("/{program_id}/years", response_model=ProgramYearSchema, status_code=201)
async def create_program_year(
    program_id: uuid.UUID,
    body: CreateProgramYearRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    program = await _get_program(db, program_id)
    year = ProgramYear(
        program_id=program.id,
        year=body.year,
        label=body.label,
        is_active=body.is_active,
    )
    db.add(year)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{program.slug.upper()} {body.year} already exists",
        )
    await record_audit(
        db,
        actor_id=current_user.id,
        action="program_year.create",
        entity_type="program_year",
        entity_id=year.id,
        after_state={"year": year.year, "label": year.label, "is_active": year.is_active},
    )
    await db.commit()
    await db.refresh(year)
    return year


@router.get("/{program_id}/rules", response_model=List[ScoringRuleSchema])
async def list_program_rules(
    program_id: uuid.UUID,
    year_id: uuid.UUID | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """List rules for a program, optionally narrowed to one program year."""
    await _get_program(db, program_id)
    query = (
        select(ScoringRule)
        .join(ProgramYear, ProgramYear.id == ScoringRule.program_year_id)
        .where(ProgramYear.program_id == program_id)
        .order_by(ProgramYear.year, ScoringRule.difficulty_level)
    )
    if year_id is not None:
        await _get_year(db, program_id, year_id)
        query = query.where(ScoringRule.program_year_id == year_id)
    return (await db.execute(query)).scalars().all()


@router.get("/{program_id}/years/{year_id}/rules", response_model=List[ScoringRuleSchema])
async def list_scoring_rules(
    program_id: uuid.UUID,
    year_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    await _get_year(db, program_id, year_id)
    result = await db.execute(
        select(ScoringRule)
        .where(ScoringRule.program_year_id == year_id)
        .order_by(ScoringRule.difficulty_level)
    )
    return result.scalars().all()


@router.post(
    "/{program_id}/years/{year_id}/rules",
    response_model=ScoringRuleSchema,
    status_code=201,
)
async def create_scoring_rule(
    program_id: uuid.UUID,
    year_id: uuid.UUID,
    body: CreateScoringRuleRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    from app.services.scoring_service import normalize_label

    year = await _get_year(db, program_id, year_id)
    difficulty = normalize_label(body.difficulty_level)
    if difficulty not in {"level 1", "level 2", "level 3"}:
        raise HTTPException(
            status_code=400,
            detail="difficulty_level must be one of: level 1, level 2, level 3",
        )
    rule = ScoringRule(
        program_year_id=year.id,
        difficulty_level=difficulty,
        points=body.points,
        created_by_id=current_user.id,
    )
    db.add(rule)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A rule for {difficulty} already exists for this program year",
        )
    await record_audit(
        db,
        actor_id=current_user.id,
        action="scoring_rule.create",
        entity_type="scoring_rule",
        entity_id=rule.id,
        after_state={
            "program_year_id": str(year.id),
            "difficulty_level": difficulty,
            "points": rule.points,
        },
    )
    await db.commit()
    await db.refresh(rule)
    return rule


@router.patch(
    "/{program_id}/years/{year_id}/rules/{rule_id}",
    response_model=ScoringRuleSchema,
)
async def update_scoring_rule(
    program_id: uuid.UUID,
    year_id: uuid.UUID,
    rule_id: uuid.UUID,
    body: UpdateScoringRuleRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    """Update a rule for future awards. Existing point_awards are immutable."""
    await _get_year(db, program_id, year_id)
    rule = (
        await db.execute(
            select(ScoringRule).where(
                ScoringRule.id == rule_id,
                ScoringRule.program_year_id == year_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Scoring rule not found")
    before = {"points": rule.points}
    rule.points = body.points
    await record_audit(
        db,
        actor_id=current_user.id,
        action="scoring_rule.update",
        entity_type="scoring_rule",
        entity_id=rule.id,
        before_state=before,
        after_state={"points": rule.points},
    )
    await db.commit()
    await db.refresh(rule)
    return rule


@router.delete(
    "/{program_id}/years/{year_id}/rules/{rule_id}", status_code=204
)
async def delete_scoring_rule(
    program_id: uuid.UUID,
    year_id: uuid.UUID,
    rule_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    await _get_year(db, program_id, year_id)
    rule = (
        await db.execute(
            select(ScoringRule).where(
                ScoringRule.id == rule_id,
                ScoringRule.program_year_id == year_id,
            )
        )
    ).scalar_one_or_none()
    if rule is None:
        raise HTTPException(status_code=404, detail="Scoring rule not found")
    await db.delete(rule)
    await record_audit(
        db,
        actor_id=current_user.id,
        action="scoring_rule.delete",
        entity_type="scoring_rule",
        entity_id=rule.id,
        before_state={
            "difficulty_level": rule.difficulty_level,
            "points": rule.points,
        },
    )
    await db.commit()
