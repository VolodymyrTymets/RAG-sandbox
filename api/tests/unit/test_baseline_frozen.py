"""Run 0 is frozen (RAG-5.6, ADR-133, P2): the dataset and the settings it was measured with cannot change without this test failing.

It reads the defaults written in `app/config.py`, not a built `Settings`, so no environment variable and no `.env` can hide a change.
"""

import hashlib

import pytest

from app.config import Settings
from app.services.eval.baseline_file import BaselineFile
from app.services.eval.golden_dataset_file import GOLDEN_DATASET_PATH

# The run 0 setting and the field of `Settings` whose default it was measured with.
FROZEN = {
    "chunk_size": "chunk_size",
    "chunk_overlap": "chunk_overlap",
    "top_k": "retrieval_top_k",
    "max_distance": "retrieval_max_distance",
    "chat_model": "ollama_llm_model",
    "embedding_model": "ollama_emb_model",
    # RAG-6.2.a: the search technique of run 0 is plain vector search with no reranker (ADR-136).
    "retrieval_mode": "retrieval_mode",
    "rerank": "retrieval_rerank",
}

HOW_TO_CHANGE = (
    "run 0 is frozen: a change is a new baseline, in its own PR with an ADR; run the eval with "
    'EVAL_NEW_BASELINE="why" and see docs/RUNBOOK.md'
)


def test_the_golden_dataset_is_the_one_run_0_was_measured_on() -> None:
    digest = hashlib.sha256(GOLDEN_DATASET_PATH.read_bytes()).hexdigest()

    assert digest == BaselineFile.load().dataset_sha256, (
        f"{GOLDEN_DATASET_PATH.name} changed since run 0: {HOW_TO_CHANGE}"
    )


@pytest.mark.parametrize(("frozen", "field"), FROZEN.items())
def test_a_setting_of_run_0_has_not_changed_its_default(
    frozen: str, field: str
) -> None:
    measured = getattr(BaselineFile.load().settings, frozen)

    assert Settings.model_fields[field].default == measured, (
        f"the default of {field.upper()} is not {measured!r}, the value of run 0: {HOW_TO_CHANGE}"
    )


def test_every_frozen_field_exists_on_both_sides() -> None:
    # A rename on either side must fail here, not skip a check.
    assert set(FROZEN) <= set(BaselineFile.load().settings.model_dump())
    assert set(FROZEN.values()) <= set(Settings.model_fields)
