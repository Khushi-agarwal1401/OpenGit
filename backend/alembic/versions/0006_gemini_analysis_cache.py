"""Add issue_content_hash and token_usage columns to ai_issue_analyses."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ai_issue_analyses",
        sa.Column("issue_content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "ai_issue_analyses",
        sa.Column("token_usage", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ai_issue_analyses", "token_usage")
    op.drop_column("ai_issue_analyses", "issue_content_hash")
