"""The 0005_chunk_children revision as SQL, rendered offline (`alembic upgrade 0004_chunks_fts:0005_chunk_children --sql`).

No database. The live comparison with the model (`alembic check`) is in tests/integration/db/test_db_migrations.py. Same method as
test_revision_chunks_fts.py.
"""

import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import get_settings

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALEMBIC_INI = REPO_ROOT / "alembic.ini"
REVISION_FILE = REPO_ROOT / "migrations" / "versions" / "0005_chunk_children.py"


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
        command.upgrade(config, "0004_chunks_fts:0005_chunk_children", sql=True)
    else:
        command.downgrade(config, "0005_chunk_children:0004_chunks_fts", sql=True)
    return output.getvalue()


def test_the_revision_follows_the_full_text_one() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))

    revision = script.get_revision("0005_chunk_children")

    assert revision is not None
    assert revision.down_revision == "0004_chunks_fts"
    assert script.get_heads() == ["0006_chunk_contexts"]  # WHY: RAG-6.9 sixth revision


def test_the_revision_is_frozen_and_imports_nothing_from_the_app() -> None:
    source = REVISION_FILE.read_text()

    assert re.search(r"^\s*(from|import)\s+app\b", source, re.MULTILINE) is None


def test_upgrade_creates_one_table_and_leaves_chunks_alone() -> None:
    sql = render(upgrade=True)

    assert re.findall(r"CREATE TABLE (\w+)", sql) == ["chunk_children"]
    assert "ALTER TABLE chunks" not in sql
    assert re.findall(r"CREATE INDEX (\w+)", sql) == ["chunk_children_parent_id_idx"]
    assert "REFERENCES chunks (id) ON DELETE RESTRICT" in sql


def test_downgrade_drops_the_table_and_nothing_else() -> None:
    sql = render(upgrade=False)

    assert re.findall(r"DROP TABLE (\w+)", sql) == ["chunk_children"]
    assert "ALTER TABLE" not in sql
