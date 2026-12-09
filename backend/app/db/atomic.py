"""Small database helpers used by the concurrency-sensitive ingestion paths."""
import uuid
from typing import Any, Sequence

from sqlalchemy import Table, insert
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


def insert_ignore_returning(
    model: Any,
    values: dict,
    conflict_columns: Sequence[str],
    dialect_name: str,
):
    """Build an INSERT ... ON CONFLICT DO NOTHING ... RETURNING id statement.

    PostgreSQL is the production database. SQLite is supported so the test
    suite can exercise the same atomic behavior without a live server.

    The returned statement is meant to be executed with an AsyncSession. It
    returns the new row id, or no row when a conflicting row already existed.
    """
    table = model.__table__ if hasattr(model, "__table__") else model
    if not isinstance(table, Table):
        raise TypeError("model must be a mapped class or Table")

    values = dict(values)
    if "id" not in values:
        values["id"] = uuid.uuid4()

    if dialect_name == "sqlite":
        stmt = sqlite_insert(table).values(**values)
        return stmt.on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        ).returning(table.c.id)
    if dialect_name == "postgresql":
        stmt = postgresql_insert(table).values(**values)
        return stmt.on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        ).returning(table.c.id)

    # This fallback is only for unusual local databases. It is not atomic;
    # production is validated to use PostgreSQL.
    return insert(table).values(**values).returning(table.c.id)
