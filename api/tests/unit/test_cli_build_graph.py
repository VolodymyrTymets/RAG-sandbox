"""`python -m app.cli --build-graph` (RAG-6.11): the exit status and the lines it prints. The building is tested on a database."""

import pytest

from app.cli import build_graph, main
from app.config import Settings
from app.core.graph_db import GraphUnavailableError
from app.services.embedding.document_store import StoreUnavailableError
from app.services.embedding.entity_extractor import EntityExtractionUnavailable
from app.services.embedding.graph_builder import (
    GraphBuilder,
    GraphBuildError,
    GraphSummary,
)


@pytest.fixture(autouse=True)
def settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # `configure_logging` replaces the root logger's handlers, which would outlive this test's captured stderr.
    monkeypatch.setattr(build_graph, "configure_logging", lambda _level: None)
    # `.invalid` never resolves and the driver connects lazily; the build itself is replaced, so nothing connects.
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://nobody@offline.invalid/none"
    )
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_PASSWORD", "test-graph-login")


def test_it_prints_what_it_built_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def built(_self: GraphBuilder) -> GraphSummary:
        return GraphSummary(chunks=5, extracted=3, failed=1, removed=2)

    monkeypatch.setattr(GraphBuilder, "build", built)

    status = main(["--build-graph"])

    assert status == 0
    assert (
        capsys.readouterr().out
        == "graph: 5 chunks written, 3 extracted by the model, 1 failed and left out, 2 dead chunks removed\n"
    )


def test_chunks_left_out_in_this_run_are_named_and_the_status_is_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def built(_self: GraphBuilder) -> GraphSummary:
        return GraphSummary(
            chunks=5,
            extracted=4,
            failed=1,
            removed=0,
            newly_failed=("guards.md, chunk 3",),
        )

    monkeypatch.setattr(GraphBuilder, "build", built)

    status = main(["--build-graph", "--skip-failed"])

    captured = capsys.readouterr()
    assert status == 1
    assert "1 failed and left out" in captured.out
    assert captured.err == "left out as failed in this run:\n  guards.md, chunk 3\n"


@pytest.mark.parametrize(
    ("error", "line"),
    [
        (
            GraphBuildError("a.md, chunk 3: rerun with --skip-failed"),
            "a.md, chunk 3: rerun with --skip-failed",
        ),
        (
            GraphUnavailableError("ServiceUnavailable"),
            "Neo4j does not answer (NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD)",
        ),
        (
            EntityExtractionUnavailable(),
            "Ollama does not answer (OLLAMA_LLM, OLLAMA_LLM_MODEL)",
        ),
        (
            StoreUnavailableError(OSError("secret detail")),
            "the database does not answer (DATABASE_URL)",
        ),
    ],
    ids=["build", "neo4j", "ollama", "postgres"],
)
def test_a_failure_is_one_line_naming_the_setting_and_status_one(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
    line: str,
) -> None:
    async def failed(_self: GraphBuilder) -> GraphSummary:
        raise error

    monkeypatch.setattr(GraphBuilder, "build", failed)

    status = main(["--build-graph"])

    assert status == 1
    assert capsys.readouterr().err == f"{line}\n"


def test_no_neo4j_setting_is_one_line_and_status_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NEO4J_URI")

    status = main(["--build-graph"])

    assert status == 1
    assert capsys.readouterr().err == "NEO4J_URI and NEO4J_PASSWORD are not set\n"


def test_a_cloud_tracing_variable_stops_it_before_anything(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    status = main(["--build-graph"])

    assert status == 1
    assert "LANGSMITH_TRACING" in capsys.readouterr().err


@pytest.mark.parametrize("flag", ["--skip-failed", "--retry-failed"])
def test_the_failed_chunk_flags_only_go_with_the_build(
    flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["--build-child-chunks", flag])

    assert "only go with --build-graph" in capsys.readouterr().err


def test_the_flags_reach_the_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[bool, bool]] = []

    async def run(_settings: Settings, *, skip_failed: bool, retry_failed: bool) -> int:
        seen.append((skip_failed, retry_failed))
        return 0

    monkeypatch.setattr(build_graph, "run_build", run)

    main(["--build-graph", "--skip-failed", "--retry-failed"])

    assert seen == [(True, True)]
