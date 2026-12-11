"""
FastAPI application entry point.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.services.scheduler_service import (
    start_background_scheduler,
    stop_background_scheduler,
)

configure_logging()
logger = get_logger(__name__)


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
    if settings.APP_ENV.lower() != "test" and settings.IN_PROCESS_SCHEDULER_ENABLED:
        start_background_scheduler()
    yield
    stop_background_scheduler()
    logger.info("shutdown")


app = FastAPI(
    title="Open-Source Contribution Tracker",
    description="Track open-source program contributions with AI-powered issue analysis.",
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
