"""Align missing issue/PR columns and add users.last_contributions_synced_at.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 00:45:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "issues",
        sa.Column("label_history_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "issue_assignments",
        sa.Column("maintainer_github_username", sa.String(100), nullable=True),
    )
    op.add_column(
        "issue_assignments",
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "issue_assignments",
        sa.Column("verification_source", sa.String(30), nullable=True),
    )
    op.add_column(
        "issue_pull_requests",
        sa.Column(
            "validation_status",
            sa.String(20),
            server_default="valid",
            nullable=False,
        ),
    )
    op.add_column(
        "issue_pull_requests",
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("last_contributions_synced_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "last_contributions_synced_at")
    op.drop_column("issue_pull_requests", "validated_at")
    op.drop_column("issue_pull_requests", "validation_status")
    op.drop_column("issue_assignments", "verification_source")
    op.drop_column("issue_assignments", "verified_at")
    op.drop_column("issue_assignments", "maintainer_github_username")
    op.drop_column("issues", "label_history_synced_at")
