"""PullRequest and IssuePullRequest models."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base


class PullRequest(Base):
    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_pr_number", name="uq_pr_repo_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    github_pr_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    github_pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open"
    )  # open | closed | merged
    github_url: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    author_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_merged: Mapped[bool] = mapped_column(Boolean, default=False)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_by_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    labels: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Relationships
    repository: Mapped["Repository"] = relationship(  # noqa: F821
        "Repository", back_populates="pull_requests"
    )
    author: Mapped["User | None"] = relationship("User", back_populates="pull_requests")  # noqa: F821
    issue_links: Mapped[list["IssuePullRequest"]] = relationship(
        "IssuePullRequest", back_populates="pull_request", cascade="all, delete-orphan"
    )
    point_award: Mapped["PointAward | None"] = relationship(  # noqa: F821
        "PointAward", back_populates="pull_request", uselist=False
    )
    manual_review_flags: Mapped[list["ManualReviewFlag"]] = relationship(  # noqa: F821
        "ManualReviewFlag", back_populates="pull_request"
    )

    @property
    def repository_full_name(self) -> str | None:
        repo = self.__dict__.get("repository")
        return getattr(repo, "full_name", None)

    @property
    def program_slug(self) -> str | None:
        repo = self.__dict__.get("repository")
        return getattr(repo, "program_slug", None)

    @property
    def program_year(self) -> int | None:
        repo = self.__dict__.get("repository")
        return getattr(repo, "program_year_value", None)

    def __repr__(self) -> str:
        return f"<PullRequest #{self.github_pr_number} merged={self.is_merged}>"


class IssuePullRequest(Base):
    """Junction table linking an issue to a pull request with link metadata."""
    __tablename__ = "issue_pull_requests"
    __table_args__ = (
        UniqueConstraint("issue_id", "pull_request_id", name="uq_issue_pr"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("pull_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    link_source: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'body' | 'comment' | 'manual'
    link_pattern: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )  # 'fixes' | 'closes' | 'resolves' | ...
    # valid | ambiguous | invalid. Parsed closing keywords start as valid;
    # reviewers or stronger validation can downgrade a link.
    validation_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="valid", server_default="valid"
    )
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    issue: Mapped["Issue"] = relationship("Issue", back_populates="pr_links")
    pull_request: Mapped["PullRequest"] = relationship("PullRequest", back_populates="issue_links")
