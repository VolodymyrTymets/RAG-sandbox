"""The 0002_documents_chunks revision as SQL, rendered offline (`alembic upgrade 0001_init:0002_documents_chunks --sql`).

No database. The names are compared with what the RAG-2.2 models declare; the live comparison (`alembic check`) is in
tests/integration/db/test_db_migrations.py. Same method as test_initial_revision.py.
"""

import importlib
import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Table

from app.config import get_settings
from app.core.db import Base

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
REVISION_FILE = REPO_ROOT / "migrations" / "versions" / "0002_documents_chunks.py"
NEW_TABLES = {"documents", "chunks"}
# WHY: RAG-6.1 fourth revision. This column and its index belong to 0004_chunks_fts, which has its own test
# (test_revision_chunks_fts.py); 0002_documents_chunks is compared with the models of RAG-2.2 without them.
LATER_COLUMNS = {"content_tsv"}
LATER_INDEXES = {"chunks_content_tsv_idx"}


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
        command.upgrade(config, "0001_init:0002_documents_chunks", sql=True)
    else:
        command.downgrade(config, "0002_documents_chunks:0001_init", sql=True)
    return output.getvalue()


def new_models() -> dict[str, Table]:
    importlib.import_module("app.models")
    return {
        name: table
        for name, table in Base.metadata.tables.items()
        if name in NEW_TABLES
    }


def names(pattern: str, sql: str) -> set[str]:
    return set(re.findall(pattern, sql))


def test_the_revision_follows_the_initial_one_and_is_the_head() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    revision = script.get_revision("0002_documents_chunks")

    assert revision is not None
    assert revision.down_revision == "0001_init"
    assert script.get_heads() == ["0006_chunk_contexts"]  # WHY: RAG-6.9 sixth revision


def test_the_docstring_carries_the_rollback_note() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    revision = script.get_revision("0002_documents_chunks")
    assert revision is not None

    assert revision.module.__doc__ is not None
    assert "Rollback" in revision.module.__doc__


def test_the_revision_is_frozen_and_imports_nothing_from_the_app() -> None:
    source = REVISION_FILE.read_text()

    assert re.search(r"^\s*(from|import)\s+app\b", source, re.MULTILINE) is None


def test_upgrade_creates_exactly_the_two_new_tables() -> None:
    assert names(r"CREATE TABLE (\w+)", render(upgrade=True)) == NEW_TABLES


def test_upgrade_creates_exactly_the_columns_of_the_new_models() -> None:
    created: dict[str, set[str]] = {}
    for table, body in re.findall(
        r"CREATE TABLE (\w+) \((.*?)\n\)", render(upgrade=True), re.DOTALL
    ):
        lines = (line.strip() for line in body.split("\n"))
        created[table] = {
            line.split()[0]
            for line in lines
            if line and not line.startswith("CONSTRAINT")
        }

    assert created == {
        name: {
            column.name for column in table.columns if column.name not in LATER_COLUMNS
        }
        for name, table in new_models().items()
    }


def test_upgrade_creates_the_primary_keys_indexes_and_foreign_keys_of_the_new_models() -> (
    None
):
    sql = render(upgrade=True)
    tables = new_models().values()

    assert names(r"CONSTRAINT (\w+) PRIMARY KEY", sql) == {
        f"{table.name}_pkey" for table in tables
    }
    assert names(r"CREATE (?:UNIQUE )?INDEX (\w+)", sql) == {
        str(index.name)
        for table in tables
        for index in table.indexes
        if index.name not in LATER_INDEXES
    }
    assert names(r"CONSTRAINT (\w+) FOREIGN KEY", sql) == {
        str(key.name) for table in tables for key in table.foreign_key_constraints
    }


def test_upgrade_creates_an_embedding_as_long_as_the_model_and_a_cosine_hnsw_index() -> (
    None
):
    sql = render(upgrade=True)
    column = new_models()["chunks"].c["embedding"]

    # The revision is frozen at 1024; the model follows VECTOR_DIMENSION, whose default is 1024.
    assert isinstance(column.type, VECTOR)
    assert column.type.dim == 1024
    assert "embedding VECTOR(1024) NOT NULL" in sql
    assert re.search(
        r"CREATE INDEX chunks_embedding_idx ON chunks USING hnsw \(embedding vector_cosine_ops\) "
        r"WITH \(m = 16, ef_construction = 64\)",
        sql,
    )


def test_downgrade_drops_the_two_tables_and_nothing_else() -> None:
    sql = render(upgrade=False)

    assert names(r"DROP TABLE (\w+)", sql) == NEW_TABLES
    assert "DROP TYPE" not in sql
    assert "DROP EXTENSION" not in sql
