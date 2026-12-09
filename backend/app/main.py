"""
FastAPI application entry point.
"""
from contextlib import asynccontextmanager
import asyncio

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.base import AsyncSessionLocal
from app.models.project import SyncRun

configure_logging()
logger = get_logger(__name__)


async def _run_initial_website_sync() -> None:
    """Run initial project discovery once if no sync run has been recorded yet."""
    from app.services.project_sync_service import sync_program_websites

    try:
        async with AsyncSessionLocal() as db:
            has_run = (await db.execute(select(SyncRun.id).limit(1))).first()
            if has_run is not None:
                return
            logger.info("initial_website_sync_starting")
            await sync_program_websites(
                db,
                trigger_type="initial_setup",
                enqueue_issue_sync=True,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("initial_website_sync_failed", error=str(exc))


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = settings.missing_production_configuration()
    if settings.is_production and missing:
        raise RuntimeError(
            "Missing required production configuration: " + ", ".join(missing)
        )
    if missing:
        logger.warning("incomplete_setup", missing=missing)
    logger.info("startup", env=settings.APP_ENV)
    startup_sync_task: asyncio.Task | None = None
    if settings.APP_ENV.lower() != "test" and settings.AUTO_SYNC_ON_STARTUP:
        startup_sync_task = asyncio.create_task(_run_initial_website_sync())
    yield
    if startup_sync_task is not None and not startup_sync_task.done():
        startup_sync_task.cancel()
    logger.info("shutdown")


app = FastAPI(
    title="Open-Source Contribution Tracker",
    description="Track NSOC and WOCS contributions with AI-powered issue analysis.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routers
from app.api.v1 import (
    auth,
    contributions,
    issues,
    leaderboard,
    programs,
    projects,
    repositories,
    setup,
)
from app.webhooks.github_webhook import router as webhook_router

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(programs.router, prefix=API_PREFIX)
app.include_router(projects.router, prefix=API_PREFIX)
app.include_router(repositories.router, prefix=API_PREFIX)
app.include_router(issues.router, prefix=API_PREFIX)
app.include_router(contributions.router, prefix=API_PREFIX)
app.include_router(leaderboard.router, prefix=API_PREFIX)
app.include_router(setup.router, prefix=API_PREFIX)
app.include_router(webhook_router)


@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc):
    logger.error("unhandled_exception", error=str(exc), path=str(request.url))
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
