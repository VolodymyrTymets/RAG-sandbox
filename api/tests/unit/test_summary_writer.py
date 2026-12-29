"""`SummaryWriter`: the prompt it builds and how it treats a reply that is not usable. Task: RAG-6.12 (ADR-150)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from pydantic import BaseModel

from app.config import Settings
from app.graph.memory.summarize.utils.summary_writer import (
    SummaryReply,
    SummaryUnavailable,
    SummaryWriter,
)
from app.prompt.memory import SUMMARY_INSTRUCTIONS, SUMMARY_TURNS
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.retrievals.query_rewriting.query_rewriter import ANSWER_LIMIT

TURNS = [StoredTurn("What is a guard?", "A class that decides access.")]
PRIVATE_TEXT = "the user's own words"


class FakeStructuredModel:
    def __init__(self, reply: object = None, error: Exception | None = None) -> None:
        self._reply = reply
        self._error = error
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        return self._reply


async def test_the_prompt_holds_the_old_summary_and_the_new_turns() -> None:
    model = FakeStructuredModel(SummaryReply(summary="Guards decide access."))

    await SummaryWriter(model).write("Earlier: pipes.", TURNS)

    assert model.prompts == [
        SUMMARY_INSTRUCTIONS.template
        + SUMMARY_TURNS.format(
            summary="Earlier: pipes.",
            conversation="User: What is a guard?\nAssistant: A class that decides access.",
        )
    ]


async def test_a_long_answer_is_cut_in_the_prompt() -> None:
    # The batch of one call is sized on cut answers (`PromptBudget.take_oldest`): a whole one would overflow `num_ctx`.
    model = FakeStructuredModel(SummaryReply(summary="Guards decide access."))
    answer = "a" * ANSWER_LIMIT + "past the limit"

    await SummaryWriter(model).write("", [StoredTurn("What is a guard?", answer)])

    assert model.prompts == [
        SUMMARY_INSTRUCTIONS.template
        + SUMMARY_TURNS.format(
            summary="(none yet)",
            conversation="User: What is a guard?\nAssistant: " + "a" * ANSWER_LIMIT,
        )
    ]


async def test_with_no_old_summary_the_prompt_says_so() -> None:
    model = FakeStructuredModel(SummaryReply(summary="Guards decide access."))

    await SummaryWriter(model).write("", TURNS)

    assert "(none yet)" in model.prompts[0]


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(SummaryReply(summary="Guards  decide\naccess."), id="a model"),
        pytest.param({"summary": "Guards  decide\naccess."}, id="a dict"),
    ],
)
async def test_the_summary_is_the_reply_on_one_line(reply: object) -> None:
    summary = await SummaryWriter(FakeStructuredModel(reply)).write("", TURNS)

    assert summary == "Guards decide access."


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(httpx.ConnectError("refused"), id="ollama down"),
        pytest.param(ConnectionError(), id="socket"),
    ],
)
async def test_a_model_that_is_down_is_unavailable_and_the_log_has_the_class_only(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING), pytest.raises(SummaryUnavailable):
        await SummaryWriter(FakeStructuredModel(error=error)).write("", TURNS)

    assert type(error).__name__ in caplog.text
    assert "What is a guard?" not in caplog.text


async def test_an_unparsable_reply_is_unavailable_and_its_text_is_not_logged_or_chained(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeStructuredModel(error=OutputParserException(f"bad: {PRIVATE_TEXT}"))

    with caplog.at_level(logging.WARNING), pytest.raises(SummaryUnavailable) as caught:
        await SummaryWriter(model).write("", TURNS)

    assert PRIVATE_TEXT not in caplog.text
    assert caught.value.__cause__ is None


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param({"other": "x"}, id="no summary field"),
        pytest.param({"summary": "   "}, id="blank"),
        pytest.param(SummaryReply(summary=""), id="empty"),
    ],
)
async def test_a_reply_with_no_summary_is_unavailable(
    reply: BaseModel | dict[str, str],
) -> None:
    with pytest.raises(SummaryUnavailable):
        await SummaryWriter(FakeStructuredModel(reply)).write("", TURNS)


def test_the_writer_of_the_settings_builds_without_a_connection() -> None:
    assert isinstance(SummaryWriter.from_settings(Settings()), SummaryWriter)
