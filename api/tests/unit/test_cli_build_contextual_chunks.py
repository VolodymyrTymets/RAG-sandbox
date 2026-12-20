"""`python -m app.cli --build-contextual-chunks` (RAG-6.9): the exit status and the one line it prints. The building is tested on a database."""

import pytest
from utils.documents import FakeEmbeddings

from app.cli import build_contextual_chunks, main
from app.services.embedding.contextual_chunks import (
    ContextBuildError,
    ContextSummary,
    ContextualChunkBuilder,
)

VECTOR = [1.0]


@pytest.fixture(autouse=True)
def database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # `configure_logging` replaces the root logger's handlers, which would outlive this test's captured stderr.
    monkeypatch.setattr(
        build_contextual_chunks, "configure_logging", lambda _level: None
    )
    # `.invalid` never resolves; the build itself is replaced, so nothing connects.
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://nobody@offline.invalid/none"
    )


def build() -> int:
    return main(
        ["--build-contextual-chunks"],
        embeddings_factory=lambda _settings: FakeEmbeddings(VECTOR),
    )


def test_it_prints_what_it_built_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def built(_self: ContextualChunkBuilder) -> ContextSummary:
        return ContextSummary(chunks=5, written=3, not_located=1)

    monkeypatch.setattr(ContextualChunkBuilder, "build", built)

    status = build()

    assert status == 0
    assert (
        "built 5 contextual chunks: 3 contexts written by the model, 2 from the cache, 1 chunks not located"
        in capsys.readouterr().out
    )


def test_a_file_that_cannot_be_built_is_one_line_and_status_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def failed(_self: ContextualChunkBuilder) -> ContextSummary:
        raise ContextBuildError("a.md: the model answered with no context twice")

    monkeypatch.setattr(ContextualChunkBuilder, "build", failed)

    status = build()

    assert status == 1
    assert capsys.readouterr().err == "a.md: the model answered with no context twice\n"


def test_a_cloud_tracing_variable_stops_it_before_anything(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    status = build()

    assert status == 1
    assert "LANGSMITH_TRACING" in capsys.readouterr().err
