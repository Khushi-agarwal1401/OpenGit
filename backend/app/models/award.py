"""PointAward and ManualReviewFlag models."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.issue import Issue
    from app.models.program import Program, ProgramYear, ScoringRule
    from app.models.project import Project
    from app.models.pull_request import PullRequest
    from app.models.user import User


class PointAward(Base):
    """
    Immutable record of a point award.

    CRITICAL CONSTRAINT: issue_id is UNIQUE — one award per issue, ever.
    This is enforced at the DB level to handle concurrent webhook deliveries
    safely. Assignments use INSERT ... ON CONFLICT DO NOTHING.
    """
    __tablename__ = "point_awards"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # UNIQUE on issue_id: one award per issue, regardless of user or PR
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,  # THE key safety constraint
        index=True,
    )
    pull_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("pull_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    program_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("programs.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    program_year_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("program_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    scoring_rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("scoring_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    # Snapshot of the difficulty label at the time of award — immutable
    difficulty_label: Mapped[str] = mapped_column(String(100), nullable=False)
    # Points awarded — immutable; never changes even if scoring rules change
    points_awarded: Mapped[int] = mapped_column(Integer, nullable=False)
    awarded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    award_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships
    issue: Mapped["Issue"] = relationship("Issue", back_populates="point_award")  # noqa: F821
    pull_request: Mapped["PullRequest"] = relationship(  # noqa: F821
        "PullRequest", back_populates="point_award"
    )
    user: Mapped["User"] = relationship("User", back_populates="point_awards")  # noqa: F821
    program: Mapped["Program"] = relationship("Program")  # noqa: F821
    program_year: Mapped["ProgramYear"] = relationship("ProgramYear")  # noqa: F821
    scoring_rule: Mapped["ScoringRule"] = relationship("ScoringRule")  # noqa: F821

    @property
    def program_slug(self) -> str | None:
        program = self.__dict__.get("program")
        return getattr(program, "slug", None)

    @property
    def program_year_value(self) -> int | None:
        year = self.__dict__.get("program_year")
        return getattr(year, "year", None)

    def __repr__(self) -> str:
        return (
            f"<PointAward issue={self.issue_id} pts={self.points_awarded} "
            f"user={self.user_id}>"
        )


class ManualReviewFlag(Base):
    """Flag raised when automatic scoring cannot be determined safely."""
    __tablename__ = "manual_review_flags"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=True, index=True
    )
    pull_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("pull_requests.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Reason codes: no_label | conflicting_labels | no_pr_link | ambiguous_pr_link
    # | multiple_prs | pr_author_mismatch | repo_not_configured | ...
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Status: pending | resolved | dismissed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    issue: Mapped["Issue | None"] = relationship("Issue", back_populates="manual_review_flags")  # noqa: F821
    pull_request: Mapped["PullRequest | None"] = relationship(  # noqa: F821
        "PullRequest", back_populates="manual_review_flags"
    )
    project: Mapped["Project | None"] = relationship(  # noqa: F821
        "Project", back_populates="manual_review_flags"
    )
