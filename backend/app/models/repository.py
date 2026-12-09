"""Repository model."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.issue import Issue
    from app.models.program import ProgramYear
    from app.models.project import ProjectRepositoryMapping
    from app.models.pull_request import PullRequest
    from app.models.webhook import GithubWebhookDelivery


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    program_year_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("program_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    github_repo_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name: Mapped[str] = mapped_column(String(300), nullable=False, unique=True, index=True)
    github_url: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_branch: Mapped[str | None] = mapped_column(String(100), nullable=True)
    language: Mapped[str | None] = mapped_column(String(100), nullable=True)
    visibility: Mapped[str | None] = mapped_column(String(30), nullable=True)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False)
    has_issues: Mapped[bool] = mapped_column(Boolean, default=True)
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="verified"
    )
    verification_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    webhook_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Fernet-encrypted per-repository webhook secret.
    webhook_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    program_year: Mapped["ProgramYear"] = relationship(  # noqa: F821
        "ProgramYear", back_populates="repositories"
    )
    issues: Mapped[list["Issue"]] = relationship(  # noqa: F821
        "Issue", back_populates="repository", cascade="all, delete-orphan"
    )
    pull_requests: Mapped[list["PullRequest"]] = relationship(  # noqa: F821
        "PullRequest", back_populates="repository", cascade="all, delete-orphan"
    )
    webhook_deliveries: Mapped[list["GithubWebhookDelivery"]] = relationship(  # noqa: F821
        "GithubWebhookDelivery", back_populates="repository"
    )
    project_mappings: Mapped[list["ProjectRepositoryMapping"]] = relationship(  # noqa: F821
        "ProjectRepositoryMapping", back_populates="repository"
    )

    @property
    def webhook_configured(self) -> bool:
        return self.webhook_id is not None

    @property
    def program_slug(self) -> str | None:
        year = self.__dict__.get("program_year")
        program = getattr(year, "program", None) if year else None
        return getattr(program, "slug", None)

    @property
    def program_year_value(self) -> int | None:
        year = self.__dict__.get("program_year")
        return getattr(year, "year", None)

    def __repr__(self) -> str:
        return f"<Repository full_name={self.full_name}>"
