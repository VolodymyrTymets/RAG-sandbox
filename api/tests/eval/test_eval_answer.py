"""The scores of the chat's answers on the golden dataset: faithfulness, answer relevancy and context precision. Tasks: RAG-5.4, RAG-5.4.a (ADR-130).

Run with `uv --directory api run --group eval pytest tests/eval`: it needs Docker, Ollama with the embedding model and the chat model, the
corpus folder and the `eval` dependency group (Ragas); it takes about an hour. The shared setup is in `conftest.py`. No quality floor.
"""

import asyncio
import sys
from collections.abc import Callable
from importlib.metadata import version
from urllib.parse import urlparse

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.eval.preflight import OllamaPreflight
from utils.eval.progress import Progress
from utils.eval.ragas_judge import RagasJudge
from utils.eval.score_sheet import ScoreSheet

from app.config import Settings
from app.core.db import create_session_factory
from app.core.llm import create_chat_model, create_embeddings
from app.schemas.eval.golden_dataset import GoldenDataset
from app.services.chat.chat import ChatService
from app.services.chat.retrieval import RetrievalService
from app.services.eval.answer_scorer import (
    METRICS,
    AnswerReporter,
    AnswerScorer,
    ChatAnswerer,
)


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
    score_sheet: ScoreSheet,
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
    score_sheet.answers_done(report)
