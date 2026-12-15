"""The dataset drafter (RAG-5.1): retries, rejections and the fixed not-answerable cases, with a fake model."""

import logging

import pytest
from utils.eval.drafting import (
    GOOD_DRAFT,
    GOOD_QUESTION,
    REFUSED,
    FakeModel,
    provider_of,
)

from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.eval.dataset_drafter import (
    MAX_TRIES,
    DatasetDrafter,
    DraftModelUnavailableError,
    DraftRejectedError,
    DraftReply,
)
from app.services.eval.passage_picker import Passage

PASSAGE = Passage(
    source_path="providers.md",
    chunk_index=0,
    headings=("Providers",),
    content="# Providers\nThe injector builds the graph of dependencies when the application starts.",
    excerpt="The injector builds the graph of dependencies when the application starts, then resolves each one.",
)


def drafter(
    draft: list[object], question: list[object] | None = None
) -> DatasetDrafter:
    return DatasetDrafter(
        provider_of(FakeModel(draft), FakeModel(question or [GOOD_QUESTION]))
    )


def test_an_answerable_case_carries_the_passage_as_its_source() -> None:
    case = drafter([GOOD_DRAFT]).draft_answerable(PASSAGE, "q001")

    assert (case.id, case.answerable, case.kind, case.expected_answer) == (
        "q001",
        True,
        "concept",
        "A provider.",
    )
    assert case.sources[0].source_path == "providers.md"
    assert case.sources[0].headings == ["Providers"]
    assert case.sources[0].excerpt == PASSAGE.excerpt


def test_a_question_that_copies_the_passage_is_retried() -> None:
    copy = DraftReply(
        question="Who builds the graph of dependencies when the application starts?",
        answer="The injector.",
        kind="factual",
    )

    model = FakeModel([copy, GOOD_DRAFT])

    case = DatasetDrafter(
        provider_of(model, FakeModel([GOOD_QUESTION]))
    ).draft_answerable(PASSAGE, "q001")

    assert case.expected_answer == "A provider."
    # At temperature 0 the same prompt gives the same reply, so the retry must say why the last one was refused.
    assert "copied 8 or more words" in model.prompts[1]
    assert "copied" not in model.prompts[0]


@pytest.mark.parametrize(
    "bad",
    [
        {"question": "", "answer": "x", "kind": "factual"},
        {"question": "What is it?", "answer": "  ", "kind": "factual"},
        {"question": "What does this passage say?", "answer": "x", "kind": "factual"},
        {"question": "What is it?", "answer": "x", "kind": "unknown"},
        "not a reply",
    ],
)
def test_three_bad_replies_are_rejected_naming_the_file_only(bad: object) -> None:
    model = FakeModel([bad])

    with pytest.raises(DraftRejectedError) as raised:
        DatasetDrafter(provider_of(model, FakeModel([GOOD_QUESTION]))).draft_answerable(
            PASSAGE, "q001"
        )

    assert len(model.prompts) == MAX_TRIES
    assert "providers.md" in str(raised.value)
    assert PASSAGE.content not in str(raised.value)


def test_a_model_that_cannot_be_reached_is_not_retried() -> None:
    model = FakeModel([REFUSED])

    with pytest.raises(DraftModelUnavailableError):
        DatasetDrafter(provider_of(model, FakeModel([GOOD_QUESTION]))).draft_answerable(
            PASSAGE, "q001"
        )

    assert len(model.prompts) == 1


def test_the_draft_has_the_answerable_cases_then_three_out_of_docs_and_three_off_topic() -> (
    None
):
    cases = drafter([GOOD_DRAFT]).draft([PASSAGE, PASSAGE])

    assert [(c.id, c.kind) for c in cases] == [
        ("q001", "concept"),
        ("q002", "concept"),
        ("q003", "out-of-docs"),
        ("q004", "out-of-docs"),
        ("q005", "out-of-docs"),
        ("q006", "off-topic"),
        ("q007", "off-topic"),
        ("q008", "off-topic"),
    ]
    assert all(
        c.expected_answer == NOT_FOUND_TEXT and c.sources == [] for c in cases[2:]
    )


def test_nothing_the_model_wrote_or_read_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        drafter([GOOD_DRAFT]).draft([PASSAGE])

    text = caplog.text
    assert GOOD_DRAFT.question not in text and GOOD_QUESTION.question not in text
    assert PASSAGE.content not in text


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("the injector builds the graph of dependencies when the application", True),
        ("What builds a dependency graph?", False),
        ("short one", False),
    ],
)
def test_copying_means_eight_words_in_a_row(question: str, expected: bool) -> None:
    assert DatasetDrafter.copies_passage(question, PASSAGE.content) is expected


def test_a_reply_the_case_schema_refuses_is_retried_and_never_quoted() -> None:
    nul = DraftReply(
        question="What is a SECRETNUL\x00 provider?", answer="x", kind="factual"
    )
    model = FakeModel([nul, GOOD_DRAFT])

    case = DatasetDrafter(
        provider_of(model, FakeModel([GOOD_QUESTION]))
    ).draft_answerable(PASSAGE, "q001")

    assert case.expected_answer == "A provider."
    assert "SECRETNUL" not in model.prompts[1]
