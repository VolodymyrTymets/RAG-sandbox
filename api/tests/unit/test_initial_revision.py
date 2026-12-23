"""The 0001_init revision as SQL, rendered offline (`alembic upgrade head --sql`). No database.

The names are compared with what `Base.metadata` declares, so a model change without a revision shows here even
on a machine with no Postgres. The live comparison (`alembic check`) is tests/integration/db/test_db_migrations.py.
"""

import importlib
import io
import re
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Table

from app.config import get_settings
from app.core.db import Base
from app.models import AccountRoleType, FileType

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
REVISION_FILE = REPO_ROOT / "migrations" / "versions" / "0001_init.py"
# WHY: RAG-2.2 second revision. These tables belong to 0002_documents_chunks, which has its own test
# (test_revision_documents_chunks.py); 0001_init is compared with the models of RAG-2.1.
# WHY: RAG-2.3 third revision. The chat tables belong to 0003_chat (test_revision_chat.py).
LATER_TABLES = {
    "documents",
    "chunks",
    "chat_sessions",
    "chat_messages",
    "chat_message_sources",
    "chunk_children",  # WHY: RAG-6.8 fifth revision
    "chunk_contexts",  # WHY: RAG-6.9 sixth revision
}


@pytest.fixture(autouse=True)
def offline_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # `.invalid` never resolves, so a connection attempt would fail the test.
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://nobody@offline.invalid/none"
    )
    get_settings.cache_clear()


def render(*, upgrade: bool) -> str:
    output = io.StringIO()
    config = Config(str(ALEMBIC_INI), output_buffer=output)
    if upgrade:
        command.upgrade(config, "0001_init", sql=True)
    else:
        command.downgrade(config, "0001_init:base", sql=True)
    return output.getvalue()


def names(pattern: str, sql: str) -> set[str]:
    return set(re.findall(pattern, sql))


def models() -> dict[str, Table]:
    importlib.import_module("app.models")
    return {
        name: table
        for name, table in Base.metadata.tables.items()
        if name not in LATER_TABLES  # WHY: RAG-2.2 second revision
    }


def test_the_initial_revision_is_the_root_of_the_history() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    assert script.get_bases() == ["0001_init"]
    assert script.get_heads() == ["0006_chunk_contexts"]  # WHY: RAG-6.9 sixth revision
    revision = script.get_revision("0001_init")
    assert revision is not None
    assert revision.down_revision is None


def test_the_docstring_carries_the_rollback_note() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    revision = script.get_revision("0001_init")
    assert revision is not None

    docstring = revision.module.__doc__

    assert docstring is not None
    assert "Rollback" in docstring
    assert "vector" in docstring


def test_the_revision_is_frozen_and_imports_nothing_from_the_app() -> None:
    source = REVISION_FILE.read_text()

    assert re.search(r"^\s*(from|import)\s+app\b", source, re.MULTILINE) is None


def test_upgrade_creates_exactly_the_tables_of_the_models() -> None:
    assert names(r'CREATE TABLE "([^"]+)"', render(upgrade=True)) == set(models())


def test_upgrade_creates_exactly_the_columns_of_the_models() -> None:
    created: dict[str, set[str]] = {}
    for table, body in re.findall(
        r'CREATE TABLE "([^"]+)" \((.*?)\n\)', render(upgrade=True), re.DOTALL
    ):
        lines = (line.strip() for line in body.split("\n"))
        created[table] = {
            line.split()[0].strip('"')
            for line in lines
            if line and not line.startswith("CONSTRAINT")
        }

    assert created == {
        name: {column.name for column in table.columns}
        for name, table in models().items()
    }


def test_upgrade_creates_exactly_the_primary_keys_of_the_models() -> None:
    assert names(r'CONSTRAINT "([^"]+)" PRIMARY KEY', render(upgrade=True)) == {
        f"{table}_pkey" for table in models()
    }


def test_upgrade_creates_exactly_the_indexes_of_the_models() -> None:
    expected = {
        str(index.name) for table in models().values() for index in table.indexes
    }

    assert (
        names(r'CREATE (?:UNIQUE )?INDEX "([^"]+)"', render(upgrade=True)) == expected
    )


def test_upgrade_creates_exactly_the_unique_indexes_of_the_models() -> None:
    expected = {
        str(index.name)
        for table in models().values()
        for index in table.indexes
        if index.unique
    }

    assert names(r'CREATE UNIQUE INDEX "([^"]+)"', render(upgrade=True)) == expected


def test_upgrade_creates_exactly_the_foreign_keys_of_the_models() -> None:
    expected = {
        str(fk.name)
        for table in models().values()
        for fk in table.foreign_key_constraints
    }

    assert names(r'CONSTRAINT "([^"]+)" FOREIGN KEY', render(upgrade=True)) == expected


def test_upgrade_creates_the_two_enum_types_with_the_labels_of_the_python_enums() -> (
    None
):
    created = dict(
        re.findall(r'CREATE TYPE "([^"]+)" AS ENUM \(([^)]*)\)', render(upgrade=True))
    )

    def labels(members: Sequence[StrEnum]) -> str:
        return ", ".join(f"'{member.value}'" for member in members)

    assert created == {
        "AccountRoleType": labels(list(AccountRoleType)),
        "FileType": labels(list(FileType)),
    }


def test_upgrade_installs_vector_before_the_types_and_the_types_before_the_tables() -> (
    None
):
    sql = render(upgrade=True)

    extension = sql.index("CREATE EXTENSION IF NOT EXISTS vector")
    first_type = sql.index("CREATE TYPE")
    # Quoted: alembic's own, unquoted, `CREATE TABLE alembic_version` comes first in the output.
    first_table = sql.index('CREATE TABLE "')
    assert extension < first_type < first_table


def test_downgrade_drops_every_table_and_both_types_and_leaves_vector() -> None:
    sql = render(upgrade=False)

    assert names(r'DROP TABLE "([^"]+)"', sql) == set(models())
    assert names(r'DROP TYPE "([^"]+)"', sql) == {"AccountRoleType", "FileType"}
    assert "DROP EXTENSION" not in sql
