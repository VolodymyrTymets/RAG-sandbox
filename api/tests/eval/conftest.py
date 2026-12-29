"""What the two eval modules share: the settings, the reviewed dataset, one ingested database for the whole run, and the retrieval service built from the settings. Tasks: RAG-5.3, RAG-5.4.a, RAG-6.2.a (ADR-129, ADR-131, ADR-136).

The fixtures are session-scoped, so a run of both modules ingests the corpus once (minutes). They are sync on purpose: an async
fixture of a wider scope would run on another loop than the tests.
"""

import asyncio
import hashlib
import os
import sys
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlparse

import pytest
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.db import create_database, database_url_for, drop_database, new_database_name
from utils.eval.graph import EvalGraph
from utils.eval.ingestion import ingest_corpus
from utils.eval.preflight import RerankPreflight
from utils.eval.progress import Progress
from utils.eval.score_sheet import ScoreSheet, current_commit
from utils.neo4j import GraphTarget

from app.cli.build_child_chunks import run_build
from app.cli.build_contextual_chunks import run_build as run_context_build
from app.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.graph_db import create_graph_driver
from app.core.llm import create_embeddings, forbid_cloud_tracing
from app.core.rerank import Reranker, create_reranker
from app.schemas.eval.golden_dataset import GoldenDataset
from app.schemas.eval.multi_turn_dataset import MultiTurnDataset
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.golden_dataset_file import (
    GOLDEN_DATASET_PATH,
    GoldenDatasetFile,
)
from app.services.eval.multi_turn_dataset_file import MultiTurnDatasetFile
from app.services.eval.passage_picker import PassagePicker
from app.services.eval.score_history_file import ScoreHistoryFile
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.hyde.passage import HypotheticalPassage
from app.services.retrievals.multi_query.query_expander import QueryExpander
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter
from app.services.retrievals.self_query.extractor import SectionExtractor
from app.services.retrievals.service import RetrievalService

# api/, where the `.env` of the app lives.
API_ROOT = Path(__file__).resolve().parents[2]


class AppSettings(Settings):
    # The same settings as the app, with the `.env` named by an absolute path: the working directory is not api/ in a test body.
    model_config = SettingsConfigDict(
        env_file=API_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )


# The ingestion says how far it is about every tenth of the corpus: minutes of silence look like a hang.
PROGRESS_STEPS = 10


@pytest.fixture(scope="session")
def progress(request: pytest.FixtureRequest) -> Progress:
    """Phases written to the terminal while the run goes on.

    pytest captures what a fixture writes and shows it only after a failure, so a passing or running test would be silent: each
    line is written with the capture suspended, as `capsys.disabled()` does for a test.
    """
    capture = request.config.pluginmanager.getplugin("capturemanager")

    def write(line: str) -> None:
        with capture.global_and_fixture_disabled():
            sys.stderr.write(line)
            sys.stderr.flush()

    return Progress(write)


@pytest.fixture(scope="session")
def eval_settings(progress: Progress) -> Settings:
    """The settings the app runs with: `api/.env` by absolute path, and the process environment over it.

    Built once per session, before the autouse `isolated_settings_env` of `tests/conftest.py` empties the environment and changes
    into a temporary directory for each test body. A `Settings()` made inside a test would not see `api/.env` or a variable given
    on the command line, and a score measured under other settings than the app's would look fine and mean nothing (P2).
    """
    # Before any LangChain client exists: the embedding model is handed the text of the whole corpus (rule P1).
    forbid_cloud_tracing(os.environ)
    settings = AppSettings()
    progress.phase(
        f"settings: chunk {settings.chunk_size}/{settings.chunk_overlap}, embeddings {settings.ollama_emb_model} at {urlparse(settings.ollama_emb).netloc}"
    )
    return settings


@pytest.fixture(scope="session")
def golden_dataset(eval_settings: Settings, progress: Progress) -> GoldenDataset:
    """The dataset, checked before any embedding is paid for: a run is comparable only on the reviewed dataset and the corpus it was drafted on (P2)."""
    dataset = GoldenDatasetFile.load()
    assert dataset.meta.reviewed is True, "the golden dataset is not reviewed (5.2)"
    assert (
        PassagePicker.corpus_digest(eval_settings.corpus_dir)
        == dataset.meta.corpus_digest
    ), (
        "the corpus folder is not the one the dataset was drafted on: run ./fetch-corpus.sh, or draft and review a new dataset"
    )
    progress.phase(
        f"dataset: {len(dataset.cases)} cases, reviewed, corpus digest matches"
    )
    return dataset


@pytest.fixture(scope="session")
def multi_turn_dataset(eval_settings: Settings, progress: Progress) -> MultiTurnDataset:
    """The multi-turn set (RAG-6.4.a), checked as the golden dataset is: read by a person, and drafted on this corpus (P2, ADR-140).

    Only `test_eval_multi_turn.py` asks for it, and it lists it before every fixture that ingests, so an unread set stops the run
    before the minutes of embedding.
    """
    dataset = MultiTurnDatasetFile.load()
    assert dataset.meta.reviewed is True, (
        "the multi-turn dataset is not reviewed: read `python -m app.cli --review-multi-turn-dataset` and set reviewed to true (RAG-6.4.a)"
    )
    assert (
        PassagePicker.corpus_digest(eval_settings.corpus_dir)
        == dataset.meta.corpus_digest
    ), "the corpus folder is not the one the multi-turn dataset was written on"
    progress.phase(
        f"multi-turn dataset: {len(dataset.cases)} cases, reviewed, corpus digest matches"
    )
    return dataset


async def connect(settings: Settings) -> str:
    """Opens a connection to the database of `settings` and returns what to say about it: name and address, never the password."""
    engine = create_engine(settings)
    assert engine is not None
    try:
        async with engine.connect() as connection:
            await connection.execute(text("select 1"))
        return f"{engine.url.database} on {engine.url.host}:{engine.url.port}"
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def eval_database_url(database_url: str, template_database: str) -> Iterator[str]:
    """A database of the eval run's own, a copy of the migrated template: one for both eval modules, so the corpus is ingested once."""
    name = new_database_name("eval")
    create_database(database_url, name, template=template_database)
    try:
        yield database_url_for(database_url, name)
    finally:
        drop_database(database_url, name)


@pytest.fixture(scope="session")
def rerank_model(eval_settings: Settings, progress: Progress) -> str | None:
    """The model file the reranker server runs, or None when reranking is off (RETRIEVAL_RERANK).

    Asked for by `ingested_settings`, so a missing or wrong reranker stops the run before the minutes of embedding (ADR-136). A sync fixture
    on purpose, like the ingestion: an async session fixture would run on another loop than the tests.
    """
    if not eval_settings.retrieval_rerank:
        return None
    name = asyncio.run(RerankPreflight.check(eval_settings.rerank_url))
    progress.phase(
        f"reranker: {name} at {urlparse(eval_settings.rerank_url).netloc}, pool of {eval_settings.retrieval_rerank_candidates}"
    )
    return name


@pytest.fixture(scope="session")
def ingested_settings(
    eval_settings: Settings,
    golden_dataset: GoldenDataset,
    eval_database_url: str,
    progress: Progress,
    rerank_model: str | None,
    request: pytest.FixtureRequest,
) -> Settings:
    """`eval_settings` pointing at a fresh database of the run's own, with every file of the corpus ingested.

    Never the `DATABASE_URL` of `api/.env`: that is the development database, with whatever it holds. It depends on `golden_dataset`,
    so an unreviewed dataset or another corpus fails before the minutes of embedding. A model or Postgres that is down fails here
    (an error, not a skip). A sync fixture on purpose: an async module fixture would run on another loop than the test.
    """
    settings = eval_settings.model_copy(update={"database_url": eval_database_url})
    if settings.retrieval_graph:
        # The run's own Neo4j, never the development graph of `api/.env`: the build deletes the nodes of chunks that are not live, so a run
        # pointed at the development volume could wipe it. Asked for only when the technique is on, so a baseline run needs no container.
        target: GraphTarget = request.getfixturevalue("graph_target")
        settings = settings.model_copy(
            update={
                "neo4j_uri": target.uri,
                "neo4j_user": target.user,
                "neo4j_password": SecretStr(target.password),
            }
        )
        assert settings.neo4j_uri == target.uri != eval_settings.neo4j_uri, (
            "the eval must not use the Neo4j of api/.env"
        )
        progress.phase("graph: a disposable Neo4j for this run")
    progress.phase(f"database: connected to {asyncio.run(connect(settings))}")
    total = len(CorpusPublisherService.list_corpus(settings.corpus_dir))
    step = max(1, total // PROGRESS_STEPS)
    progress.phase(f"ingestion: started, {total} files")

    def on_file(done: int, of: int) -> None:
        if done % step == 0 or done == of:
            progress.phase(f"ingestion: {done}/{of} files")

    summary = asyncio.run(ingest_corpus(settings, create_embeddings(settings), on_file))
    progress.phase(f"ingestion: done, {summary.chunks} chunks stored")
    if settings.retrieval_small_to_big:
        progress.phase("child chunks: building")
        status = asyncio.run(run_build(settings, create_embeddings(settings)))
        assert status == 0, "the child chunks could not be built"
        progress.phase("child chunks: built")
    if settings.retrieval_contextual:
        # From the cache only (ADR-146): an eval run never writes contexts itself, which would take hours and word them anew.
        progress.phase("contextual chunks: building from the context cache")
        status = asyncio.run(
            run_context_build(settings, create_embeddings(settings), cache_only=True)
        )
        assert status == 0, "the contextual chunks could not be built from the cache"
        progress.phase("contextual chunks: built")
    return settings


@pytest.fixture(scope="session")
def graph_build(ingested_settings: Settings, progress: Progress) -> int | None:
    """Builds the run's graph from the entity cache once, and returns how many chunks the extraction left out (None while RETRIEVAL_GRAPH is off).

    Asked for by `retrieval_service` (through `graph_rag`), so every eval module searches a built graph, and the count reaches the score
    entry. A chunk with no cache entry fails here, naming `--build-graph`; a `failed` marker is accepted and counted (ADR-149). A sync
    fixture on purpose, like the ingestion.
    """
    if not ingested_settings.retrieval_graph:
        return None
    progress.phase("graph: building from the entity cache")
    summary, live = asyncio.run(EvalGraph.build(ingested_settings))
    assert summary.chunks + summary.failed == live, (
        f"the graph holds {summary.chunks} chunks and {summary.failed} are marked failed, but {live} chunks are live"
    )
    progress.phase(
        f"graph: built, {summary.chunks} chunks, {summary.failed} left out as failed"
    )
    return summary.failed


@pytest.fixture
async def engine(
    ingested_settings: Settings, eval_database_url: str
) -> AsyncIterator[AsyncEngine]:
    """The engine of the search: the run's own database, never the development one of api/.env."""
    created = create_engine(ingested_settings)
    assert created is not None
    try:
        assert created.url.database == make_url(eval_database_url).database
        yield created
    finally:
        await created.dispose()


@pytest.fixture
async def reranker(ingested_settings: Settings) -> AsyncIterator[Reranker | None]:
    """The reranker client the settings ask for, closed after the test (None while RETRIEVAL_RERANK is off)."""
    client = create_reranker(ingested_settings)
    try:
        yield client
    finally:
        if client is not None:
            await client.aclose()


@pytest.fixture
def query_expander(ingested_settings: Settings) -> QueryExpander | None:
    """The expander the settings ask for (None while RETRIEVAL_MULTI_QUERY is off): the chat model at temperature 0 on the local Ollama (ADR-137)."""
    return QueryExpander.from_settings(ingested_settings)


@pytest.fixture
def hypothetical_passage(ingested_settings: Settings) -> HypotheticalPassage | None:
    """The passage generator the settings ask for (None while RETRIEVAL_HYDE is off), as the app builds it (ADR-142)."""
    return HypotheticalPassage.from_settings(ingested_settings)


@pytest.fixture
def section_extractor(ingested_settings: Settings) -> SectionExtractor | None:
    """The section extractor the settings ask for (None while RETRIEVAL_SELF_QUERY is off), as the app builds it (ADR-143)."""
    return SectionExtractor.from_settings(ingested_settings)


@pytest.fixture
async def graph_rag(
    ingested_settings: Settings, graph_build: int | None
) -> AsyncIterator[GraphRag | None]:
    """The graph leg the settings ask for (None while RETRIEVAL_GRAPH is off), over the graph `graph_build` made; its driver is closed after the test (ADR-149)."""
    driver = create_graph_driver(ingested_settings) if graph_build is not None else None
    try:
        yield GraphRag.from_settings(ingested_settings, driver)
    finally:
        if driver is not None:
            await driver.close()


@pytest.fixture
def query_rewriter(ingested_settings: Settings) -> QueryRewriter:
    """The rewriter of the app with the technique on, whatever `CHAT_QUERY_REWRITE` says: the model, the temperature and the history length are the app's (ADR-139)."""
    return QueryRewriter.from_settings(
        ingested_settings.model_copy(update={"chat_query_rewrite": True})
    )


@pytest.fixture
def retrieval_service(
    ingested_settings: Settings,
    engine: AsyncEngine,
    reranker: Reranker | None,
    query_expander: QueryExpander | None,
    hypothetical_passage: HypotheticalPassage | None,
    section_extractor: SectionExtractor | None,
    graph_rag: GraphRag | None,
) -> RetrievalService:
    """The search of the run: the same `from_settings` the app uses, so what the settings say is what is measured (ADR-136)."""
    return RetrievalService.from_settings(
        ingested_settings,
        create_session_factory(engine),
        create_embeddings(ingested_settings),
        reranker,
        query_expander=query_expander,
        passage_generator=hypothetical_passage,
        section_extractor=section_extractor,
        graph_rag=graph_rag,
    )


@pytest.fixture(scope="session")
def ragas_version() -> str:
    """Fails at once without the `eval` group, not after the ingestion."""
    return version("ragas")


@pytest.fixture(scope="session")
def score_sheet(
    request: pytest.FixtureRequest, progress: Progress, ragas_version: str
) -> Iterator[ScoreSheet]:
    """Both eval tests hand their report to this sheet; after the last of them a complete run adds one entry to `eval/scores.json`.

    The one file a test may write in the repository (testing.md rule 6, ADR-131). A run of one module, or with a failed test, writes
    nothing. The commit and the dataset digest are read here, so they name what was measured: the eval tests ask for this fixture
    first, before the ingestion. Ragas is asked for only so that a run without it stops here.
    """
    commit = current_commit()
    dataset_sha256 = hashlib.sha256(GOLDEN_DATASET_PATH.read_bytes()).hexdigest()
    reason = os.environ.get("EVAL_NEW_BASELINE") or None
    sheet = ScoreSheet()
    yield sheet
    missing = sheet.missing(request.session.testsfailed)
    if missing is not None:
        progress.phase(f"scores: nothing written to eval/scores.json, {missing}")
        return
    entry = sheet.entry(
        commit=commit,
        recorded_at=datetime.now(UTC).replace(microsecond=0),
        dataset_sha256=dataset_sha256,
        new_baseline_reason=reason,
    )
    ScoreHistoryFile.append(entry)
    progress.phase(
        f"scores: mean score {entry.mean_score:.4f}, added to eval/scores.json: commit it, the unit test compares it with the run before"
    )
