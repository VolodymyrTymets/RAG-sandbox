"""The SeedHistory table. No database."""

import importlib
from typing import Any

from sqlalchemy import Column, Table
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.schema import DefaultClause

from app.core.db import Base

POSTGRES = create_async_engine("postgresql+asyncpg://").dialect


def server_default(column: Column[Any]) -> str | None:
    default = column.server_default
    if default is None:
        return None
    assert isinstance(default, DefaultClause), f"{column.name}: unexpected {default!r}"
    return str(default.arg)


def seed_history() -> Table:
    importlib.import_module("app.models")
    return Base.metadata.tables["SeedHistory"]


def test_seed_history_has_the_columns_types_nullability_and_defaults() -> None:
    actual = {
        column.name: (
            column.type.compile(dialect=POSTGRES),
            column.nullable,
            server_default(column),
        )
        for column in seed_history().columns
    }

    assert actual == {
        "id": ("TEXT", False, None),
        "name": ("TEXT", False, None),
        "successful": ("BOOLEAN", False, "false"),
        "result": ("TEXT", True, None),
        "createdAt": ("TIMESTAMP(3) WITHOUT TIME ZONE", False, "CURRENT_TIMESTAMP"),
    }


def test_seed_history_name_is_a_unique_index_and_the_primary_key_is_id() -> None:
    (index,) = seed_history().indexes

    assert (index.name, [c.name for c in index.columns], bool(index.unique)) == (
        "SeedHistory_name_key",
        ["name"],
        True,
    )
    assert [c.name for c in seed_history().primary_key.columns] == ["id"]


def test_seed_history_has_no_soft_delete_column() -> None:
    assert "deleted" not in seed_history().c
