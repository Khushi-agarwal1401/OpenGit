"""Read-only setup status.

The dashboard uses this endpoint to show an actionable "setup required" screen
instead of inventing live data. It deliberately exposes only booleans and
counts — never secrets or tokens.
"""
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import settings
from app.models.issue import Issue
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.repository import Repository
from app.schemas.common import SetupStatusSchema

router = APIRouter(prefix="/setup", tags=["setup"])


@router.get("/status", response_model=SetupStatusSchema)
async def get_setup_status(db: AsyncSession = Depends(get_db)):
    programs = (
        await db.execute(select(Program).order_by(Program.slug))
    ).scalars().all()

    program_years = (
        await db.execute(select(func.count(ProgramYear.id)))
    ).scalar_one()
    scoring_rules = (
        await db.execute(select(func.count(ScoringRule.id)))
    ).scalar_one()

    repo_rows = (
        await db.execute(
            select(Program.slug, func.count(Repository.id))
            .join(ProgramYear, ProgramYear.id == Repository.program_year_id)
            .join(Program, Program.id == ProgramYear.program_id)
            .where(Repository.is_monitored.is_(True))
            .group_by(Program.slug)
        )
    ).all()
    by_slug = {slug: int(count) for slug, count in repo_rows}
    monitored_total = sum(by_slug.values())

    issues_tracked = (
        await db.execute(select(func.count(Issue.id)))
    ).scalar_one()

    github_oauth = settings.github_oauth_configured
    webhook = settings.webhook_configured
    ai = settings.ai_configured
    token_storage = settings.encryption_configured

    missing_steps: list[str] = []
    if not github_oauth:
        missing_steps.append(
            "Configure GitHub OAuth (GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET)."
        )
    if not webhook:
        missing_steps.append(
            "Configure the webhook secret (GITHUB_WEBHOOK_SECRET) and expose POST /webhooks/github."
        )
    if not ai:
        missing_steps.append("Configure GEMINI_API_KEY to enable AI issue analysis.")
    if not token_storage:
        missing_steps.append("Configure ENCRYPTION_KEY to store GitHub tokens securely.")
    if not programs:
        missing_steps.append(
            "Add or seed programs (NSOC, WOCS, or add your own program)."
        )
    if int(program_years or 0) == 0:
        missing_steps.append("Create a program year for at least one program.")
    if int(scoring_rules or 0) == 0:
        missing_steps.append("Add scoring rules for each program year.")
    if monitored_total == 0:
        missing_steps.append(
            "Run website project discovery sync (Sync Now on the Projects page) or add a program to discover and verify repositories."
        )

    return {
        "github_oauth_configured": github_oauth,
        "github_webhook_configured": webhook,
        "ai_configured": ai,
        "token_storage_configured": token_storage,
        "database_configured": True,
        "programs": [
            {
                "id": str(p.id),
                "slug": p.slug,
                "name": p.name,
                "website_url": p.website_url,
                "verification_status": p.verification_status,
                "is_active": p.is_active,
            }
            for p in programs
        ],
        "program_years": int(program_years or 0),
        "scoring_rules": int(scoring_rules or 0),
        "monitored_repositories": monitored_total,
        "monitored_by_program": by_slug,
        "monitored_nsoc_repositories": by_slug.get("nsoc", 0),
        "monitored_wocs_repositories": by_slug.get("wocs", 0),
        "issues_tracked": int(issues_tracked or 0),
        "ready_to_track": github_oauth and monitored_total > 0 and int(scoring_rules or 0) > 0,
        "missing_steps": missing_steps,
    }
