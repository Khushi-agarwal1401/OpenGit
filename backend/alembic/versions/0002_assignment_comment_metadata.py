"""Add AI generation, approval, and posting metadata to assignment_comment_drafts.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09 00:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assignment_comment_drafts", sa.Column("generated_comment", sa.Text(), nullable=True))
    op.add_column("assignment_comment_drafts", sa.Column("final_comment", sa.Text(), nullable=True))
    op.add_column("assignment_comment_drafts", sa.Column("issue_url", sa.Text(), nullable=True))
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("issue_updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("issue_content_hash", sa.String(64), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("issue_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("model_used", sa.String(100), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column(
            "approval_status",
            sa.String(20),
            server_default="pending",
            nullable=False,
        ),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column(
            "posting_status",
            sa.String(30),
            server_default="not_posted",
            nullable=False,
        ),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("posting_error", sa.Text(), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("posted_comment_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column(
            "comment_type",
            sa.String(30),
            server_default="assignment_request",
            nullable=False,
        ),
    )
    op.add_column(
        "assignment_comment_drafts",
        sa.Column("quality_checks", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("assignment_comment_drafts", "quality_checks")
    op.drop_column("assignment_comment_drafts", "comment_type")
    op.drop_column("assignment_comment_drafts", "posted_comment_id")
    op.drop_column("assignment_comment_drafts", "posting_error")
    op.drop_column("assignment_comment_drafts", "posting_status")
    op.drop_column("assignment_comment_drafts", "approved_at")
    op.drop_column("assignment_comment_drafts", "approval_status")
    op.drop_column("assignment_comment_drafts", "generated_at")
    op.drop_column("assignment_comment_drafts", "model_used")
    op.drop_column("assignment_comment_drafts", "issue_snapshot")
    op.drop_column("assignment_comment_drafts", "issue_content_hash")
    op.drop_column("assignment_comment_drafts", "issue_updated_at")
    op.drop_column("assignment_comment_drafts", "issue_url")
    op.drop_column("assignment_comment_drafts", "final_comment")
    op.drop_column("assignment_comment_drafts", "generated_comment")
