"""Project discovery, sync status, and administrator Sync Now endpoints."""
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin, get_current_user, get_db
from app.core.config import settings
from app.models.program import Program, ProgramYear
from app.models.project import (
    Project,
    ProjectRepositoryMapping,
    ProjectSourceRecord,
    SyncRun,
)
from app.models.user import User
from app.schemas.common import (
    ProjectSchema,
    ProjectSourceRecordSchema,
    ProjectVerifiedRepositorySchema,
    SyncRunSchema,
)
from app.services.project_sync_service import (
    resolve_flagged_repo_change,
    sync_program_websites,
)

router = APIRouter(prefix="/projects", tags=["projects"])

PROJECT_LOAD = (
    selectinload(Project.program),
    selectinload(Project.program_year),
    selectinload(Project.repository_mappings).selectinload(
        ProjectRepositoryMapping.repository
    ),
)


class ProjectDirectoryResponse(BaseModel):
    items: List[ProjectSchema]
    total: int
    page: int
    per_page: int
    available_technologies: List[str]
    last_synced_at: Optional[datetime] = None


class ProjectDetailResponse(ProjectSchema):
    source_records: List[ProjectSourceRecordSchema] = []


SLUG_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,48}[a-z0-9]?$"


class SyncTriggerRequest(BaseModel):
    program_slug: Optional[str] = Field(None, pattern=SLUG_PATTERN)
    enqueue_issue_sync: bool = True


class ResolveRepoChangeRequest(BaseModel):
    action: str = Field(..., pattern="^(keep_existing|accept_new)$")


def _serialize_project(project: Project) -> dict:
    active_mapping = next(
        (m for m in (project.repository_mappings or []) if m.is_active), None
    )
    verified_repo = None
    if active_mapping is not None and active_mapping.repository is not None:
        repo = active_mapping.repository
        verified_repo = ProjectVerifiedRepositorySchema(
            id=repo.id,
            full_name=repo.full_name,
            github_url=repo.github_url,
            default_branch=repo.default_branch,
            language=repo.language,
            visibility=repo.visibility,
            is_private=repo.is_private,
            has_issues=repo.has_issues,
            verification_status=repo.verification_status,
            is_monitored=repo.is_monitored,
            verified_at=repo.verified_at,
            mapping_status=active_mapping.mapping_status,
        )

    return {
        "id": project.id,
        "program_id": project.program_id,
        "program_year_id": project.program_year_id,
        "program_slug": project.program_slug,
        "program_year": project.program_year_value,
        "external_id": project.external_id,
        "normalized_project_url": project.normalized_project_url,
        "name": project.name,
        "description": project.description,
        "technologies": list(project.technologies or []),
        "admin_name": project.admin_name,
        "admin_github": project.admin_github,
        "mentors": list(project.mentors or []),
        "difficulty": project.difficulty,
        "project_page_url": project.project_page_url,
        "source_url": project.source_url,
        "discovered_github_url": project.discovered_github_url,
        "verification_status": project.verification_status,
        "verification_error": project.verification_error,
        "is_active": project.is_active,
        "first_seen_at": project.first_seen_at,
        "last_seen_at": project.last_seen_at,
        "last_synced_at": project.last_synced_at,
        "collected_at": project.collected_at,
        "inactive_at": project.inactive_at,
        "verified_repository": verified_repo,
    }


@router.get("", response_model=ProjectDirectoryResponse)
async def list_projects(
    program_slug: Optional[str] = Query(None, pattern=SLUG_PATTERN),
    program_year: Optional[int] = Query(None, ge=2000, le=2100),
    technology: Optional[str] = None,
    verification_status: Optional[str] = None,
    include_inactive: bool = False,
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(60, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """List website-discovered projects with program, tech, search, and verification filters."""
    query = (
        select(Project)
        .options(*PROJECT_LOAD)
        .join(Program, Program.id == Project.program_id)
        .join(ProgramYear, ProgramYear.id == Project.program_year_id)
    )
    if program_slug:
        query = query.where(func.lower(Program.slug) == program_slug.lower())
    if program_year is not None:
        query = query.where(ProgramYear.year == program_year)
    if not include_inactive:
        query = query.where(Project.is_active.is_(True))
    if verification_status:
        query = query.where(Project.verification_status == verification_status)

    all_matching = (
        await db.execute(query.order_by(Project.name.asc()))
    ).scalars().unique().all()

    tech_set: set[str] = set()
    for p in all_matching:
        for t in p.technologies or []:
            if str(t).strip():
                tech_set.add(str(t).strip())

    filtered = all_matching
    if technology:
        tech_lower = technology.strip().lower()
        filtered = [
            p
            for p in filtered
            if any(str(t).strip().lower() == tech_lower for t in (p.technologies or []))
        ]
    if search:
        term = search.strip().lower()
        filtered = [
            p
            for p in filtered
            if term in (p.name or "").lower()
            or term in (p.description or "").lower()
            or term in (p.admin_name or "").lower()
            or term in (p.admin_github or "").lower()
            or any(term in str(t).lower() for t in (p.technologies or []))
        ]

    total = len(filtered)
    start = (page - 1) * per_page
    paged = filtered[start : start + per_page]

    latest_sync_at = (
        await db.execute(
            select(func.max(SyncRun.completed_at)).where(SyncRun.status == "completed")
        )
    ).scalar_one_or_none()

    return {
        "items": [_serialize_project(p) for p in paged],
        "total": total,
        "page": page,
        "per_page": per_page,
        "available_technologies": sorted(tech_set, key=lambda x: x.lower()),
        "last_synced_at": latest_sync_at,
    }


@router.get("/sync-runs", response_model=List[SyncRunSchema])
async def list_sync_runs(
    program_slug: Optional[str] = Query(None, pattern=SLUG_PATTERN),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Return recent website discovery synchronization logs and errors."""
    query = select(SyncRun).order_by(SyncRun.started_at.desc()).limit(limit)
    if program_slug:
        query = query.where(SyncRun.program_slug == program_slug.lower())
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/sync", response_model=List[SyncRunSchema])
async def trigger_sync_now(
    body: SyncTriggerRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    """Administrator-triggered Sync Now for official and student-added program directories."""
    slugs = [body.program_slug.lower()] if (body and body.program_slug) else None
    if slugs:
        for slug in slugs:
            if slug not in settings.supported_program_slugs:
                exists = (
                    await db.execute(
                        select(Program.id).where(func.lower(Program.slug) == slug)
                    )
                ).first()
                if exists is None:
                    raise HTTPException(status_code=404, detail=f"Program not found: {slug}")

    runs = await sync_program_websites(
        db,
        program_slugs=slugs,
        trigger_type="manual",
        triggered_by_id=current_admin.id,
        enqueue_issue_sync=body.enqueue_issue_sync if body else True,
    )
    return runs


@router.get("/{project_id}", response_model=ProjectDetailResponse)
async def get_project(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    project = (
        await db.execute(
            select(Project)
            .options(*PROJECT_LOAD, selectinload(Project.source_records))
            .where(Project.id == project_id)
        )
    ).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    payload = _serialize_project(project)
    payload["source_records"] = project.source_records
    return payload


@router.post("/{project_id}/resolve-repo-change", response_model=ProjectSchema)
async def resolve_project_repo_change(
    project_id: uuid.UUID,
    body: ResolveRepoChangeRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin),
):
    """Administrator resolution for a flagged website repository URL change."""
    try:
        await resolve_flagged_repo_change(
            db,
            project_id=project_id,
            action=body.action,
            admin_user=current_admin,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    reloaded = (
        await db.execute(
            select(Project).options(*PROJECT_LOAD).where(Project.id == project_id)
        )
    ).scalar_one()
    return _serialize_project(reloaded)
