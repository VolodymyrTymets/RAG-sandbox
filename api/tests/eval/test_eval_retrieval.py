"""The scores of the search and of the chat's answers on the golden dataset, on a corpus ingested with the real embedding model. Tasks: RAG-5.3, RAG-5.4 (ADR-128, ADR-129, ADR-130).

Run with `uv --directory api run --group eval pytest tests/eval`: it needs Docker, Ollama with the embedding model and the chat model, the corpus folder,
and the `eval` dependency group (Ragas); it takes about an hour. It sets no quality floor (run 0 is 5.6); it fails only when the setup is not the one the
scores are comparable on.

Two tests share this module on purpose: the module fixtures build the database and ingest the corpus once (minutes), and the answers are scored on that
same index. A second module would ingest it again. The retrieval test comes first and its output is unchanged by the answer test.
"""

import asyncio
import os
import sys
from collections.abc import AsyncIterator, Callable
from importlib.metadata import version
from pathlib import Path
from urllib.parse import urlparse

import pytest
from pydantic_settings import SettingsConfigDict
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.ingestion import ingest_corpus
from utils.eval.preflight import OllamaPreflight
from utils.eval.progress import Progress
from utils.eval.ragas_judge import RagasJudge

from app.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.llm import create_chat_model, create_embeddings, forbid_cloud_tracing
from app.models import Chunk, Document
from app.schemas.eval.golden_dataset import GoldenDataset
from app.services.chat.chat import ChatService
from app.services.chat.retrieval import RetrievalService
from app.services.embedding.corpus_publisher import CorpusPublisherService
from app.services.eval.answer_scorer import (
    METRICS,
    AnswerReporter,
    AnswerScorer,
    ChatAnswerer,
)
from app.services.eval.golden_dataset_file import GoldenDatasetFile
from app.services.eval.passage_picker import PassagePicker
from app.services.eval.retrieval_scorer import (
    DEFAULT_K,
    RetrievalReporter,
    RetrievalScorer,
)

# api/, where the `.env` of the app lives.
API_ROOT = Path(__file__).resolve().parents[2]


class AppSettings(Settings):
    # The same settings as the app, with the `.env` named by an absolute path: the working directory is not api/ in a test body.
    model_config = SettingsConfigDict(
        env_file=API_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )


# The ingestion says how far it is about every tenth of the corpus: minutes of silence look like a hang.
PROGRESS_STEPS = 10


@pytest.fixture(scope="module")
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


@pytest.fixture(scope="module")
def eval_settings(progress: Progress) -> Settings:
    """The settings the app runs with: `api/.env` by absolute path, and the process environment over it.

    Built once per module, before the autouse `isolated_settings_env` of `tests/conftest.py` empties the environment and changes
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


@pytest.fixture(scope="module")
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


@pytest.fixture(scope="module")
def ingested_settings(
    eval_settings: Settings,
    golden_dataset: GoldenDataset,
    module_database_url: str,
    progress: Progress,
) -> Settings:
    """`eval_settings` pointing at a fresh database of this module's own, with every file of the corpus ingested.

    Never the `DATABASE_URL` of `api/.env`: that is the development database, with whatever it holds. It depends on `golden_dataset`,
    so an unreviewed dataset or another corpus fails before the minutes of embedding. A model or Postgres that is down fails here
    (an error, not a skip). A sync fixture on purpose: an async module fixture would run on another loop than the test.
    """
    settings = eval_settings.model_copy(update={"database_url": module_database_url})
    progress.phase(f"database: connected to {asyncio.run(connect(settings))}")
    total = len(CorpusPublisherService.list_corpus(settings.corpus_dir))
    step = max(1, total // PROGRESS_STEPS)
    progress.phase(f"ingestion: started, {total} files")

    def on_file(done: int, of: int) -> None:
        if done % step == 0 or done == of:
            progress.phase(f"ingestion: {done}/{of} files")

    summary = asyncio.run(ingest_corpus(settings, create_embeddings(settings), on_file))
    progress.phase(f"ingestion: done, {summary.chunks} chunks stored")
    return settings


@pytest.fixture
async def engine(
    ingested_settings: Settings, module_database_url: str
) -> AsyncIterator[AsyncEngine]:
    """The engine of the search: the module's own database, never the development one of api/.env."""
    created = create_engine(ingested_settings)
    assert created is not None
    try:
        assert created.url.database == make_url(module_database_url).database
        yield created
    finally:
        await created.dispose()


async def test_the_search_finds_the_source_of_each_answerable_case(
    ingested_settings: Settings,
    golden_dataset: GoldenDataset,
    engine: AsyncEngine,
    record_property: Callable[[str, object], None],
    capsys: pytest.CaptureFixture[str],
    progress: Progress,
) -> None:
    # Arrange
    async with engine.connect() as connection:
        documents = await connection.scalar(select(func.count(Document.id)))
        chunks = await connection.scalar(select(func.count(Chunk.id)))
    files = CorpusPublisherService.list_corpus(ingested_settings.corpus_dir)
    assert documents == len(files), "the stored documents are not the corpus files"
    assert chunks, "no chunk was stored"
    searcher = RetrievalService(
        create_session_factory(engine),
        create_embeddings(ingested_settings),
        ingested_settings.vector_dimension,
    )

    # Act
    progress.phase(f"search: scoring {len(golden_dataset.cases)} cases (k={DEFAULT_K})")
    report = await RetrievalScorer(searcher, DEFAULT_K).score(golden_dataset)
    progress.phase("search: done, writing the report")

    # Assert: the numbers are numbers; what they are is not judged here (no floor before run 0).
    answerable = sum(1 for case in golden_dataset.cases if case.answerable)
    assert len(report.scores) == answerable
    assert 0.0 <= report.mrr <= report.recall <= 1.0
    assert 0.0 <= report.precision <= 1.0
    header = [
        f"k={report.k} · chunk_size={ingested_settings.chunk_size} chunk_overlap={ingested_settings.chunk_overlap}",
        f"embedding model {ingested_settings.ollama_emb_model} at {urlparse(ingested_settings.ollama_emb).netloc}",
        f"stored {documents} documents, {chunks} chunks · corpus digest {golden_dataset.meta.corpus_digest[:12]}",
    ]
    with capsys.disabled():
        sys.stdout.write("\n" + RetrievalReporter.render(report, header))
    record_property(f"recall_at_{report.k}", report.recall)
    record_property(f"mrr_at_{report.k}", report.mrr)
    record_property(f"precision_at_{report.k}", report.precision)
    record_property("scored", len(report.scores))
    record_property("left_out", report.left_out)


@pytest.fixture(scope="module")
def chat_host_ready(eval_settings: Settings, progress: Progress) -> None:
    """The chat model (answers and judge are one model on one host) is there, or the run stops naming the host.

    A module fixture asked for first by the answer test, so run alone it fails before the ingestion; after the retrieval test it comes
    after the minutes of ingestion, which the retrieval test needs anyway.
    """
    # Sync on purpose, like the ingestion fixture: an async module fixture would run on another loop than the tests.
    progress.phase(
        asyncio.run(
            OllamaPreflight.check(
                eval_settings.ollama_llm, eval_settings.ollama_llm_model
            )
        )
    )


async def test_the_chat_answers_are_scored_by_the_local_judge(
    chat_host_ready: None,
    ingested_settings: Settings,
    golden_dataset: GoldenDataset,
    engine: AsyncEngine,
    record_property: Callable[[str, object], None],
    capsys: pytest.CaptureFixture[str],
    progress: Progress,
) -> None:
    # Arrange: the chat as `get_chat_service` builds it, over the ingested database, with the chat model at its default
    # temperature (the baseline is frozen, P2); the judge is the same model at temperature 0 and the embeddings answer relevancy needs.
    settings = ingested_settings
    chat = ChatService(
        RetrievalService(
            create_session_factory(engine),
            create_embeddings(settings),
            settings.vector_dimension,
        ),
        create_chat_model(settings),
        settings.retrieval_top_k,
        settings.retrieval_max_distance,
    )
    judge = RagasJudge.local(
        create_chat_model(settings, temperature=0), create_embeddings(settings)
    )
    asked = sum(1 for case in golden_dataset.cases if case.answerable)

    def on_case(done: int, of: int) -> None:
        if done % 5 == 0 or done == of:
            progress.phase(f"answers: {done}/{of} cases asked and judged")

    # Act
    progress.phase(f"answers: asking and judging {asked} cases")
    report = await AnswerScorer(ChatAnswerer(chat), judge).score(
        golden_dataset, on_case
    )
    progress.phase("answers: done, writing the report")

    # Assert: every answerable case was asked, and a mean is a number between 0 and 1; what the numbers are is not judged (no floor before run 0).
    assert len(report.scores) == asked
    for metric in METRICS:
        mean = report.mean(metric)
        assert mean is None or 0.0 <= mean <= 1.0
    header = [
        f"chat model {settings.ollama_llm_model} at {urlparse(settings.ollama_llm).netloc}, default temperature · top_k={settings.retrieval_top_k} max_distance={settings.retrieval_max_distance}",
        f"judge {settings.ollama_llm_model} at temperature 0 · answer relevancy embeddings {settings.ollama_emb_model} · ragas {version('ragas')}",
    ]
    with capsys.disabled():
        sys.stdout.write("\n" + AnswerReporter.render(report, header))
    for metric in METRICS:
        record_property(metric, report.mean(metric))
    record_property("answers_judged", len(report.judged))
    record_property("answers_refused", len(report.refused))
