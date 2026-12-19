"""`python -m app.cli --build-child-chunks` (RAG-6.8): the exit status and the one line it prints. The building is tested on a database."""

import pytest
from utils.documents import FakeEmbeddings

from app.cli import build_child_chunks, main
from app.services.embedding.child_chunks import BuildSummary, ChildChunkBuilder
from app.services.embedding.document_store import StoreUnavailableError

VECTOR = [1.0]


@pytest.fixture(autouse=True)
def database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # `configure_logging` replaces the root logger's handlers, which would outlive this test's captured stderr.
    monkeypatch.setattr(build_child_chunks, "configure_logging", lambda _level: None)
    # `.invalid` never resolves; the build itself is replaced, so nothing connects.
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://nobody@offline.invalid/none"
    )


def build() -> int:
    return main(
        ["--build-child-chunks"],
        embeddings_factory=lambda _settings: FakeEmbeddings(VECTOR),
    )


def test_it_prints_what_it_built_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def built(_self: ChildChunkBuilder) -> BuildSummary:
        return BuildSummary(parents=2, children=7)

    monkeypatch.setattr(ChildChunkBuilder, "build", built)

    status = build()

    assert status == 0
    assert "built 7 child chunks for 2 chunks\n" in capsys.readouterr().out


def test_a_database_that_is_down_is_one_line_and_status_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def down(_self: ChildChunkBuilder) -> BuildSummary:
        raise StoreUnavailableError(ConnectionError())

    monkeypatch.setattr(ChildChunkBuilder, "build", down)

    status = build()

    assert status == 1
    assert capsys.readouterr().err.startswith("cannot reach the database")


def test_without_a_database_url_it_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "")

    status = build()

    assert status == 1
    assert capsys.readouterr().err == "DATABASE_URL is not set\n"
