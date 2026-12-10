"""Add dynamic program metadata, verification workflow, and user enrollments."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "programs",
        sa.Column("normalized_website_url", sa.String(512), nullable=True),
    )
    op.add_column(
        "programs",
        sa.Column("rules_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "programs",
        sa.Column("official_leaderboard_url", sa.Text(), nullable=True),
    )
    op.add_column(
        "programs",
        sa.Column("rules_metadata", sa.JSON(), nullable=True),
    )
    op.add_column(
        "programs",
        sa.Column(
            "verification_status",
            sa.String(30),
            nullable=False,
            server_default="verified",
        ),
    )
    op.add_column(
        "programs",
        sa.Column(
            "created_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "programs",
        sa.Column(
            "verified_by_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "programs",
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_programs_normalized_website_url",
        "programs",
        ["normalized_website_url"],
    )
    op.create_index(
        "ix_programs_verification_status",
        "programs",
        ["verification_status"],
    )
    op.create_index(
        "ix_programs_created_by_id",
        "programs",
        ["created_by_id"],
    )

    op.create_table(
        "user_program_enrollments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "program_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("programs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "is_confirmed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("user_id", "program_id", name="uq_user_program_enrollment"),
    )
    op.create_index(
        "ix_user_program_enrollments_user_id",
        "user_program_enrollments",
        ["user_id"],
    )
    op.create_index(
        "ix_user_program_enrollments_program_id",
        "user_program_enrollments",
        ["program_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_user_program_enrollments_program_id", table_name="user_program_enrollments")
    op.drop_index("ix_user_program_enrollments_user_id", table_name="user_program_enrollments")
    op.drop_table("user_program_enrollments")

    op.drop_index("ix_programs_created_by_id", table_name="programs")
    op.drop_index("ix_programs_verification_status", table_name="programs")
    op.drop_index("ix_programs_normalized_website_url", table_name="programs")
    op.drop_column("programs", "verified_at")
    op.drop_column("programs", "verified_by_id")
    op.drop_column("programs", "created_by_id")
    op.drop_column("programs", "verification_status")
    op.drop_column("programs", "rules_metadata")
    op.drop_column("programs", "official_leaderboard_url")
    op.drop_column("programs", "rules_url")
    op.drop_column("programs", "normalized_website_url")
