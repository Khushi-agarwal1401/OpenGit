"""Program, program year, and program-year scoring rule endpoints.

Scoring rules are deliberately scoped to a specific program year. Changing next
year's rules never mutates historical awards.
"""
import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user, get_db
from app.models.program import Program, ProgramYear, ScoringRule, UserProgramEnrollment
from app.models.user import User
from app.schemas.common import ProgramSchema, ProgramYearSchema, ScoringRuleSchema
from app.services.audit_service import record_audit
from app.services.program_discovery_service import (
    ProgramRateLimitError,
    admin_verify_program,
    confirm_and_create_program,
    enroll_user_in_program,
    normalize_website_for_dedup,
    preview_program_discovery,
)
from app.services.website_connectors import UnsafeUrlError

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
    rules_url: str | None = None
    official_leaderboard_url: str | None = None
    is_active: bool | None = None


class ProgramRuleInput(BaseModel):
    difficulty_level: str = Field(..., min_length=1, max_length=50)
    points: int = Field(..., ge=0, le=1000)


class ProgramPreviewRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    website_url: Optional[str] = None
    rules_url: Optional[str] = None
    official_leaderboard_url: Optional[str] = None
    manual_repo_urls: List[str] = Field(default_factory=list)
    manual_rules_text: Optional[str] = None


class CreateProgramRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    slug: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
    website_url: Optional[str] = None
    rules_url: Optional[str] = None
    official_leaderboard_url: Optional[str] = None
    year: Optional[int] = Field(default=None, ge=2000, le=2100)
    rules: List[ProgramRuleInput] = Field(default_factory=list)
    dates_or_phases: List[str] = Field(default_factory=list)
    limits: List[str] = Field(default_factory=list)
    rules_hash: Optional[str] = None
    discovered_projects: List[dict[str, Any]] = Field(default_factory=list)
    manual_repo_urls: List[str] = Field(default_factory=list)


class AdminVerifyProgramRequest(BaseModel):
    approve: bool = True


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


async def _serialize_programs(
    db: AsyncSession, programs: List[Program], user: User | None
) -> List[dict[str, Any]]:
    if not programs:
        return []
    program_ids = [p.id for p in programs]
    count_rows = (
        await db.execute(
            select(UserProgramEnrollment.program_id, func.count(UserProgramEnrollment.id))
            .where(
                UserProgramEnrollment.program_id.in_(program_ids),
                UserProgramEnrollment.is_confirmed.is_(True),
            )
            .group_by(UserProgramEnrollment.program_id)
        )
    ).all()
    counts = {pid: int(c) for pid, c in count_rows}

    enrolled_ids: set[uuid.UUID] = set()
    if user is not None:
        enrolled_rows = (
            await db.execute(
                select(UserProgramEnrollment.program_id).where(
                    UserProgramEnrollment.user_id == user.id,
                    UserProgramEnrollment.program_id.in_(program_ids),
                )
            )
        ).scalars().all()
        enrolled_ids = set(enrolled_rows)

    return [
        {
            "id": p.id,
            "slug": p.slug,
            "name": p.name,
            "description": p.description,
            "website_url": p.website_url,
            "rules_url": p.rules_url,
            "official_leaderboard_url": p.official_leaderboard_url,
            "rules_metadata": p.rules_metadata,
            "verification_status": p.verification_status,
            "created_by_id": p.created_by_id,
            "verified_at": p.verified_at,
            "confirmations_count": counts.get(p.id, 0),
            "is_enrolled": p.id in enrolled_ids,
            "is_active": p.is_active,
        }
        for p in programs
    ]


@router.get("", response_model=List[ProgramSchema])
async def list_programs(
    include_inactive: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = select(Program).order_by(Program.name)
    if not include_inactive:
        query = query.where(Program.is_active.is_(True))
    programs = list((await db.execute(query)).scalars().all())
    return await _serialize_programs(db, programs, current_user)


@router.get("/enrollments", response_model=List[ProgramSchema])
async def list_my_enrollments(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the programs the current student has picked/joined."""
    programs = list(
        (
            await db.execute(
                select(Program)
                .join(
                    UserProgramEnrollment,
                    UserProgramEnrollment.program_id == Program.id,
                )
                .where(
                    UserProgramEnrollment.user_id == current_user.id,
                    Program.is_active.is_(True),
                )
                .order_by(Program.name.asc())
            )
        ).scalars().all()
    )
    return await _serialize_programs(db, programs, current_user)


@router.post("/preview")
async def preview_program(
    body: ProgramPreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Inspect a program website (or pasted repo list/rules) and preview before saving."""
    try:
        return await preview_program_discovery(
            db,
            current_user=current_user,
            name=body.name,
            website_url=body.website_url,
            rules_url=body.rules_url,
            official_leaderboard_url=body.official_leaderboard_url,
            manual_repo_urls=body.manual_repo_urls,
            manual_rules_text=body.manual_rules_text,
        )
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("", response_model=ProgramSchema, status_code=201)
async def create_program(
    body: CreateProgramRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new program after user confirmation (unverified until confirmed/approved)."""
    try:
        program = await confirm_and_create_program(
            db,
            current_user=current_user,
            name=body.name,
            slug=body.slug,
            description=body.description,
            website_url=body.website_url,
            rules_url=body.rules_url,
            official_leaderboard_url=body.official_leaderboard_url,
            year=body.year,
            rules=[r.model_dump() for r in body.rules],
            dates_or_phases=body.dates_or_phases,
            limits=body.limits,
            rules_hash=body.rules_hash,
            discovered_projects=body.discovered_projects,
            manual_repo_urls=body.manual_repo_urls,
        )
    except ProgramRateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except UnsafeUrlError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


@router.get("/{program_id}", response_model=ProgramSchema)
async def get_program(
    program_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    program = await _get_program(db, program_id)
    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


@router.post("/{program_id}/enroll", response_model=ProgramSchema)
async def enroll_program(
    program_id: uuid.UUID,
    confirm: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Join an existing program (optionally confirming it if student-submitted)."""
    try:
        program, _ = await enroll_user_in_program(
            db,
            user=current_user,
            program_id=program_id,
            confirm_program=confirm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


@router.delete("/{program_id}/enroll", status_code=204)
async def unenroll_program(
    program_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    enrollment = (
        await db.execute(
            select(UserProgramEnrollment).where(
                UserProgramEnrollment.user_id == current_user.id,
                UserProgramEnrollment.program_id == program_id,
            )
        )
    ).scalar_one_or_none()
    if enrollment is not None:
        await db.delete(enrollment)
        await db.commit()


@router.post("/{program_id}/confirm", response_model=ProgramSchema)
async def confirm_program(
    program_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Second-student confirmation for an unverified student-added program."""
    try:
        program, _ = await enroll_user_in_program(
            db,
            user=current_user,
            program_id=program_id,
            confirm_program=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


@router.post("/{program_id}/approve", response_model=ProgramSchema)
async def approve_program(
    program_id: uuid.UUID,
    body: AdminVerifyProgramRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    """One-click administrator approval or rejection of a student-added program."""
    try:
        program = await admin_verify_program(
            db,
            admin_user=current_user,
            program_id=program_id,
            approve=body.approve if body is not None else True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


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
        "rules_url": program.rules_url,
        "official_leaderboard_url": program.official_leaderboard_url,
        "is_active": program.is_active,
    }
    if body.name is not None:
        program.name = body.name
    if body.description is not None:
        program.description = body.description
    if body.website_url is not None:
        try:
            program.normalized_website_url = normalize_website_for_dedup(body.website_url)
        except UnsafeUrlError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        program.website_url = body.website_url
    if body.rules_url is not None:
        program.rules_url = body.rules_url
    if body.official_leaderboard_url is not None:
        program.official_leaderboard_url = body.official_leaderboard_url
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
            "rules_url": program.rules_url,
            "official_leaderboard_url": program.official_leaderboard_url,
            "is_active": program.is_active,
        },
    )
    await db.commit()
    await db.refresh(program)
    serialized = await _serialize_programs(db, [program], current_user)
    return serialized[0]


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
