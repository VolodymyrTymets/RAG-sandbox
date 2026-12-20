"""The 0004_chunks_fts revision as SQL, rendered offline (`alembic upgrade 0003_chat:0004_chunks_fts --sql`).

No database. The names are compared with what the RAG-6.1 model declares; the live comparison (`alembic check`) is in
tests/integration/db/test_db_migrations.py. Same method as test_revision_chat.py.
"""

import importlib
import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Computed, Index, Table

from app.config import get_settings
from app.core.db import Base
from app.services.retrievals.hybrid_search.hybrid import TEXT_SEARCH_CONFIG

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
REVISION_FILE = REPO_ROOT / "migrations" / "versions" / "0004_chunks_fts.py"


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
        command.upgrade(config, "0003_chat:0004_chunks_fts", sql=True)
    else:
        command.downgrade(config, "0004_chunks_fts:0003_chat", sql=True)
    return output.getvalue()


def chunks_table() -> Table:
    importlib.import_module("app.models")
    return Base.metadata.tables["chunks"]


def test_the_revision_follows_the_chat_one() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    revision = script.get_revision("0004_chunks_fts")

    assert revision is not None
    assert revision.down_revision == "0003_chat"
    # WHY: RAG-6.8 adds revision 0005; the head is asserted in test_revision_chunk_children.py.


def test_the_docstring_carries_the_rollback_note() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    revision = script.get_revision("0004_chunks_fts")
    assert revision is not None

    assert revision.module.__doc__ is not None
    assert "Rollback" in revision.module.__doc__


def test_the_revision_is_frozen_and_imports_nothing_from_the_app() -> None:
    source = REVISION_FILE.read_text()

    assert re.search(r"^\s*(from|import)\s+app\b", source, re.MULTILINE) is None


def test_upgrade_adds_one_stored_generated_tsvector_column_and_nothing_else_to_chunks() -> (
    None
):
    sql = render(upgrade=True)

    assert re.findall(r"ALTER TABLE chunks ADD COLUMN (\w+)", sql) == ["content_tsv"]
    assert (
        "content_tsv TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED NOT NULL"
        in sql
    )
    assert "CREATE TABLE" not in sql


def test_upgrade_creates_a_gin_index_with_the_name_the_model_declares() -> None:
    sql = render(upgrade=True)
    model_indexes = {
        str(index.name): index
        for index in chunks_table().indexes
        if isinstance(index, Index)
    }

    assert "chunks_content_tsv_idx" in model_indexes
    assert (
        model_indexes["chunks_content_tsv_idx"].dialect_options["postgresql"]["using"]
        == "gin"
    )
    assert re.findall(
        r"CREATE INDEX (\w+) ON chunks USING gin \(content_tsv\)", sql
    ) == ["chunks_content_tsv_idx"]


def test_the_question_is_read_with_the_text_search_configuration_of_the_column() -> (
    None
):
    # A column changed to another configuration while the service keeps stemming with `english` would lose matches silently.
    column = chunks_table().c["content_tsv"]

    assert isinstance(column.computed, Computed)
    assert (
        str(column.computed.sqltext) == f"to_tsvector('{TEXT_SEARCH_CONFIG}', content)"
    )


def test_the_model_generates_the_same_expression_as_the_revision() -> None:
    column = chunks_table().c["content_tsv"]

    assert isinstance(column.computed, Computed)
    assert str(column.computed.sqltext) == "to_tsvector('english', content)"
    assert column.computed.persisted is True


def test_downgrade_drops_the_index_and_the_column_and_nothing_else() -> None:
    sql = render(upgrade=False)

    assert re.findall(r"DROP INDEX (\w+)", sql) == ["chunks_content_tsv_idx"]
    assert re.findall(r"ALTER TABLE chunks DROP COLUMN (\w+)", sql) == ["content_tsv"]
    assert "DROP TABLE" not in sql
    assert "DROP EXTENSION" not in sql
