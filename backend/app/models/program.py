"""Program, ProgramYear, and ScoringRule models."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import json_type

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.repository import Repository


class Program(Base):
    __tablename__ = "programs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    slug: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_website_url: Mapped[str | None] = mapped_column(
        String(512), nullable=True, index=True
    )
    rules_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    official_leaderboard_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    rules_metadata: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    # verified | unverified | rejected
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="verified", server_default="verified", index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    verified_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    years: Mapped[list["ProgramYear"]] = relationship(
        "ProgramYear", back_populates="program", cascade="all, delete-orphan"
    )
    projects: Mapped[list["Project"]] = relationship(  # noqa: F821
        "Project", back_populates="program"
    )
    enrollments: Mapped[list["UserProgramEnrollment"]] = relationship(
        "UserProgramEnrollment", back_populates="program", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Program slug={self.slug} name={self.name}>"


class ProgramYear(Base):
    __tablename__ = "program_years"
    __table_args__ = (UniqueConstraint("program_id", "year", name="uq_program_year"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("programs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str | None] = mapped_column(String(50), nullable=True)  # e.g. "2024-2025"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    program: Mapped["Program"] = relationship("Program", back_populates="years")
    scoring_rules: Mapped[list["ScoringRule"]] = relationship(
        "ScoringRule", back_populates="program_year", cascade="all, delete-orphan"
    )
    repositories: Mapped[list["Repository"]] = relationship(  # noqa: F821
        "Repository", back_populates="program_year"
    )
    projects: Mapped[list["Project"]] = relationship(  # noqa: F821
        "Project", back_populates="program_year"
    )

    def __repr__(self) -> str:
        return f"<ProgramYear program_id={self.program_id} year={self.year}>"


class ScoringRule(Base):
    __tablename__ = "scoring_rules"
    __table_args__ = (
        UniqueConstraint("program_year_id", "difficulty_level", name="uq_scoring_rule"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    program_year_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("program_years.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    difficulty_level: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # 'level 1' | 'level 2' | 'level 3'
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    program_year: Mapped["ProgramYear"] = relationship("ProgramYear", back_populates="scoring_rules")

    def __repr__(self) -> str:
        return f"<ScoringRule year={self.program_year_id} level={self.difficulty_level} pts={self.points}>"


class UserProgramEnrollment(Base):
    """Tracks which programs a user has joined and optional community verification."""

    __tablename__ = "user_program_enrollments"
    __table_args__ = (
        UniqueConstraint("user_id", "program_id", name="uq_user_program_enrollment"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("programs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    program: Mapped["Program"] = relationship("Program", back_populates="enrollments")
