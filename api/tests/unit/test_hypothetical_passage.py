"""`HypotheticalPassage`: the cleaning of the model's passage, and what an unusable model or reply becomes. Task: RAG-6.5 (ADR-142)."""

import logging

import httpx
import pytest
from langchain_core.messages import AIMessage
from ollama import ResponseError

from app.config import Settings
from app.prompt.retrieval import HYDE_PASSAGE
from app.services.retrievals.hyde.passage import (
    PASSAGE_LIMIT,
    HypotheticalPassage,
    PassageUnavailable,
)

QUESTION = "How can I limit how many requests a client sends per minute?"


class FakeChatModel:
    """A hand-written stand-in for `ChatOllama`: it records the prompt and gives a fixed reply or raises."""

    def __init__(self, reply: object = None, error: Exception | None = None) -> None:
        self._reply = reply
        self._error = error
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        return self._reply


async def test_the_passage_comes_back_trimmed_and_the_prompt_holds_the_question() -> (
    None
):
    model = FakeChatModel(AIMessage(content="  Use the throttler module.\n"))

    passage = await HypotheticalPassage(model).generate(QUESTION)

    assert passage == "Use the throttler module."
    assert model.prompts == [HYDE_PASSAGE.format(question=QUESTION)]


async def test_a_long_passage_is_cut_at_a_word_boundary() -> None:
    model = FakeChatModel(AIMessage(content="word " * 300))

    passage = await HypotheticalPassage(model).generate(QUESTION)

    assert len(passage) <= PASSAGE_LIMIT
    assert passage.endswith("word")
    assert set(passage.split()) == {"word"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("abcd", "abcd"),
        ("ab cd", "ab"),
        ("abcdefgh", "abcd"),
        ("abcd efgh", "abcd"),
        ("ab\ncdef", "ab"),
    ],
    ids=["fits", "word over", "no space", "space at the limit", "newline"],
)
def test_clean_never_exceeds_the_limit(text: str, expected: str) -> None:
    assert HypotheticalPassage.clean(text, 4) == expected


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        ResponseError("model not found", 404),
        ConnectionRefusedError(),
    ],
    ids=["httpx", "ollama response", "os error"],
)
async def test_an_unreachable_model_is_unavailable(error: Exception) -> None:
    with pytest.raises(PassageUnavailable):
        await HypotheticalPassage(FakeChatModel(error=error)).generate(QUESTION)


@pytest.mark.parametrize(
    "reply",
    [
        AIMessage(content=""),
        AIMessage(content=" \n "),
        AIMessage(content=[{"type": "text", "text": "a list"}]),
        None,
    ],
    ids=["empty", "blank", "not a string", "no message"],
)
async def test_a_reply_without_text_is_unavailable(reply: object) -> None:
    with pytest.raises(PassageUnavailable):
        await HypotheticalPassage(FakeChatModel(reply)).generate(QUESTION)


async def test_the_log_holds_neither_the_question_nor_the_passage(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    with pytest.raises(PassageUnavailable):
        await HypotheticalPassage(
            FakeChatModel(error=httpx.ConnectError(f"refused {QUESTION}"))
        ).generate(QUESTION)

    assert "ConnectError" in caplog.text
    assert QUESTION not in caplog.text


def test_there_is_no_generator_while_hyde_is_off() -> None:
    assert HypotheticalPassage.from_settings(Settings()) is None


def test_there_is_a_generator_while_hyde_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_HYDE", "true")

    assert HypotheticalPassage.from_settings(Settings()) is not None
