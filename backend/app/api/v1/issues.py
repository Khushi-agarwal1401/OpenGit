"""Issue discovery, AI analysis, and assignment-request endpoints."""
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import ensure_valid_github_token, get_current_user, get_db, get_github_account
from app.core.config import settings
from app.core.security import ConfigurationError, decrypt_token
from app.models.ai import AIIssueAnalysis, AssignmentCommentDraft
from app.models.issue import Issue, IssueAssignment, IssueLabel
from app.models.program import Program, ProgramYear
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.schemas.common import (
    AIAnalysisSchema,
    AssignmentDraftSchema,
    IssueDetailSchema,
    IssueSchema,
)
from app.services import ai_service, github_service
from app.services.audit_service import record_audit
from app.services.comment_workflow_service import (
    build_issue_snapshot,
    compute_issue_content_hash,
    detect_substantial_issue_change,
    ensure_issue_analysis,
    extract_label_names,
    gather_issue_context,
    has_user_already_requested_assignment,
    sync_issue_from_github_payload,
)
from app.services.scoring_service import normalize_label
from app.services.user_sync_service import (
    get_user_active_repo_ids,
    sync_open_issues_for_repos,
    sync_user_project_open_issues,
)
from app.tasks.analysis_tasks import run_issue_analysis

router = APIRouter(prefix="/issues", tags=["issues"])

ISSUE_LOAD = (
    selectinload(Issue.labels),
    selectinload(Issue.repository).selectinload(Repository.program_year).selectinload(ProgramYear.program),
)


def _difficulty_variants(label: str) -> list[str]:
    normalized = normalize_label(label)
    if normalized.startswith("level ") and normalized[-1] in ("1", "2", "3"):
        n = normalized[-1]
        return [
            f"level {n}",
            f"level{n}",
            f"level-{n}",
            f"level_{n}",
            f"level:{n}",
            f"level: {n}",
        ]
    return [normalized]


def _issue_query():
    return select(Issue).options(*ISSUE_LOAD)


@router.get("", response_model=List[IssueSchema])
async def list_issues(
    program_id: Optional[uuid.UUID] = None,
    program_slug: Optional[str] = None,
    program_year: Optional[int] = None,
    repository_id: Optional[uuid.UUID] = None,
    my_projects: bool = False,
    state: Optional[str] = Query(None, pattern="^(open|closed|all)$"),
    is_assigned: Optional[bool] = False,
    difficulty: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    my_repo_ids: set[uuid.UUID] | None = None
    if my_projects:
        my_repo_ids = await get_user_active_repo_ids(db, current_user.id)
        if not my_repo_ids:
            return []
        if settings.APP_ENV.lower() != "test":
            has_unassigned = (
                await db.execute(
                    select(Issue.id)
                    .where(
                        Issue.repository_id.in_(my_repo_ids),
                        Issue.state == "open",
                        Issue.is_assigned.is_(False),
                    )
                    .limit(1)
                )
            ).first()
            if has_unassigned is None:
                gh = (
                    await db.execute(
                        select(GithubAccount).where(GithubAccount.user_id == current_user.id)
                    )
                ).scalar_one_or_none()
                token: str | None = None
                if gh is not None:
                    try:
                        token = decrypt_token(gh.access_token_encrypted)
                    except Exception:  # noqa: BLE001
                        token = None
                await sync_open_issues_for_repos(
                    db, repo_ids=my_repo_ids, access_token=token, max_pages=1
                )
                await db.commit()

    query = (
        _issue_query()
        .join(Repository, Issue.repository_id == Repository.id)
        .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
        .join(Program, Program.id == ProgramYear.program_id)
        .where(Repository.is_monitored.is_(True))
    )

    if my_repo_ids is not None:
        query = query.where(Issue.repository_id.in_(my_repo_ids))
    if repository_id:
        query = query.where(Issue.repository_id == repository_id)
    if program_id:
        query = query.where(Program.id == program_id)
    if program_slug:
        query = query.where(func.lower(Program.slug) == program_slug.lower())
    if program_year is not None:
        query = query.where(ProgramYear.year == program_year)

    if state and state != "all":
        query = query.where(Issue.state == state)
    elif not state:
        query = query.where(Issue.state == "open")

    if is_assigned is False:
        active_assignment = exists().where(
            IssueAssignment.issue_id == Issue.id,
            IssueAssignment.is_current.is_(True),
        )
        query = query.where(
            Issue.is_assigned.is_(False),
            Issue.assignee_github_username.is_(None),
            ~active_assignment,
        )
    elif is_assigned is True:
        query = query.where(Issue.is_assigned.is_(True))

    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            Issue.title.ilike(term) | Issue.body.ilike(term)
        )

    if difficulty:
        variants = _difficulty_variants(difficulty)
        query = (
            query.join(IssueLabel, IssueLabel.issue_id == Issue.id)
            .where(func.lower(func.trim(IssueLabel.name)).in_(variants))
            .distinct()
        )

    offset = (page - 1) * per_page
    result = await db.execute(
        query.order_by(Issue.updated_at.desc().nullslast(), Issue.created_at.desc().nullslast())
        .offset(offset)
        .limit(per_page)
    )
    return result.scalars().unique().all()


@router.post("/sync-open")
async def sync_open_issues(
    my_projects: bool = Query(True),
    repository_id: Optional[uuid.UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch open unassigned issues from GitHub for the user's active projects."""
    return await sync_user_project_open_issues(
        db,
        current_user.id,
        my_projects=my_projects,
        repository_id=repository_id,
    )


@router.get("/{issue_id}", response_model=IssueDetailSchema)
async def get_issue(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    result = await db.execute(
        _issue_query().options(
            selectinload(Issue.ai_analysis),
            selectinload(Issue.point_award),
            selectinload(Issue.manual_review_flags),
        ).where(Issue.id == issue_id)
    )
    issue = result.scalar_one_or_none()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    return issue


@router.post("/{issue_id}/analyze", status_code=200)
async def trigger_analysis(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Run advisory AI analysis directly so it works even without Celery workers."""
    if not settings.ai_configured:
        raise HTTPException(
            status_code=503,
            detail="AI analysis is not configured. Set GEMINI_API_KEY.",
        )
    issue = await _load_issue_for_assignment(db, issue_id)
    repository = issue.repository
    gh = (
        await db.execute(select(GithubAccount).where(GithubAccount.user_id == current_user.id))
    ).scalar_one_or_none()
    access_token = ""
    if gh is not None:
        try:
            access_token = decrypt_token(gh.access_token_encrypted)
        except Exception:  # noqa: BLE001
            access_token = ""

    if access_token:
        context = await gather_issue_context(
            access_token=access_token, repository=repository, issue=issue
        )
    else:
        context = {
            "raw_comments": [],
            "previous_attempts": [],
            "readme": "",
            "contributing": "",
            "code_context": "",
        }

    try:
        await ensure_issue_analysis(
            db,
            issue=issue,
            labels=[label.name for label in issue.labels],
            context=context,
            repository=repository,
            force_refresh=True,
            raise_on_error=True,
        )
    except ai_service.AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ai_service.GeminiQuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini analysis failed: {exc}")
    await db.commit()
    return {"message": "Analysis complete", "issue_id": str(issue_id)}


@router.get("/{issue_id}/analysis", response_model=Optional[AIAnalysisSchema])
async def get_analysis(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    result = await db.execute(
        select(AIIssueAnalysis).where(AIIssueAnalysis.issue_id == issue_id)
    )
    return result.scalar_one_or_none()


class DraftCreateRequest(BaseModel):
    regenerate: bool = False
    feedback: Optional[str] = Field(None, max_length=500)


class DraftApprovalRequest(BaseModel):
    draft_text: str = Field(min_length=10, max_length=4000)
    approved: bool = False


async def _load_issue_for_assignment(db: AsyncSession, issue_id: uuid.UUID) -> Issue:
    issue = (
        await db.execute(
            _issue_query()
            .options(selectinload(Issue.ai_analysis))
            .where(Issue.id == issue_id)
        )
    ).scalar_one_or_none()
    if issue is None:
        raise HTTPException(status_code=404, detail="Issue not found")
    return issue


async def _create_draft_record(
    db: AsyncSession,
    *,
    issue: Issue,
    repository: Repository,
    user: User,
    access_token: str,
    prefetched_comments: list[dict] | None = None,
    force_reanalyze: bool = False,
    regenerate_feedback: str | None = None,
) -> AssignmentCommentDraft:
    label_names = [label.name for label in issue.labels]
    context = await gather_issue_context(
        access_token=access_token,
        repository=repository,
        issue=issue,
        prefetched_comments=prefetched_comments,
    )
    analysis_summary = await ensure_issue_analysis(
        db,
        issue=issue,
        labels=label_names,
        context=context,
        repository=repository,
        force_refresh=force_reanalyze,
    )
    skills = (
        analysis_summary.get("skills_required")
        if analysis_summary
        else (issue.ai_analysis.skills_required if issue.ai_analysis else [])
    )

    try:
        draft_payload = await ai_service.generate_assignment_draft(
            issue_title=issue.title,
            issue_body=issue.body or "",
            labels=label_names,
            skills_required=skills,
            analysis_summary=analysis_summary,
            contributing_excerpt=context["contributing"],
            readme_excerpt=context["readme"],
            existing_comments=context["raw_comments"],
            previous_attempts=context["previous_attempts"],
            code_context=context["code_context"],
            regenerate_feedback=regenerate_feedback,
            program_name=getattr(repository, "program_slug", "") or "",
            project_name=getattr(repository, "name", "") or "",
            repository_full_name=getattr(repository, "full_name", "") or "",
            repository_description=getattr(repository, "description", "") or "",
        )
    except ai_service.AIConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ai_service.GeminiQuotaExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not generate draft: {exc}")

    generated_text = draft_payload["comment"]
    draft = AssignmentCommentDraft(
        issue_id=issue.id,
        user_id=user.id,
        draft_text=generated_text,
        generated_comment=generated_text,
        final_comment=None,
        issue_url=issue.github_url,
        issue_updated_at=issue.updated_at,
        issue_content_hash=compute_issue_content_hash(issue.title, issue.body, label_names),
        issue_snapshot=build_issue_snapshot(
            title=issue.title,
            body=issue.body,
            labels=label_names,
            updated_at=issue.updated_at,
            comments=context["raw_comments"],
        ),
        model_used=draft_payload["model_used"],
        generated_at=draft_payload["generated_at"],
        status="pending",
        approval_status="pending",
        posting_status="not_posted",
        comment_type=draft_payload["comment_type"],
        quality_checks=draft_payload["quality_checks"],
    )
    db.add(draft)
    await db.flush()
    return draft


@router.post(
    "/{issue_id}/assignment-draft",
    response_model=AssignmentDraftSchema,
    status_code=201,
)
async def create_assignment_draft(
    issue_id: uuid.UUID,
    regenerate: bool = Query(False),
    body: Optional[DraftCreateRequest] = Body(default=None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    gh_account: GithubAccount = Depends(get_github_account),
):
    """Generate a personalized draft for human review. Nothing is posted here."""
    if not settings.ai_configured:
        raise HTTPException(
            status_code=503,
            detail="AI drafting is not configured. Set GEMINI_API_KEY.",
        )

    should_regenerate = regenerate or (body.regenerate if body else False)
    feedback = body.feedback if body else None

    issue = await _load_issue_for_assignment(db, issue_id)
    repository = issue.repository

    already_posted = (
        await db.execute(
            select(AssignmentCommentDraft).where(
                AssignmentCommentDraft.issue_id == issue_id,
                AssignmentCommentDraft.user_id == current_user.id,
                AssignmentCommentDraft.status.in_(["posted", "posting"]),
            )
        )
    ).scalars().first()
    if already_posted is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An assignment comment has already been posted for this issue",
        )

    try:
        access_token = await ensure_valid_github_token(db, gh_account)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except github_service.GitHubAuthError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your GitHub authorization expired or was revoked. Please reconnect your GitHub account.",
        )

    latest_issue: dict | None = None
    raw_comments: list[dict] | None = None
    try:
        latest_issue = await github_service.get_issue(
            access_token,
            repository.owner,
            repository.name,
            issue.github_issue_number,
        )
        await sync_issue_from_github_payload(db, issue, latest_issue)
    except github_service.GitHubAuthError:
        try:
            access_token = await ensure_valid_github_token(db, gh_account, force_refresh=True)
            latest_issue = await github_service.get_issue(
                access_token,
                repository.owner,
                repository.name,
                issue.github_issue_number,
            )
            await sync_issue_from_github_payload(db, issue, latest_issue)
        except Exception:
            latest_issue = None
    except github_service.GitHubNotFoundError:
        raise HTTPException(status_code=404, detail="Issue no longer exists on GitHub")
    except Exception:
        latest_issue = None

    if issue.state != "open":
        await db.commit()
        raise HTTPException(status_code=409, detail="This issue is not open")
    if issue.is_assigned:
        await db.commit()
        raise HTTPException(status_code=409, detail="This issue is already assigned")

    try:
        raw_comments = await github_service.get_issue_comments(
            access_token,
            repository.owner,
            repository.name,
            issue.github_issue_number,
            max_pages=2,
        )
        if has_user_already_requested_assignment(raw_comments, gh_account.github_username):
            raise HTTPException(
                status_code=409,
                detail="You have already commented on this issue; repeated assignment requests are blocked",
            )
    except HTTPException:
        raise
    except Exception:
        raw_comments = None

    pending_drafts = (
        await db.execute(
            select(AssignmentCommentDraft)
            .where(
                AssignmentCommentDraft.issue_id == issue_id,
                AssignmentCommentDraft.user_id == current_user.id,
                AssignmentCommentDraft.status == "pending",
            )
            .order_by(AssignmentCommentDraft.created_at.desc())
        )
    ).scalars().all()

    was_stale = False
    if pending_drafts:
        latest_pending = pending_drafts[0]
        if should_regenerate:
            for old in pending_drafts:
                old.status = "rejected"
                old.approval_status = "superseded"
        else:
            live_payload = latest_issue or {
                "title": issue.title,
                "body": issue.body,
                "labels": [{"name": name} for name in extract_label_names(issue.labels)],
            }
            changed, reasons = detect_substantial_issue_change(
                latest_pending.issue_snapshot, live_payload, raw_comments
            )
            if not changed:
                return latest_pending
            was_stale = True
            for old in pending_drafts:
                old.status = "stale"
                old.approval_status = "superseded"
                old.posting_status = "blocked_stale"
                old.posting_error = "; ".join(reasons)

    draft = await _create_draft_record(
        db,
        issue=issue,
        repository=repository,
        user=current_user,
        access_token=access_token,
        prefetched_comments=raw_comments,
        force_reanalyze=was_stale,
        regenerate_feedback=(
            feedback
            or ("Generate a fresh, differently phrased issue-specific draft." if should_regenerate else None)
        ),
    )
    await record_audit(
        db,
        actor_id=current_user.id,
        action="assignment_request.generate",
        entity_type="assignment_comment_draft",
        entity_id=draft.id,
        after_state={
            "issue_id": str(issue.id),
            "model_used": draft.model_used,
            "comment_type": draft.comment_type,
            "regenerated": should_regenerate,
        },
    )
    await db.commit()
    await db.refresh(draft)
    return draft


@router.get(
    "/{issue_id}/assignment-drafts",
    response_model=List[AssignmentDraftSchema],
)
async def list_assignment_drafts(
    issue_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(AssignmentCommentDraft)
        .where(
            AssignmentCommentDraft.issue_id == issue_id,
            AssignmentCommentDraft.user_id == current_user.id,
        )
        .order_by(AssignmentCommentDraft.created_at.desc())
    )
    return result.scalars().all()


@router.post(
    "/{issue_id}/assignment-drafts/{draft_id}/reject",
    response_model=AssignmentDraftSchema,
)
async def reject_assignment_draft(
    issue_id: uuid.UUID,
    draft_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Explicitly reject/discard a pending comment draft."""
    draft = (
        await db.execute(
            select(AssignmentCommentDraft).where(
                AssignmentCommentDraft.id == draft_id,
                AssignmentCommentDraft.issue_id == issue_id,
                AssignmentCommentDraft.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.status == "posted":
        raise HTTPException(status_code=409, detail="Posted drafts cannot be rejected")

    draft.status = "rejected"
    draft.approval_status = "rejected"
    await record_audit(
        db,
        actor_id=current_user.id,
        action="assignment_request.reject",
        entity_type="assignment_comment_draft",
        entity_id=draft.id,
        after_state={"issue_id": str(issue_id)},
    )
    await db.commit()
    await db.refresh(draft)
    return draft


@router.post(
    "/{issue_id}/post-assignment-request/{draft_id}",
    response_model=AssignmentDraftSchema,
)
async def post_assignment_request(
    issue_id: uuid.UUID,
    draft_id: uuid.UUID,
    body: DraftApprovalRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    gh_account: GithubAccount = Depends(get_github_account),
):
    """Post an explicitly approved comment through the user's GitHub account."""
    if not body.approved:
        raise HTTPException(
            status_code=400,
            detail="Explicit approval is required before posting a GitHub comment",
        )

    # Row lock serializes concurrent approvals of the same draft.
    draft = (
        await db.execute(
            select(AssignmentCommentDraft)
            .where(
                AssignmentCommentDraft.id == draft_id,
                AssignmentCommentDraft.issue_id == issue_id,
                AssignmentCommentDraft.user_id == current_user.id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.status == "posted" or draft.posting_status == "posted":
        raise HTTPException(status_code=409, detail="This draft has already been posted")
    if draft.posting_status == "posting":
        raise HTTPException(status_code=409, detail="This draft is currently being posted")
    if draft.status not in ("pending", "approved"):
        raise HTTPException(status_code=409, detail="This draft cannot be posted")

    duplicate_posted = (
        await db.execute(
            select(AssignmentCommentDraft.id).where(
                AssignmentCommentDraft.issue_id == issue_id,
                AssignmentCommentDraft.user_id == current_user.id,
                AssignmentCommentDraft.id != draft_id,
                AssignmentCommentDraft.status.in_(["posted", "posting"]),
            )
        )
    ).first()
    if duplicate_posted is not None:
        raise HTTPException(
            status_code=409,
            detail="Duplicate comment blocked: an assignment comment was already posted for this issue",
        )

    issue = await _load_issue_for_assignment(db, issue_id)
    repository = issue.repository

    try:
        access_token = await ensure_valid_github_token(db, gh_account)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except github_service.GitHubAuthError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your GitHub authorization expired or was revoked. Please reconnect your GitHub account.",
        )

    # Re-check GitHub's live state to avoid posting on a closed/assigned/changed issue.
    try:
        latest = await github_service.get_issue(
            access_token,
            repository.owner,
            repository.name,
            issue.github_issue_number,
        )
    except github_service.GitHubAuthError:
        try:
            access_token = await ensure_valid_github_token(db, gh_account, force_refresh=True)
            latest = await github_service.get_issue(
                access_token,
                repository.owner,
                repository.name,
                issue.github_issue_number,
            )
        except github_service.GitHubAuthError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your GitHub token expired or was revoked. Please reconnect your GitHub account.",
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not verify issue state: {exc}")
    except github_service.GitHubNotFoundError:
        raise HTTPException(status_code=404, detail="Issue no longer exists on GitHub")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not verify issue state: {exc}")

    latest_comments: list[dict] | None = None
    try:
        latest_comments = await github_service.get_issue_comments(
            access_token,
            repository.owner,
            repository.name,
            issue.github_issue_number,
            max_pages=2,
        )
    except Exception:
        latest_comments = None

    latest_assignees = latest.get("assignees") or []
    if not latest_assignees and latest.get("assignee"):
        latest_assignees = [latest["assignee"]]

    if latest.get("state") != "open":
        await sync_issue_from_github_payload(db, issue, latest)
        draft.posting_status = "blocked"
        draft.posting_error = "Issue is closed on GitHub"
        await db.commit()
        raise HTTPException(status_code=409, detail="Issue is closed on GitHub")

    if latest_assignees:
        await sync_issue_from_github_payload(db, issue, latest)
        draft.posting_status = "blocked"
        draft.posting_error = "Issue is already assigned on GitHub"
        await db.commit()
        raise HTTPException(status_code=409, detail="Issue is already assigned on GitHub")

    if latest_comments is not None and has_user_already_requested_assignment(
        latest_comments, gh_account.github_username, body.draft_text
    ):
        draft.posting_status = "blocked"
        draft.posting_error = "Duplicate comment prevented on GitHub"
        await db.commit()
        raise HTTPException(
            status_code=409,
            detail="Duplicate comment blocked: you have already commented on this issue on GitHub",
        )

    changed, change_reasons = detect_substantial_issue_change(
        draft.issue_snapshot, latest, latest_comments
    )
    if changed:
        await sync_issue_from_github_payload(db, issue, latest)
        await db.flush()
        draft.status = "stale"
        draft.approval_status = "superseded"
        draft.posting_status = "blocked_stale"
        draft.posting_error = "; ".join(change_reasons)

        new_draft = await _create_draft_record(
            db,
            issue=issue,
            repository=repository,
            user=current_user,
            access_token=access_token,
            prefetched_comments=latest_comments,
            force_reanalyze=True,
            regenerate_feedback=(
                "The issue changed substantially before posting ("
                + "; ".join(change_reasons)
                + "). Re-analyze the updated issue and generate a fresh comment."
            ),
        )
        await record_audit(
            db,
            actor_id=current_user.id,
            action="assignment_request.regenerated_stale",
            entity_type="assignment_comment_draft",
            entity_id=new_draft.id,
            before_state={"stale_draft_id": str(draft.id), "reasons": change_reasons},
            after_state={"issue_id": str(issue.id), "new_draft_id": str(new_draft.id)},
        )
        await db.commit()
        await db.refresh(new_draft)
        return JSONResponse(
            status_code=409,
            content={
                "detail": (
                    "The issue changed substantially before posting. "
                    "We re-analyzed the issue and generated a new comment for your review."
                ),
                "code": "issue_changed_substantially",
                "change_reasons": change_reasons,
                "regenerated_draft": AssignmentDraftSchema.model_validate(new_draft).model_dump(
                    mode="json"
                ),
            },
        )

    now = datetime.now(timezone.utc)
    draft.approval_status = "approved"
    draft.approved_at = now
    draft.posting_status = "posting"
    draft.final_comment = body.draft_text
    draft.draft_text = body.draft_text

    try:
        comment_data = await github_service.post_issue_comment(
            access_token=access_token,
            owner=repository.owner,
            repo=repository.name,
            issue_number=issue.github_issue_number,
            body=body.draft_text,
        )
    except github_service.GitHubAuthError as exc:
        draft.posting_status = "failed"
        draft.posting_error = str(exc)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your GitHub token expired or was revoked. Please reconnect your GitHub account.",
        )
    except github_service.GitHubError as exc:
        draft.posting_status = "failed"
        draft.posting_error = str(exc)
        await db.commit()
        raise HTTPException(status_code=502, detail=f"GitHub rejected the comment: {exc}")

    draft.status = "posted"
    draft.posting_status = "posted"
    draft.posting_error = None
    draft.posted_comment_id = comment_data.get("id")
    draft.posted_comment_url = comment_data.get("html_url")
    draft.posted_at = datetime.now(timezone.utc)
    draft.issue_url = issue.github_url
    await record_audit(
        db,
        actor_id=current_user.id,
        action="assignment_request.post",
        entity_type="assignment_comment_draft",
        entity_id=draft.id,
        after_state={
            "issue_id": str(issue.id),
            "issue_url": draft.issue_url,
            "comment_id": draft.posted_comment_id,
            "comment_url": draft.posted_comment_url,
            "model_used": draft.model_used,
            "approval_status": draft.approval_status,
            "posting_status": draft.posting_status,
        },
    )
    await db.commit()
    await db.refresh(draft)
    return draft
