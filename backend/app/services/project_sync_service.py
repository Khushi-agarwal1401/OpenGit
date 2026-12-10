"""Automatic project discovery, GitHub verification, and sync orchestration."""
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import decrypt_token
from app.db.seed import PROGRAMS, SCORING_TEMPLATES
from app.models.award import ManualReviewFlag
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.project import (
    Project,
    ProjectRepositoryMapping,
    ProjectSourceRecord,
    SyncRun,
)
from app.models.repository import Repository
from app.models.user import GithubAccount, User
from app.services import github_service
from app.services.audit_service import record_audit
from app.services.website_connectors import (
    DiscoveredProject,
    _http_get,
    _make_http_client,
    check_robots_allowed,
    get_connector_for_program,
    normalize_project_url,
    validate_public_http_url,
)

logger = get_logger(__name__)


async def ensure_program_setup(
    db: AsyncSession, target_slugs: list[str] | None = None
) -> list[tuple[Program, ProgramYear]]:
    """Ensure built-in programs and include all active programs with a website URL."""
    allowed = {s.lower() for s in target_slugs} if target_slugs else None
    pairs: list[tuple[Program, ProgramYear]] = []
    seen_program_ids: set[uuid.UUID] = set()
    current_year = datetime.now(timezone.utc).year

    async def _ensure_year_for_program(
        program: Program, template_slug: str | None = None
    ) -> ProgramYear:
        year = (
            await db.execute(
                select(ProgramYear)
                .where(
                    ProgramYear.program_id == program.id,
                    ProgramYear.is_active.is_(True),
                )
                .order_by(ProgramYear.year.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if year is None:
            year = (
                await db.execute(
                    select(ProgramYear)
                    .where(ProgramYear.program_id == program.id)
                    .order_by(ProgramYear.year.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if year is None:
            year = ProgramYear(
                program_id=program.id,
                year=current_year,
                label=str(current_year),
                is_active=True,
            )
            db.add(year)
            await db.flush()

        if template_slug and template_slug in SCORING_TEMPLATES:
            existing_rules = (
                await db.execute(
                    select(ScoringRule.id).where(ScoringRule.program_year_id == year.id)
                )
            ).first()
            if existing_rules is None:
                for rule_def in SCORING_TEMPLATES[template_slug]:
                    db.add(
                        ScoringRule(
                            program_year_id=year.id,
                            difficulty_level=rule_def["difficulty_level"],
                            points=rule_def["points"],
                        )
                    )
                await db.flush()
        return year

    for prog_def in PROGRAMS:
        slug = prog_def["slug"].lower()
        if allowed is not None and slug not in allowed:
            continue
        program = (
            await db.execute(select(Program).where(Program.slug == slug))
        ).scalar_one_or_none()
        if program is None:
            program = Program(**prog_def)
            db.add(program)
            await db.flush()
        elif not program.website_url and prog_def.get("website_url"):
            program.website_url = prog_def["website_url"]

        year = await _ensure_year_for_program(program, template_slug=slug)
        seen_program_ids.add(program.id)
        pairs.append((program, year))

    # Also include dynamically added active programs from the database
    db_programs = (
        await db.execute(
            select(Program)
            .where(Program.is_active.is_(True), Program.website_url.is_not(None))
            .order_by(Program.created_at.asc())
        )
    ).scalars().all()
    for program in db_programs:
        if program.id in seen_program_ids:
            continue
        if allowed is not None and program.slug.lower() not in allowed:
            continue
        if not (program.website_url or "").strip():
            continue
        year = await _ensure_year_for_program(program)
        seen_program_ids.add(program.id)
        pairs.append((program, year))

    return pairs


async def resolve_github_token(
    db: AsyncSession, preferred_user_id: uuid.UUID | None = None
) -> str | None:
    """Resolve an encrypted GitHub token if available; returns None for public fallback."""
    if preferred_user_id is not None:
        acct = (
            await db.execute(
                select(GithubAccount).where(GithubAccount.user_id == preferred_user_id)
            )
        ).scalar_one_or_none()
        if acct is not None:
            try:
                return decrypt_token(acct.access_token_encrypted)
            except Exception:  # noqa: BLE001
                pass

    admin_acct = (
        await db.execute(
            select(GithubAccount)
            .join(User, User.id == GithubAccount.user_id)
            .where(User.is_admin.is_(True), User.is_active.is_(True))
            .limit(1)
        )
    ).scalar_one_or_none()
    if admin_acct is not None:
        try:
            return decrypt_token(admin_acct.access_token_encrypted)
        except Exception:  # noqa: BLE001
            pass

    any_acct = (await db.execute(select(GithubAccount).limit(1))).scalar_one_or_none()
    if any_acct is not None:
        try:
            return decrypt_token(any_acct.access_token_encrypted)
        except Exception:  # noqa: BLE001
            pass
    return None


def _project_fields_changed(project: Project, discovered: DiscoveredProject) -> list[str]:
    changed: list[str] = []
    if (project.name or "").strip() != (discovered.name or "").strip():
        changed.append("name")
    if (project.description or "").strip() != (discovered.description or "").strip():
        changed.append("description")
    old_tech = sorted(str(t).strip() for t in (project.technologies or []) if str(t).strip())
    new_tech = sorted(str(t).strip() for t in discovered.technologies if str(t).strip())
    if old_tech != new_tech:
        changed.append("technologies")
    if (project.admin_name or "").strip() != (discovered.admin_name or "").strip():
        changed.append("admin_name")
    if (project.admin_github or "").strip() != (discovered.admin_github or "").strip():
        changed.append("admin_github")
    if (project.mentors or []) != (discovered.mentors or []):
        changed.append("mentors")
    if (project.difficulty or "").strip() != (discovered.difficulty or "").strip():
        changed.append("difficulty")
    old_norm = github_service.normalize_github_repo_url(project.discovered_github_url)
    new_norm = github_service.normalize_github_repo_url(discovered.github_url)
    if old_norm != new_norm:
        changed.append("github_url")
    return changed


async def _find_existing_project(
    db: AsyncSession,
    *,
    program_year_id: uuid.UUID,
    discovered: DiscoveredProject,
) -> Project | None:
    query = (
        select(Project)
        .options(
            selectinload(Project.repository_mappings).selectinload(
                ProjectRepositoryMapping.repository
            )
        )
        .where(
            Project.program_year_id == program_year_id,
            Project.dedup_key == discovered.dedup_key,
        )
    )
    existing = (await db.execute(query)).scalar_one_or_none()
    if existing is not None:
        return existing

    if discovered.external_id:
        by_ext = (
            await db.execute(
                select(Project)
                .options(
                    selectinload(Project.repository_mappings).selectinload(
                        ProjectRepositoryMapping.repository
                    )
                )
                .where(
                    Project.program_year_id == program_year_id,
                    Project.external_id == discovered.external_id,
                )
            )
        ).scalar_one_or_none()
        if by_ext is not None:
            return by_ext

    if discovered.normalized_project_url:
        by_url = (
            await db.execute(
                select(Project)
                .options(
                    selectinload(Project.repository_mappings).selectinload(
                        ProjectRepositoryMapping.repository
                    )
                )
                .where(
                    Project.program_year_id == program_year_id,
                    Project.normalized_project_url == discovered.normalized_project_url,
                )
            )
        ).scalar_one_or_none()
        if by_url is not None:
            return by_url

    return None


async def _upsert_verified_repository(
    db: AsyncSession,
    *,
    program_year_id: uuid.UUID,
    verification: dict[str, Any],
    now: datetime,
) -> Repository:
    repo_id_num = verification["github_repo_id"]
    full_name = verification["full_name"]

    repo = (
        await db.execute(
            select(Repository).where(
                (Repository.github_repo_id == repo_id_num)
                | (Repository.full_name == full_name)
            )
        )
    ).scalar_one_or_none()

    if repo is None:
        repo = Repository(
            program_year_id=program_year_id,
            github_repo_id=repo_id_num,
            owner=verification["owner"],
            name=verification["name"],
            full_name=full_name,
            github_url=verification["github_url"],
            description=verification.get("description"),
            default_branch=verification.get("default_branch"),
            language=verification.get("language"),
            visibility=verification.get("visibility"),
            is_private=bool(verification.get("is_private", False)),
            has_issues=bool(verification.get("has_issues", True)),
            verification_status="verified",
            verification_error=None,
            verified_at=now,
            is_monitored=True,
        )
        db.add(repo)
        await db.flush()
    else:
        repo.owner = verification["owner"]
        repo.name = verification["name"]
        repo.full_name = full_name
        repo.github_url = verification["github_url"]
        repo.description = verification.get("description")
        repo.default_branch = verification.get("default_branch")
        repo.language = verification.get("language")
        repo.visibility = verification.get("visibility")
        repo.is_private = bool(verification.get("is_private", False))
        repo.has_issues = bool(verification.get("has_issues", True))
        repo.verification_status = "verified"
        repo.verification_error = None
        repo.verified_at = now
        repo.is_monitored = True
        await db.flush()
    return repo


async def _flag_suspicious_repo_change(
    db: AsyncSession,
    *,
    project: Project,
    old_url: str,
    new_url: str,
) -> None:
    details = (
        f"Website changed repository URL for '{project.name}' from {old_url} to {new_url}. "
        "Existing repository mapping was preserved pending administrator review."
    )
    existing_flag = (
        await db.execute(
            select(ManualReviewFlag.id).where(
                ManualReviewFlag.project_id == project.id,
                ManualReviewFlag.reason == "repository_url_changed",
                ManualReviewFlag.status == "pending",
            )
        )
    ).first()
    if existing_flag is None:
        db.add(
            ManualReviewFlag(
                project_id=project.id,
                reason="repository_url_changed",
                details=details,
                status="pending",
            )
        )
    project.verification_status = "flagged_change"
    project.verification_error = details


async def sync_program_websites(
    db: AsyncSession,
    *,
    program_slugs: list[str] | None = None,
    trigger_type: str = "manual",
    triggered_by_id: uuid.UUID | None = None,
    enqueue_issue_sync: bool = True,
) -> list[SyncRun]:
    """Run official website discovery, GitHub verification, and sync logging."""
    pairs = await ensure_program_setup(db, target_slugs=program_slugs)
    access_token = await resolve_github_token(db, preferred_user_id=triggered_by_id)
    runs: list[SyncRun] = []

    for program, program_year in pairs:
        run = await _sync_single_program(
            db,
            program=program,
            program_year=program_year,
            access_token=access_token,
            trigger_type=trigger_type,
            triggered_by_id=triggered_by_id,
            enqueue_issue_sync=enqueue_issue_sync,
        )
        runs.append(run)
    return runs


async def _sync_single_program(
    db: AsyncSession,
    *,
    program: Program,
    program_year: ProgramYear,
    access_token: str | None,
    trigger_type: str,
    triggered_by_id: uuid.UUID | None,
    enqueue_issue_sync: bool,
) -> SyncRun:
    connector = get_connector_for_program(program.slug, website_url=program.website_url)
    now = datetime.now(timezone.utc)
    sync_run = SyncRun(
        program_id=program.id,
        program_year_id=program_year.id,
        program_slug=program.slug,
        trigger_type=trigger_type,
        triggered_by_id=triggered_by_id,
        status="running",
        source_url=connector.source_url,
        started_at=now,
    )
    db.add(sync_run)
    await db.flush()

    try:
        discovered_projects = await connector.fetch_projects()
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "website_sync_connector_failed",
            program=program.slug,
            error=str(exc),
        )
        sync_run.status = "failed"
        sync_run.error_message = str(exc)[:2000]
        sync_run.completed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(sync_run)
        return sync_run

    sync_run.projects_discovered = len(discovered_projects)
    seen_project_ids: set[uuid.UUID] = set()
    verified_repo_ids: list[uuid.UUID] = []
    verification_cache: dict[str, dict[str, Any]] = {}
    added_names: list[str] = []
    updated_names: list[str] = []
    deactivated_names: list[str] = []
    flagged_changes: list[str] = []
    failed_verifications: list[dict[str, str]] = []

    for item in discovered_projects:
        existing = await _find_existing_project(
            db, program_year_id=program_year.id, discovered=item
        )
        change_type = "unchanged"
        active_mapping = None
        if existing is not None:
            active_mapping = next(
                (m for m in existing.repository_mappings if m.is_active), None
            )

        if existing is None:
            project = Project(
                program_id=program.id,
                program_year_id=program_year.id,
                external_id=item.external_id,
                normalized_project_url=item.normalized_project_url,
                dedup_key=item.dedup_key,
                name=item.name,
                description=item.description,
                technologies=item.technologies,
                admin_name=item.admin_name,
                admin_github=item.admin_github,
                mentors=item.mentors,
                difficulty=item.difficulty,
                project_page_url=item.project_page_url,
                source_url=item.source_url,
                discovered_github_url=item.github_url,
                verification_status="pending",
                is_active=True,
                first_seen_at=now,
                last_seen_at=now,
                last_synced_at=now,
                collected_at=item.collected_at,
            )
            db.add(project)
            await db.flush()
            change_type = "created"
            sync_run.projects_added += 1
            added_names.append(project.name)
        else:
            project = existing
            changed_fields = _project_fields_changed(project, item)
            was_inactive = not project.is_active
            if was_inactive:
                change_type = "reactivated"
            elif changed_fields:
                change_type = "updated"
                sync_run.projects_updated += 1
                updated_names.append(project.name)

            project.external_id = item.external_id or project.external_id
            project.normalized_project_url = (
                item.normalized_project_url or project.normalized_project_url
            )
            project.name = item.name
            project.description = item.description
            project.technologies = item.technologies
            project.admin_name = item.admin_name
            project.admin_github = item.admin_github
            project.mentors = item.mentors
            project.difficulty = item.difficulty
            project.project_page_url = item.project_page_url
            project.source_url = item.source_url
            project.is_active = True
            project.inactive_at = None
            project.last_seen_at = now
            project.last_synced_at = now
            project.collected_at = item.collected_at

        seen_project_ids.add(project.id)

        # Check for suspicious repository URL change before mutating mappings
        old_mapped_url = (
            github_service.normalize_github_repo_url(active_mapping.discovered_github_url)
            if active_mapping is not None
            else None
        )
        new_repo_url = github_service.normalize_github_repo_url(item.github_url)

        if active_mapping is not None and new_repo_url and old_mapped_url and new_repo_url != old_mapped_url:
            project.discovered_github_url = item.github_url
            await _flag_suspicious_repo_change(
                db, project=project, old_url=old_mapped_url, new_url=new_repo_url
            )
            sync_run.repos_flagged_change += 1
            flagged_changes.append(f"{project.name}: {old_mapped_url} -> {new_repo_url}")
        elif active_mapping is not None and not new_repo_url:
            await _flag_suspicious_repo_change(
                db,
                project=project,
                old_url=old_mapped_url or active_mapping.discovered_github_url,
                new_url="(removed)",
            )
            sync_run.repos_flagged_change += 1
            flagged_changes.append(f"{project.name}: {old_mapped_url} -> (removed)")
        else:
            project.discovered_github_url = item.github_url
            if not new_repo_url:
                project.verification_status = "missing_repo"
                project.verification_error = (
                    "No valid GitHub repository URL found on the official website."
                )
            else:
                if new_repo_url not in verification_cache:
                    verification_cache[new_repo_url] = await github_service.verify_repository(
                        access_token, new_repo_url
                    )
                ver = verification_cache[new_repo_url]
                if ver["verified"]:
                    repo = await _upsert_verified_repository(
                        db,
                        program_year_id=program_year.id,
                        verification=ver,
                        now=now,
                    )
                    if active_mapping is None or active_mapping.repository_id != repo.id:
                        existing_mapping = (
                            await db.execute(
                                select(ProjectRepositoryMapping).where(
                                    ProjectRepositoryMapping.project_id == project.id,
                                    ProjectRepositoryMapping.repository_id == repo.id,
                                )
                            )
                        ).scalar_one_or_none()
                        if existing_mapping is None:
                            db.add(
                                ProjectRepositoryMapping(
                                    project_id=project.id,
                                    repository_id=repo.id,
                                    discovered_github_url=new_repo_url,
                                    is_active=True,
                                    mapping_status="active",
                                    verified_at=now,
                                )
                            )
                        else:
                            existing_mapping.is_active = True
                            existing_mapping.mapping_status = "active"
                            existing_mapping.verified_at = now
                            existing_mapping.discovered_github_url = new_repo_url
                    project.verification_status = "verified"
                    project.verification_error = None
                    sync_run.repos_verified += 1
                    if repo.id not in verified_repo_ids:
                        verified_repo_ids.append(repo.id)
                else:
                    project.verification_status = ver["status"]
                    project.verification_error = ver.get("error")
                    sync_run.repos_failed_verification += 1
                    failed_verifications.append(
                        {
                            "project": project.name,
                            "url": new_repo_url,
                            "reason": ver.get("error") or ver["status"],
                        }
                    )

        db.add(
            ProjectSourceRecord(
                project_id=project.id,
                sync_run_id=sync_run.id,
                source_url=item.source_url,
                project_page_url=item.project_page_url,
                external_id=item.external_id,
                collected_at=item.collected_at,
                content_hash=item.content_hash,
                change_type=change_type,
                raw_payload=item.raw_payload,
            )
        )

    # Mark disappeared projects inactive (preserve historical records)
    active_projects = (
        await db.execute(
            select(Project).where(
                Project.program_year_id == program_year.id,
                Project.is_active.is_(True),
            )
        )
    ).scalars().all()
    for proj in active_projects:
        if proj.id not in seen_project_ids:
            proj.is_active = False
            proj.inactive_at = now
            proj.last_synced_at = now
            sync_run.projects_deactivated += 1
            deactivated_names.append(proj.name)
            db.add(
                ProjectSourceRecord(
                    project_id=proj.id,
                    sync_run_id=sync_run.id,
                    source_url=connector.source_url,
                    project_page_url=proj.project_page_url,
                    external_id=proj.external_id,
                    collected_at=now,
                    content_hash="deactivated",
                    change_type="deactivated",
                    raw_payload=None,
                )
            )

    rules_changed_note: str | None = None
    if program.rules_url:
        try:
            from app.services.program_discovery_service import (
                extract_rules_metadata_from_text,
            )

            validate_public_http_url(program.rules_url)
            async with _make_http_client() as client:
                robots_cache: dict = {}
                if await check_robots_allowed(client, program.rules_url, robots_cache):
                    resp = await _http_get(client, program.rules_url)
                    meta = extract_rules_metadata_from_text(resp.text)
                    old_hash = (program.rules_metadata or {}).get("rules_hash")
                    new_hash = meta.get("rules_hash")
                    if old_hash and new_hash and old_hash != new_hash:
                        rules_changed_note = (
                            f"Rules page for '{program.name}' ({program.rules_url}) changed; "
                            "existing scoring rules were preserved pending administrator review."
                        )
                        existing_flag = (
                            await db.execute(
                                select(ManualReviewFlag.id).where(
                                    ManualReviewFlag.reason == "program_rules_changed",
                                    ManualReviewFlag.status == "pending",
                                    ManualReviewFlag.details == rules_changed_note,
                                )
                            )
                        ).first()
                        if existing_flag is None:
                            db.add(
                                ManualReviewFlag(
                                    reason="program_rules_changed",
                                    details=rules_changed_note,
                                    status="pending",
                                )
                            )
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "program_rules_recheck_skipped",
                program=program.slug,
                error=str(exc),
            )

    sync_run.status = "completed"
    sync_run.completed_at = datetime.now(timezone.utc)
    sync_run.details = {
        "added": added_names[:50],
        "updated": updated_names[:50],
        "deactivated": deactivated_names[:50],
        "flagged_changes": flagged_changes[:50],
        "failed_verifications": failed_verifications[:50],
        **({"rules_changed": rules_changed_note} if rules_changed_note else {}),
    }

    await record_audit(
        db,
        actor_id=triggered_by_id,
        action="projects.website_sync",
        entity_type="sync_run",
        entity_id=sync_run.id,
        after_state={
            "program_slug": program.slug,
            "trigger_type": trigger_type,
            "discovered": sync_run.projects_discovered,
            "added": sync_run.projects_added,
            "updated": sync_run.projects_updated,
            "deactivated": sync_run.projects_deactivated,
            "repos_verified": sync_run.repos_verified,
            "repos_flagged_change": sync_run.repos_flagged_change,
        },
    )
    await db.commit()
    await db.refresh(sync_run)

    if enqueue_issue_sync and verified_repo_ids:
        _trigger_issue_monitoring_for_repos(
            verified_repo_ids,
            str(triggered_by_id) if triggered_by_id else None,
        )

    if settings.APP_ENV.lower() != "test" and enqueue_issue_sync:
        from app.services.user_sync_service import reconcile_user_contributions

        user_ids = (
            await db.execute(select(GithubAccount.user_id))
        ).scalars().all()
        for uid in user_ids:
            await reconcile_user_contributions(db, uid)

    return sync_run


def _trigger_issue_monitoring_for_repos(
    repo_ids: list[uuid.UUID], admin_user_id: str | None
) -> None:
    """Enqueue open-issue and PR reconciliation for newly verified repositories."""
    from app.tasks.sync_tasks import (
        sync_repository_issues,
        sync_repository_pull_requests,
    )

    for repo_id in repo_ids:
        try:
            sync_repository_issues.delay(str(repo_id), admin_user_id)
            sync_repository_pull_requests.delay(str(repo_id), admin_user_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "repo_issue_sync_enqueue_failed",
                repository_id=str(repo_id),
                error=str(exc),
            )
            break


async def resolve_flagged_repo_change(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    action: str,
    admin_user: User,
) -> Project:
    """Resolve a flagged repository URL change after administrator review."""
    project = (
        await db.execute(
            select(Project)
            .options(
                selectinload(Project.program),
                selectinload(Project.program_year),
                selectinload(Project.repository_mappings).selectinload(
                    ProjectRepositoryMapping.repository
                ),
            )
            .where(Project.id == project_id)
        )
    ).scalar_one_or_none()
    if project is None:
        raise ValueError("Project not found")

    pending_flags = (
        await db.execute(
            select(ManualReviewFlag).where(
                ManualReviewFlag.project_id == project.id,
                ManualReviewFlag.reason == "repository_url_changed",
                ManualReviewFlag.status == "pending",
            )
        )
    ).scalars().all()

    now = datetime.now(timezone.utc)
    if action == "keep_existing":
        for flag in pending_flags:
            flag.status = "dismissed"
            flag.reviewed_by_id = admin_user.id
            flag.resolved_at = now
        active_mapping = next(
            (m for m in project.repository_mappings if m.is_active), None
        )
        if active_mapping:
            project.discovered_github_url = active_mapping.discovered_github_url
            project.verification_status = "verified"
            project.verification_error = None
    elif action == "accept_new":
        new_url = github_service.normalize_github_repo_url(project.discovered_github_url)
        if not new_url:
            raise ValueError("No valid new GitHub URL to verify")
        token = await resolve_github_token(db, preferred_user_id=admin_user.id)
        ver = await github_service.verify_repository(token, new_url)
        if not ver["verified"]:
            raise ValueError(ver.get("error") or "New repository failed verification")

        for m in project.repository_mappings:
            if m.is_active:
                m.is_active = False
                m.mapping_status = "inactive"
        repo = await _upsert_verified_repository(
            db, program_year_id=project.program_year_id, verification=ver, now=now
        )
        mapping = next(
            (m for m in project.repository_mappings if m.repository_id == repo.id), None
        )
        if mapping is None:
            db.add(
                ProjectRepositoryMapping(
                    project_id=project.id,
                    repository_id=repo.id,
                    discovered_github_url=new_url,
                    is_active=True,
                    mapping_status="active",
                    verified_at=now,
                )
            )
        else:
            mapping.is_active = True
            mapping.mapping_status = "active"
            mapping.discovered_github_url = new_url
            mapping.verified_at = now

        project.verification_status = "verified"
        project.verification_error = None
        for flag in pending_flags:
            flag.status = "resolved"
            flag.reviewed_by_id = admin_user.id
            flag.resolved_at = now
        _trigger_issue_monitoring_for_repos([repo.id], str(admin_user.id))
    else:
        raise ValueError("action must be 'keep_existing' or 'accept_new'")

    await record_audit(
        db,
        actor_id=admin_user.id,
        action=f"project.repo_change_{action}",
        entity_type="project",
        entity_id=project.id,
        after_state={
            "verification_status": project.verification_status,
            "discovered_github_url": project.discovered_github_url,
        },
    )
    await db.commit()
    return project
