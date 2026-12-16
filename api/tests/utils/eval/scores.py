"""Builds score entries for the unit tests of the score history. Task: RAG-5.4.a (ADR-131)."""

from datetime import UTC, datetime

from app.schemas.eval.score_history import RunSettings, ScoreEntry, Scores

SETTINGS = RunSettings(
    chunk_size=1000,
    chunk_overlap=200,
    stored_chunks=10,
    corpus_digest="a" * 64,
    embedding_model="embed",
    chat_model="chat",
    judge_model="judge",
    top_k=5,
    max_distance=0.55,
    k=5,
    ragas_version="0.4.4",
)


def score_entry(
    *,
    recall_at_5: float = 0.8,
    mrr_at_5: float = 0.6,
    precision_at_5: float = 0.16,
    faithfulness: float = 0.9,
    answer_relevancy: float = 0.9,
    context_precision: float = 0.8,
    commit: str = "abc1234",
    recorded_at: datetime = datetime(2026, 1, 1, tzinfo=UTC),
    settings: RunSettings = SETTINGS,
    dataset_sha256: str = "b" * 64,
    answers_refused: int = 3,
    new_baseline_reason: str | None = None,
) -> ScoreEntry:
    scores = Scores(
        recall_at_5=recall_at_5,
        mrr_at_5=mrr_at_5,
        precision_at_5=precision_at_5,
        faithfulness=faithfulness,
        answer_relevancy=answer_relevancy,
        context_precision=context_precision,
    )
    return ScoreEntry(
        recorded_at=recorded_at,
        commit=commit,
        dataset_sha256=dataset_sha256,
        settings=settings,
        scores=scores,
        mean_score=scores.mean(),
        answers_judged=37,
        answers_refused=answers_refused,
        new_baseline_reason=new_baseline_reason,
    )
