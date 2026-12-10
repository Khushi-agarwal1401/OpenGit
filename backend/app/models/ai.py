"""AI analysis and assignment comment draft models."""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import json_type, string_array_type

if TYPE_CHECKING:
    from app.models.issue import Issue
    from app.models.user import User


class AIIssueAnalysis(Base):
    """
    Stores AI-generated analysis of a GitHub issue.
    Advisory only — NEVER used for point scoring.
    One active analysis per issue (upsert pattern).
    """
    __tablename__ = "ai_issue_analyses"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("issues.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,  # one active analysis per issue
        index=True,
    )
    model_used: Mapped[str | None] = mapped_column(String(100), nullable=True)
    plain_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    expected_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    skills_required: Mapped[list | None] = mapped_column(string_array_type(), nullable=True)
    # ADVISORY only — maintainer labels are authoritative for scoring
    difficulty_estimate: Mapped[str | None] = mapped_column(String(50), nullable=True)
    implementation_approach: Mapped[str | None] = mapped_column(Text, nullable=True)
    files_to_investigate: Mapped[list | None] = mapped_column(string_array_type(), nullable=True)
    complexity_assessment: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 0.0–1.0
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    issue_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_usage: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    raw_response: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    issue: Mapped["Issue"] = relationship("Issue", back_populates="ai_analysis")  # noqa: F821


class AssignmentCommentDraft(Base):
    """
    Drafted GitHub comment requesting issue assignment or clarification.
    Must be explicitly approved by the user before posting.
    Stores full AI generation, issue snapshot, approval, and posting metadata.
    """
    __tablename__ = "assignment_comment_drafts"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    issue_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    generated_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    issue_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    issue_content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    issue_snapshot: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(100), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # pending | posted | rejected | stale
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    # pending | approved | rejected | superseded
    approval_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # not_posted | posting | posted | failed | blocked_stale | blocked
    posting_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="not_posted"
    )
    posting_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    posted_comment_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # assignment_request | clarification_request
    comment_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="assignment_request"
    )
    quality_checks: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    issue: Mapped["Issue"] = relationship("Issue", back_populates="assignment_drafts")  # noqa: F821
    user: Mapped["User"] = relationship("User", back_populates="assignment_drafts")  # noqa: F821
