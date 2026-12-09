"""Issue, IssueLabel, IssueLabelEvent, and IssueAssignment models."""
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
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


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_issue_number", name="uq_issue_repo_number"),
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
    github_issue_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    github_issue_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open | closed
    github_url: Mapped[str] = mapped_column(Text, nullable=False)
    author_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_assigned: Mapped[bool] = mapped_column(Boolean, default=False)
    assignee_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # When label history started being recorded by this application. If a PR
    # merged before this point, scoring treats the historical label state as
    # ambiguous rather than guessing.
    label_history_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationships
    repository: Mapped["Repository"] = relationship(  # noqa: F821
        "Repository", back_populates="issues"
    )
    labels: Mapped[list["IssueLabel"]] = relationship(
        "IssueLabel", back_populates="issue", cascade="all, delete-orphan"
    )
    label_events: Mapped[list["IssueLabelEvent"]] = relationship(
        "IssueLabelEvent", back_populates="issue", cascade="all, delete-orphan",
        order_by="IssueLabelEvent.occurred_at"
    )
    assignments: Mapped[list["IssueAssignment"]] = relationship(
        "IssueAssignment", back_populates="issue", cascade="all, delete-orphan"
    )
    pr_links: Mapped[list["IssuePullRequest"]] = relationship(  # noqa: F821
        "IssuePullRequest", back_populates="issue", cascade="all, delete-orphan"
    )
    point_award: Mapped["PointAward | None"] = relationship(  # noqa: F821
        "PointAward", back_populates="issue", uselist=False
    )
    ai_analysis: Mapped["AIIssueAnalysis | None"] = relationship(  # noqa: F821
        "AIIssueAnalysis", back_populates="issue", uselist=False
    )
    assignment_drafts: Mapped[list["AssignmentCommentDraft"]] = relationship(  # noqa: F821
        "AssignmentCommentDraft", back_populates="issue"
    )
    manual_review_flags: Mapped[list["ManualReviewFlag"]] = relationship(  # noqa: F821
        "ManualReviewFlag", back_populates="issue"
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
        return f"<Issue #{self.github_issue_number} {self.title[:40]}>"


class IssueLabel(Base):
    __tablename__ = "issue_labels"
    __table_args__ = (UniqueConstraint("issue_id", "name", name="uq_issue_label"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    color: Mapped[str | None] = mapped_column(String(10), nullable=True)

    issue: Mapped["Issue"] = relationship("Issue", back_populates="labels")

    @property
    def normalized_name(self) -> str:
        return self.name.strip().lower()


class IssueLabelEvent(Base):
    """Immutable audit trail of label changes on an issue."""
    __tablename__ = "issue_label_events"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # 'labeled' | 'unlabeled'
    label_name: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    webhook_delivery_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("github_webhook_deliveries.id", ondelete="SET NULL"),
        nullable=True,
    )

    issue: Mapped["Issue"] = relationship("Issue", back_populates="label_events")


class IssueAssignment(Base):
    __tablename__ = "issue_assignments"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    github_username: Mapped[str] = mapped_column(String(100), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    unassigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    maintainer_github_username: Mapped[str | None] = mapped_column(String(100), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_source: Mapped[str | None] = mapped_column(String(30), nullable=True)

    issue: Mapped["Issue"] = relationship("Issue", back_populates="assignments")
    user: Mapped["User"] = relationship("User")  # noqa: F821
