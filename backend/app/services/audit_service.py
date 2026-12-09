"""Append-only audit helpers for sensitive administrative actions."""
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog


def _jsonable(value: dict[str, Any] | None) -> dict | None:
    if value is None:
        return None
    result: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, uuid.UUID):
            result[key] = str(item)
        elif hasattr(item, "isoformat"):
            result[key] = item.isoformat()
        else:
            result[key] = item
    return result


async def record_audit(
    db: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    before_state: dict | None = None,
    after_state: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before_state=_jsonable(before_state),
        after_state=_jsonable(after_state),
        ip_address=ip_address,
    )
    db.add(entry)
    await db.flush()
    return entry
