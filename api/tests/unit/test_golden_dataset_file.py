"""The committed golden dataset file (RAG-5.1): it loads, and it has the shape the drafting command promises. Needs no corpus."""

from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.eval.dataset_drafter import PROMPT_VERSION
from app.services.eval.golden_dataset_file import (
    GOLDEN_DATASET_PATH,
    GoldenDatasetFile,
)

ANSWERABLE = 40
NOT_ANSWERABLE = 6


def test_the_committed_file_loads_with_the_schema() -> None:
    dataset = GoldenDatasetFile.load(GOLDEN_DATASET_PATH)

    assert len(dataset.cases) == ANSWERABLE + NOT_ANSWERABLE


def test_it_has_forty_answerable_cases_from_forty_files_and_six_that_are_not() -> None:
    cases = GoldenDatasetFile.load(GOLDEN_DATASET_PATH).cases

    answerable = [case for case in cases if case.answerable]
    assert len(answerable) == ANSWERABLE
    assert len({case.sources[0].source_path for case in answerable}) == ANSWERABLE
    assert len(cases) - len(answerable) == NOT_ANSWERABLE


def test_every_not_answerable_case_expects_the_chats_not_found_text() -> None:
    cases = GoldenDatasetFile.load(GOLDEN_DATASET_PATH).cases

    assert {c.expected_answer for c in cases if not c.answerable} == {NOT_FOUND_TEXT}


def test_the_meta_names_how_it_was_drafted() -> None:
    meta = GoldenDatasetFile.load(GOLDEN_DATASET_PATH).meta

    assert (meta.chat_model, meta.schema_version) == ("qwen3:8b", 1)
    assert meta.prompt_version == PROMPT_VERSION
    assert len(meta.corpus_digest) == 64
    # WHY: RAG-5.2 hand review is done (all 46 cases kept), so the file is marked reviewed. The counts above stay exact (P2).
    assert meta.reviewed is True
