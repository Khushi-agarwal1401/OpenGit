"""GitHub webhook delivery tracking model."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.base import Base
from app.db.types import json_type


class GithubWebhookDelivery(Base):
    """
    Records every webhook delivery received from GitHub.
    github_delivery_id is UNIQUE to prevent processing duplicates.
    """
    __tablename__ = "github_webhook_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # X-GitHub-Delivery header value — globally unique per GitHub delivery
    github_delivery_id: Mapped[str] = mapped_column(
        String(100), unique=True, nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("repositories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    payload: Mapped[dict | None] = mapped_column(json_type(), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    repository: Mapped["Repository | None"] = relationship(  # noqa: F821
        "Repository", back_populates="webhook_deliveries"
    )

    def __repr__(self) -> str:
        return f"<WebhookDelivery event={self.event_type} id={self.github_delivery_id}>"
