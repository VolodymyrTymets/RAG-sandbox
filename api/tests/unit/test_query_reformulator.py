"""`QueryReformulator`: the prompt, the cleaning of the reply, a repeat, and what an unusable model or reply becomes. Task: RAG-6.10 (ADR-148)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.schemas.chat.chat import MAX_QUESTION_LENGTH
from app.services.retrievals.corrective.query_reformulator import (
    QueryReformulationUnavailable,
    QueryReformulator,
    ReformulationReply,
)

QUESTION = "How do I apply a guard to a single controller?"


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


async def test_a_valid_reply_comes_back_as_one_cleaned_line() -> None:
    model = FakeStructuredModel(ReformulationReply(query='  "NestJS  UseGuards"\nwhy'))

    assert await QueryReformulator(model).reformulate(QUESTION, [QUESTION]) == (
        "NestJS UseGuards"
    )


async def test_a_reply_as_a_dict_is_read_too() -> None:
    model = FakeStructuredModel({"query": "NestJS guards controller"})

    assert (
        await QueryReformulator(model).reformulate(QUESTION, [QUESTION])
        == "NestJS guards controller"
    )


async def test_the_prompt_holds_the_question_and_every_query_already_tried() -> None:
    model = FakeStructuredModel(ReformulationReply(query="other"))

    await QueryReformulator(model).reformulate(QUESTION, [QUESTION, "first retry"])

    (prompt,) = model.prompts
    assert QUESTION in prompt
    assert "first retry" in prompt


async def test_a_repeat_of_a_query_already_tried_is_returned_and_not_raised() -> None:
    # The graph decides that a repeat ends the loop; the reformulator only says what the model wrote.
    model = FakeStructuredModel(ReformulationReply(query=QUESTION))

    assert await QueryReformulator(model).reformulate(QUESTION, [QUESTION]) == QUESTION


async def test_a_reply_over_the_length_of_a_question_is_cut() -> None:
    model = FakeStructuredModel(
        ReformulationReply(query="q" * (MAX_QUESTION_LENGTH + 9))
    )

    result = await QueryReformulator(model).reformulate(QUESTION, [QUESTION])

    assert len(result) == MAX_QUESTION_LENGTH


async def test_with_no_model_the_question_comes_back_and_nothing_is_called() -> None:
    assert await QueryReformulator(None).reformulate(QUESTION, [QUESTION]) == QUESTION


def test_the_reformulator_of_the_settings_has_no_model_while_the_setting_is_off() -> (
    None
):
    assert QueryReformulator.from_settings(Settings(chat_corrective=False)).idle


def test_the_reformulator_of_the_settings_has_a_model_when_on() -> None:
    assert not QueryReformulator.from_settings(Settings(chat_corrective=True)).idle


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
    model = FakeStructuredModel(error=error)

    with pytest.raises(QueryReformulationUnavailable):
        await QueryReformulator(model).reformulate(QUESTION, [QUESTION])


@pytest.mark.parametrize(
    "reply",
    [None, {}, {"query": ""}, {"query": "  \n "}, {"query": 3}, "text"],
    ids=["none", "empty", "blank", "spaces", "not-a-string", "text"],
)
async def test_an_unusable_reply_is_unavailable_at_once_with_no_retry(
    reply: object,
) -> None:
    model = FakeStructuredModel(reply)

    with pytest.raises(QueryReformulationUnavailable):
        await QueryReformulator(model).reformulate(QUESTION, [QUESTION])

    assert len(model.prompts) == 1


async def test_a_failure_is_logged_by_its_class_and_never_with_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    private_text = "SECRET question text"
    model = FakeStructuredModel(error=OutputParserException(private_text))

    with caplog.at_level(logging.INFO), pytest.raises(QueryReformulationUnavailable):
        await QueryReformulator(model).reformulate(private_text, [private_text])

    assert caplog.records
    assert private_text not in caplog.text
