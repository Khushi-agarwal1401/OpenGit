"""Repository management endpoints."""
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin, get_current_user, get_db, get_github_account
from app.core.config import settings
from app.core.security import ConfigurationError, decrypt_token
from app.models.program import Program, ProgramYear
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.schemas.common import RepositorySchema
from app.services import github_service
from app.services.audit_service import record_audit
from app.tasks.sync_tasks import sync_repository_issues, sync_repository_pull_requests

router = APIRouter(prefix="/repositories", tags=["repositories"])


class AddRepositoryRequest(BaseModel):
    program_year_id: uuid.UUID
    owner: str
    name: str
    register_webhook: bool = True


class UpdateRepositoryRequest(BaseModel):
    is_monitored: bool | None = None
    program_year_id: uuid.UUID | None = None


def _repository_query():
    return select(Repository).options(
        selectinload(Repository.program_year).selectinload(ProgramYear.program)
    )


@router.get("", response_model=List[RepositorySchema])
async def list_repositories(
    program_year_id: uuid.UUID | None = None,
    program_slug: str | None = None,
    include_unmonitored: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = _repository_query()
    if not (include_unmonitored and current_user.is_admin):
        query = query.where(Repository.is_monitored.is_(True))
    if program_year_id:
        query = query.where(Repository.program_year_id == program_year_id)
    if program_slug:
        query = (
            query.join(ProgramYear, ProgramYear.id == Repository.program_year_id)
            .join(Program, Program.id == ProgramYear.program_id)
            .where(Program.slug == program_slug.lower())
        )
    result = await db.execute(query.order_by(Repository.full_name))
    return result.scalars().all()


@router.post("", response_model=RepositorySchema, status_code=201)
async def add_repository(
    body: AddRepositoryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
    gh_account: GithubAccount = Depends(get_github_account),
):
    """Map a GitHub repository to a supported program year and monitor it."""
    program_year = (
        await db.execute(
            select(ProgramYear)
            .options(selectinload(ProgramYear.program))
            .where(ProgramYear.id == body.program_year_id)
        )
    ).scalar_one_or_none()
    if program_year is None or program_year.program is None:
        raise HTTPException(status_code=404, detail="Program year not found")
    if program_year.program.slug.lower() not in settings.supported_program_slugs:
        raise HTTPException(
            status_code=400,
            detail=f"Program {program_year.program.slug} is not supported in this version.",
        )
    if body.register_webhook and not settings.webhook_configured:
        raise HTTPException(
            status_code=400,
            detail="GITHUB_WEBHOOK_SECRET is not configured. Set it before adding repositories.",
        )

    full_name = f"{body.owner}/{body.name}"
    existing = (
        await db.execute(_repository_query().where(Repository.full_name == full_name))
    ).scalar_one_or_none()
    if existing is not None and existing.is_monitored:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Repository {full_name} is already monitored",
        )

    try:
        access_token = decrypt_token(gh_account.access_token_encrypted)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    try:
        repo_data = await github_service.get_repository(access_token, body.owner, body.name)
    except github_service.GitHubNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"GitHub repository {full_name} not found or not accessible",
        )
    except github_service.GitHubAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    webhook_id = existing.webhook_id if existing else None
    webhook_error: str | None = None
    if body.register_webhook:
        try:
            webhook_data = await github_service.register_webhook(
                access_token=access_token,
                owner=body.owner,
                repo=body.name,
                webhook_url=f"{settings.BACKEND_URL.rstrip('/')}/webhooks/github",
                secret=settings.GITHUB_WEBHOOK_SECRET,
            )
            webhook_id = webhook_data.get("id")
        except Exception as exc:
            webhook_error = str(exc)[:300]
            raise HTTPException(
                status_code=502,
                detail=(
                    "Repository found, but webhook registration failed. "
                    "The repository was not added. "
                    f"GitHub said: {webhook_error}"
                ),
            )

    before = None
    if existing is None:
        repository = Repository(
            program_year_id=body.program_year_id,
            github_repo_id=repo_data.get("id"),
            owner=body.owner,
            name=body.name,
            full_name=full_name,
            github_url=repo_data.get("html_url", f"https://github.com/{full_name}"),
            description=repo_data.get("description"),
            webhook_id=webhook_id,
            webhook_secret=None,
            is_monitored=True,
        )
        db.add(repository)
    else:
        before = {
            "program_year_id": str(existing.program_year_id),
            "is_monitored": existing.is_monitored,
        }
        repository = existing
        repository.program_year_id = body.program_year_id
        repository.github_repo_id = repo_data.get("id")
        repository.github_url = repo_data.get("html_url", repository.github_url)
        repository.description = repo_data.get("description")
        repository.webhook_id = webhook_id
        repository.is_monitored = True

    await db.flush()
    await record_audit(
        db,
        actor_id=current_user.id,
        action="repository.monitor" if existing is None else "repository.remonitor",
        entity_type="repository",
        entity_id=repository.id,
        before_state=before,
        after_state={
            "full_name": repository.full_name,
            "program_year_id": str(repository.program_year_id),
            "is_monitored": True,
        },
    )
    await db.commit()
    await db.refresh(repository)

    sync_repository_issues.delay(str(repository.id), str(current_user.id))
    sync_repository_pull_requests.delay(str(repository.id), str(current_user.id))

    return repository


@router.patch("/{repository_id}", response_model=RepositorySchema)
async def update_repository(
    repository_id: uuid.UUID,
    body: UpdateRepositoryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
):
    repository = (
        await db.execute(_repository_query().where(Repository.id == repository_id))
    ).scalar_one_or_none()
    if repository is None:
        raise HTTPException(status_code=404, detail="Repository not found")

    before = {
        "is_monitored": repository.is_monitored,
        "program_year_id": str(repository.program_year_id),
    }
    if body.program_year_id is not None:
        program_year = (
            await db.execute(
                select(ProgramYear)
                .options(selectinload(ProgramYear.program))
                .where(ProgramYear.id == body.program_year_id)
            )
        ).scalar_one_or_none()
        if program_year is None or program_year.program is None:
            raise HTTPException(status_code=404, detail="Program year not found")
        if program_year.program.slug.lower() not in settings.supported_program_slugs:
            raise HTTPException(status_code=400, detail="Unsupported program")
        repository.program_year_id = body.program_year_id
    if body.is_monitored is not None:
        repository.is_monitored = body.is_monitored

    await record_audit(
        db,
        actor_id=current_user.id,
        action="repository.update",
        entity_type="repository",
        entity_id=repository.id,
        before_state=before,
        after_state={
            "is_monitored": repository.is_monitored,
            "program_year_id": str(repository.program_year_id),
        },
    )
    await db.commit()
    await db.refresh(repository)
    return repository


@router.delete("/{repository_id}", status_code=204)
async def remove_repository(
    repository_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_admin),
    gh_account: GithubAccount = Depends(get_github_account),
):
    result = await db.execute(select(Repository).where(Repository.id == repository_id))
    repo = result.scalar_one_or_none()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    if repo.webhook_id:
        try:
            access_token = decrypt_token(gh_account.access_token_encrypted)
            await github_service.delete_webhook(
                access_token, repo.owner, repo.name, repo.webhook_id
            )
        except Exception:
            # A stale webhook is harmless: unmonitored repositories are ignored.
            pass

    repo.is_monitored = False
    await record_audit(
        db,
        actor_id=current_user.id,
        action="repository.unmonitor",
        entity_type="repository",
        entity_id=repo.id,
        before_state={"is_monitored": True},
        after_state={"is_monitored": False},
    )
    await db.commit()
