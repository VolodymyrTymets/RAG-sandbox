"""`ChunkGrader`: the prompt, the verdict, and what an unusable model or reply becomes. Task: RAG-6.10 (ADR-148)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import (
    ChunkGrader,
    ChunkGradeUnavailable,
    GradeReply,
)

QUESTION = "How do I apply a guard to a single controller?"


def chunk(content: str, headings: tuple[str, ...] = ("Guards",)) -> RetrievedChunk:
    return RetrievedChunk("c1", "guards.md", headings, content, 0.2)


class FakeStructuredModel:
    """A hand-written stand-in for `ChatOllama.with_structured_output(...)`: it records the prompt and gives a fixed reply or raises."""

    def __init__(self, reply: object = None, error: Exception | None = None) -> None:
        self._reply = reply
        self._error = error
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        return self._reply


async def test_a_set_the_model_calls_relevant_is_accepted() -> None:
    model = FakeStructuredModel(GradeReply(relevant=True))

    assert await ChunkGrader(model, 2).grade(QUESTION, [chunk("Use @UseGuards().")])


async def test_a_set_the_model_calls_not_relevant_is_rejected() -> None:
    model = FakeStructuredModel(GradeReply(relevant=False))

    assert not await ChunkGrader(model, 2).grade(QUESTION, [chunk("Pipes validate.")])


async def test_a_reply_as_a_dict_is_read_too() -> None:
    model = FakeStructuredModel({"relevant": True})

    assert await ChunkGrader(model, 2).grade(QUESTION, [chunk("x")])


async def test_the_prompt_holds_the_question_the_file_the_headings_and_the_text() -> (
    None
):
    model = FakeStructuredModel(GradeReply(relevant=True))

    await ChunkGrader(model, 2).grade(
        QUESTION, [chunk("Use @UseGuards().", ("Guards", "Binding guards"))]
    )

    (prompt,) = model.prompts
    assert QUESTION in prompt
    assert "guards.md" in prompt
    assert "Guards > Binding guards" in prompt
    assert "Use @UseGuards()." in prompt


async def test_a_chunk_over_the_limit_is_cut_in_the_prompt() -> None:
    model = FakeStructuredModel(GradeReply(relevant=True))

    await ChunkGrader(model, 2).grade(
        QUESTION, [chunk("a" * ChunkGrader.CHUNK_LIMIT + "TAIL")]
    )

    assert "TAIL" not in model.prompts[0]


async def test_an_empty_search_is_rejected_and_the_model_is_not_called() -> None:
    model = FakeStructuredModel(GradeReply(relevant=True))

    assert not await ChunkGrader(model, 2).grade(QUESTION, [])
    assert model.prompts == []


async def test_with_no_model_every_search_is_accepted_and_nothing_is_called() -> None:
    grader = ChunkGrader(None, 0)

    assert await grader.grade(QUESTION, [chunk("x")])
    assert await grader.grade(QUESTION, [])


def test_the_grader_of_the_settings_does_nothing_while_the_setting_is_off() -> None:
    assert ChunkGrader.from_settings(Settings(chat_corrective=False)).max_retries == 0


def test_the_grader_of_the_settings_reads_the_configured_retries_when_on() -> None:
    settings = Settings(chat_corrective=True, chat_corrective_max_retries=3)

    assert ChunkGrader.from_settings(settings).max_retries == 3


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        ResponseError("model not found"),
        ConnectionRefusedError(),
    ],
    ids=["httpx", "ollama", "os"],
)
async def test_a_model_that_fails_is_unavailable(error: Exception) -> None:
    grader = ChunkGrader(FakeStructuredModel(error=error), 2)

    with pytest.raises(ChunkGradeUnavailable):
        await grader.grade(QUESTION, [chunk("x")])


@pytest.mark.parametrize(
    "reply",
    [None, {}, {"relevant": "maybe"}, "yes"],
    ids=["none", "empty", "not-a-bool", "text"],
)
async def test_an_unusable_reply_is_unavailable_at_once_with_no_retry(
    reply: object,
) -> None:
    model = FakeStructuredModel(reply)

    with pytest.raises(ChunkGradeUnavailable):
        await ChunkGrader(model, 2).grade(QUESTION, [chunk("x")])

    assert len(model.prompts) == 1


async def test_a_parser_error_is_unavailable() -> None:
    model = FakeStructuredModel(error=OutputParserException("raw reply text"))

    with pytest.raises(ChunkGradeUnavailable):
        await ChunkGrader(model, 2).grade(QUESTION, [chunk("x")])


async def test_a_failure_is_logged_by_its_class_and_never_with_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    private_text = "SECRET question text"
    model = FakeStructuredModel(error=OutputParserException(private_text))

    with caplog.at_level(logging.INFO), pytest.raises(ChunkGradeUnavailable):
        await ChunkGrader(model, 2).grade(private_text, [chunk(private_text)])

    assert caplog.records
    assert private_text not in caplog.text
