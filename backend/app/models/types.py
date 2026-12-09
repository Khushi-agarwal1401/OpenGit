"""
Portable column types.

Production runs on PostgreSQL and uses native JSONB and ARRAY types.
The automated test-suite runs on SQLite for speed, so these types degrade
gracefully to JSON on dialects that do not support the PostgreSQL native
types. This keeps the production schema identical while allowing fast,
database-free unit tests.
"""
from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.types import TypeDecorator


# JSONB on PostgreSQL, plain JSON everywhere else (e.g. SQLite for tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


class StringArray(TypeDecorator):
    """ARRAY(String) on PostgreSQL, JSON list on other dialects."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):  # type: ignore[override]
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(String))
        return dialect.type_descriptor(JSON)


class DictType(TypeDecorator):
    """JSONB dict on PostgreSQL, plain JSON elsewhere."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):  # type: ignore[override]
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON)


__all__ = ["JSONType", "StringArray", "DictType"]
