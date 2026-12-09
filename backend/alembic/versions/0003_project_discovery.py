"""Add projects, project_source_records, project_repository_mappings, sync_runs, and repo verification columns.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 00:05:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- repositories verification metadata ---
    op.add_column("repositories", sa.Column("default_branch", sa.String(100), nullable=True))
    op.add_column("repositories", sa.Column("language", sa.String(100), nullable=True))
    op.add_column("repositories", sa.Column("visibility", sa.String(30), nullable=True))
    op.add_column(
        "repositories",
        sa.Column("is_private", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "repositories",
        sa.Column("has_issues", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "repositories",
        sa.Column(
            "verification_status",
            sa.String(30),
            server_default="verified",
            nullable=False,
        ),
    )
    op.add_column("repositories", sa.Column("verification_error", sa.Text(), nullable=True))
    op.add_column(
        "repositories",
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "repositories",
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )

    # --- projects ---
    op.create_table(
        "projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_year_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("normalized_project_url", sa.Text(), nullable=True),
        sa.Column("dedup_key", sa.String(512), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("technologies", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("admin_name", sa.String(200), nullable=True),
        sa.Column("admin_github", sa.String(200), nullable=True),
        sa.Column("mentors", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("difficulty", sa.String(50), nullable=True),
        sa.Column("project_page_url", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("discovered_github_url", sa.Text(), nullable=True),
        sa.Column(
            "verification_status",
            sa.String(30),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("verification_error", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("inactive_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["program_id"], ["programs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["program_year_id"], ["program_years.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("program_year_id", "dedup_key", name="uq_project_program_year_dedup"),
    )
    op.create_index("ix_projects_program_id", "projects", ["program_id"])
    op.create_index("ix_projects_program_year_id", "projects", ["program_year_id"])
    op.create_index("ix_projects_external_id", "projects", ["external_id"])
    op.create_index("ix_projects_verification_status", "projects", ["verification_status"])
    op.create_index("ix_projects_is_active", "projects", ["is_active"])

    # --- sync_runs ---
    op.create_table(
        "sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("program_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("program_year_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("program_slug", sa.String(50), nullable=False),
        sa.Column("trigger_type", sa.String(30), nullable=False),
        sa.Column("triggered_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(20), server_default="running", nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("projects_discovered", sa.Integer(), server_default="0", nullable=False),
        sa.Column("projects_added", sa.Integer(), server_default="0", nullable=False),
        sa.Column("projects_updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("projects_deactivated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("repos_verified", sa.Integer(), server_default="0", nullable=False),
        sa.Column("repos_failed_verification", sa.Integer(), server_default="0", nullable=False),
        sa.Column("repos_flagged_change", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["program_id"], ["programs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["program_year_id"], ["program_years.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["triggered_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sync_runs_program_id", "sync_runs", ["program_id"])
    op.create_index("ix_sync_runs_program_slug", "sync_runs", ["program_slug"])
    op.create_index("ix_sync_runs_status", "sync_runs", ["status"])

    # --- project_source_records ---
    op.create_table(
        "project_source_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sync_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("project_page_url", sa.Text(), nullable=True),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("change_type", sa.String(30), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sync_run_id"], ["sync_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_project_source_records_project_id", "project_source_records", ["project_id"])
    op.create_index("ix_project_source_records_sync_run_id", "project_source_records", ["sync_run_id"])

    # --- project_repository_mappings ---
    op.create_table(
        "project_repository_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("discovered_github_url", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("mapping_status", sa.String(30), server_default="active", nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["repository_id"], ["repositories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "repository_id", name="uq_project_repository_mapping"),
    )
    op.create_index(
        "ix_project_repository_mappings_project_id",
        "project_repository_mappings",
        ["project_id"],
    )
    op.create_index(
        "ix_project_repository_mappings_repository_id",
        "project_repository_mappings",
        ["repository_id"],
    )

    # --- manual_review_flags.project_id ---
    op.add_column(
        "manual_review_flags",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_manual_review_flags_project_id",
        "manual_review_flags",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_manual_review_flags_project_id", "manual_review_flags", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_manual_review_flags_project_id", table_name="manual_review_flags")
    op.drop_constraint("fk_manual_review_flags_project_id", "manual_review_flags", type_="foreignkey")
    op.drop_column("manual_review_flags", "project_id")

    op.drop_table("project_repository_mappings")
    op.drop_table("project_source_records")
    op.drop_table("sync_runs")
    op.drop_table("projects")

    op.drop_column("repositories", "last_synced_at")
    op.drop_column("repositories", "verified_at")
    op.drop_column("repositories", "verification_error")
    op.drop_column("repositories", "verification_status")
    op.drop_column("repositories", "has_issues")
    op.drop_column("repositories", "is_private")
    op.drop_column("repositories", "visibility")
    op.drop_column("repositories", "language")
    op.drop_column("repositories", "default_branch")
