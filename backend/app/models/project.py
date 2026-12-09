"""Project discovery, source records, repository mappings, and sync run models."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import json_type, string_array_type

if TYPE_CHECKING:
    from app.models.award import ManualReviewFlag
    from app.models.program import Program, ProgramYear
    from app.models.repository import Repository


class Project(Base):
    """
    Official program project discovered from NSOC or WOCS websites.

    Clearly separated from verified GitHub repositories, which are linked via
    ``ProjectRepositoryMapping`` only after GitHub API verification succeeds.
    """

    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint(
            "program_year_id", "dedup_key", name="uq_project_program_year_dedup"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("programs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    program_year_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("program_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    normalized_project_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Deterministic deduplication key: "id:<external_id>" or "url:<normalized_project_url>"
    dedup_key: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    technologies: Mapped[list | None] = mapped_column(string_array_type(), nullable=True)
    admin_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    admin_github: Mapped[str | None] = mapped_column(String(200), nullable=True)
    mentors: Mapped[list | None] = mapped_column(json_type(), nullable=True)
    difficulty: Mapped[str | None] = mapped_column(String(50), nullable=True)
    project_page_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    discovered_github_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pending | verified | unverified | missing_repo | flagged_change | issues_disabled | inaccessible
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending", index=True
    )
    verification_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inactive_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    program: Mapped["Program"] = relationship("Program", back_populates="projects")
    program_year: Mapped["ProgramYear"] = relationship(
        "ProgramYear", back_populates="projects"
    )
    source_records: Mapped[list["ProjectSourceRecord"]] = relationship(
        "ProjectSourceRecord",
        back_populates="project",
        cascade="all, delete-orphan",
        order_by="ProjectSourceRecord.collected_at.desc()",
    )
    repository_mappings: Mapped[list["ProjectRepositoryMapping"]] = relationship(
        "ProjectRepositoryMapping",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    manual_review_flags: Mapped[list["ManualReviewFlag"]] = relationship(
        "ManualReviewFlag",
        back_populates="project",
    )

    @property
    def program_slug(self) -> str | None:
        program = self.__dict__.get("program")
        return getattr(program, "slug", None)

    @property
    def program_year_value(self) -> int | None:
        year = self.__dict__.get("program_year")
        return getattr(year, "year", None)


class ProjectSourceRecord(Base):
    """Timestamped snapshot of a project record collected from an official website."""

    __tablename__ = "project_source_records"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sync_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sync_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    project_page_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # created | updated | unchanged | reactivated | deactivated
    change_type: Mapped[str] = mapped_column(String(30), nullable=False)
    raw_payload: Mapped[dict | None] = mapped_column(json_type(), nullable=True)

    project: Mapped["Project"] = relationship(
        "Project", back_populates="source_records"
    )
    sync_run: Mapped["SyncRun | None"] = relationship(
        "SyncRun", back_populates="source_records"
    )


class ProjectRepositoryMapping(Base):
    """Verified link between a website-discovered project and a GitHub repository."""

    __tablename__ = "project_repository_mappings"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "repository_id", name="uq_project_repository_mapping"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    discovered_github_url: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # active | flagged_for_review | inactive
    mapping_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="active"
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    project: Mapped["Project"] = relationship(
        "Project", back_populates="repository_mappings"
    )
    repository: Mapped["Repository"] = relationship(
        "Repository", back_populates="project_mappings"
    )


class SyncRun(Base):
    """Audit log of every official website project discovery synchronization run."""

    __tablename__ = "sync_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    program_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("programs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    program_year_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("program_years.id", ondelete="SET NULL"),
        nullable=True,
    )
    program_slug: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    # initial_setup | scheduled | manual
    trigger_type: Mapped[str] = mapped_column(String(30), nullable=False)
    triggered_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # running | completed | partial_error | failed
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="running", index=True
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    projects_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    projects_deactivated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    repos_verified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    repos_failed_verification: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    repos_flagged_change: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    source_records: Mapped[list["ProjectSourceRecord"]] = relationship(
        "ProjectSourceRecord", back_populates="sync_run"
    )
