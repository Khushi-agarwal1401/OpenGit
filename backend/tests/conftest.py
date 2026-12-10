"""
Pytest fixtures for the full test suite.

Uses an in-memory SQLite database (via aiosqlite) for speed.
Tests that need PostgreSQL-specific behavior (JSONB, arrays) use mocks.
"""
import os
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

# Configure the environment BEFORE importing any application module. app.db.base
# creates the engine at import time, so the test database URL must already be set.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-minimum-32-chars-long!")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SYNC_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("GITHUB_CLIENT_ID", "test-client")
os.environ.setdefault("GITHUB_CLIENT_SECRET", "test-secret")
os.environ.setdefault("GITHUB_WEBHOOK_SECRET", "test-webhook-secret")
os.environ.setdefault("GEMINI_API_KEY", "test-gemini-fake-key")
os.environ.setdefault("GEMINI_MODEL", "gemini-3.8-flash")
# Valid, deterministic Fernet key for tests.
os.environ.setdefault(
    "ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
)
os.environ.setdefault("CELERY_BROKER_URL", "redis://localhost:6379/15")
os.environ.setdefault("CELERY_RESULT_BACKEND", "redis://localhost:6379/15")

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.base import Base, get_db
from app.main import app
from app.models.program import Program, ProgramYear, ScoringRule
from app.models.repository import Repository
from app.models.user import GithubAccount, User

# Use SQLite for tests
TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def engine():
    """
    Fresh in-memory database per test.

    This guarantees perfect isolation even though code under test calls
    ``commit()`` (e.g. the scoring engine). In-memory SQLite makes this cheap.
    """
    engine = create_async_engine(
        TEST_DB_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db(engine) -> AsyncGenerator[AsyncSession, None]:
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def nsoc_program(db: AsyncSession) -> Program:
    program = Program(slug="nsoc", name="NSOC", is_active=True)
    db.add(program)
    await db.flush()
    return program


@pytest_asyncio.fixture
async def wocs_program(db: AsyncSession) -> Program:
    program = Program(slug="wocs", name="WOCS", is_active=True)
    db.add(program)
    await db.flush()
    return program


@pytest_asyncio.fixture
async def nsoc_year(db: AsyncSession, nsoc_program: Program) -> ProgramYear:
    year = ProgramYear(program_id=nsoc_program.id, year=2024, label="2024", is_active=True)
    db.add(year)
    await db.flush()
    return year


@pytest_asyncio.fixture
async def wocs_year(db: AsyncSession, wocs_program: Program) -> ProgramYear:
    year = ProgramYear(program_id=wocs_program.id, year=2024, label="2024", is_active=True)
    db.add(year)
    await db.flush()
    return year


@pytest_asyncio.fixture
async def nsoc_rules(db: AsyncSession, nsoc_year: ProgramYear) -> list[ScoringRule]:
    rules = [
        ScoringRule(program_year_id=nsoc_year.id, difficulty_level="level 1", points=3),
        ScoringRule(program_year_id=nsoc_year.id, difficulty_level="level 2", points=5),
        ScoringRule(program_year_id=nsoc_year.id, difficulty_level="level 3", points=10),
    ]
    db.add_all(rules)
    await db.flush()
    return rules


@pytest_asyncio.fixture
async def wocs_rules(db: AsyncSession, wocs_year: ProgramYear) -> list[ScoringRule]:
    rules = [
        ScoringRule(program_year_id=wocs_year.id, difficulty_level="level 1", points=2),
        ScoringRule(program_year_id=wocs_year.id, difficulty_level="level 2", points=5),
        ScoringRule(program_year_id=wocs_year.id, difficulty_level="level 3", points=11),
    ]
    db.add_all(rules)
    await db.flush()
    return rules


@pytest_asyncio.fixture
async def nsoc_repo(db: AsyncSession, nsoc_year: ProgramYear) -> Repository:
    repo = Repository(
        program_year_id=nsoc_year.id,
        github_repo_id=100001,
        owner="nsoc-org",
        name="project-alpha",
        full_name="nsoc-org/project-alpha",
        github_url="https://github.com/nsoc-org/project-alpha",
        is_monitored=True,
    )
    db.add(repo)
    await db.flush()
    return repo


@pytest_asyncio.fixture
async def wocs_repo(db: AsyncSession, wocs_year: ProgramYear) -> Repository:
    repo = Repository(
        program_year_id=wocs_year.id,
        github_repo_id=200001,
        owner="wocs-org",
        name="project-beta",
        full_name="wocs-org/project-beta",
        github_url="https://github.com/wocs-org/project-beta",
        is_monitored=True,
    )
    db.add(repo)
    await db.flush()
    return repo


@pytest_asyncio.fixture
async def contributor_user(db: AsyncSession) -> User:
    user = User(
        email="contributor@example.com",
        username="testcontributor",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    gh_account = GithubAccount(
        user_id=user.id,
        github_user_id=99999,
        github_username="testcontributor",
        access_token_encrypted="encrypted_fake_token",
    )
    db.add(gh_account)
    await db.flush()
    return user


@pytest_asyncio.fixture
async def other_user(db: AsyncSession) -> User:
    user = User(
        email="other@example.com",
        username="otheruser",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user
