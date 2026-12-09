"""Dialect-portable column types.

Production uses PostgreSQL JSONB and ARRAY. SQLite is used by the test suite,
so those columns fall back to JSON there. This keeps the models identical while
allowing fast in-memory tests without weakening the production schema.
"""
from sqlalchemy import JSON, String
from sqlalchemy.dialects.postgresql import ARRAY, JSONB


def json_type():
    return JSON().with_variant(JSONB(), "postgresql")


def string_array_type():
    return JSON().with_variant(ARRAY(String()), "postgresql")
