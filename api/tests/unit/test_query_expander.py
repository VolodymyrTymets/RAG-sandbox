"""`QueryExpander`: the cleaning of the model's wordings, and what an unusable model or reply becomes. Task: RAG-6.3 (ADR-137)."""

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.prompt.retrieval import MULTI_QUERY
from app.services.retrievals.multi_query.query_expander import (
    QueryExpander,
    QueryExpansionUnavailable,
    VariantsReply,
)

QUESTION = "How can I limit how many requests a client sends per minute?"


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


async def test_the_variants_of_a_valid_reply_come_back_in_order() -> None:
    model = FakeStructuredModel(
        VariantsReply(
            queries=["rate limiting in NestJS", "throttle requests per minute"]
        )
    )

    variants = await QueryExpander(model, 3).expand(QUESTION)

    assert variants == ["rate limiting in NestJS", "throttle requests per minute"]


async def test_a_reply_given_as_a_dict_is_read_too() -> None:
    model = FakeStructuredModel({"queries": ["throttle requests per minute"]})

    assert await QueryExpander(model, 3).expand(QUESTION) == [
        "throttle requests per minute"
    ]


async def test_the_prompt_holds_the_question_and_the_count() -> None:
    model = FakeStructuredModel(VariantsReply(queries=["a different wording"]))

    await QueryExpander(model, 4).expand(QUESTION)

    assert model.prompts == [MULTI_QUERY.format(count=4, question=QUESTION)]


@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        (["  ", "", "real one"], ["real one"]),
        ([QUESTION.upper(), "real one"], ["real one"]),
        (["Real  one", "real one", "REAL ONE", "other"], ["Real one", "other"]),
        (["a", "b", "c", "d", "e"], ["a", "b", "c"]),
        ([], []),
    ],
    ids=["blanks", "copy of the question", "duplicates", "capped", "empty"],
)
def test_clean_drops_blanks_copies_and_repeats_and_caps_the_count(
    replies: list[str], expected: list[str]
) -> None:
    assert QueryExpander.clean(QUESTION, replies, 3) == expected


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
    model = FakeStructuredModel(error=error)

    with pytest.raises(QueryExpansionUnavailable):
        await QueryExpander(model, 3).expand(QUESTION)


@pytest.mark.parametrize(
    "reply",
    [{"queries": "not a list"}, {"wrong": []}, None, 42],
    ids=["wrong type", "wrong key", "none", "number"],
)
async def test_a_reply_that_does_not_fit_the_schema_is_unavailable(
    reply: object,
) -> None:
    model = FakeStructuredModel(reply)

    with pytest.raises(QueryExpansionUnavailable):
        await QueryExpander(model, 3).expand(QUESTION)


@pytest.mark.parametrize(
    "queries",
    [[], ["", "   "], [QUESTION]],
    ids=["empty list", "blanks", "only the question"],
)
async def test_a_reply_with_no_usable_variant_is_unavailable(
    queries: list[str],
) -> None:
    model = FakeStructuredModel(VariantsReply(queries=queries))

    with pytest.raises(QueryExpansionUnavailable):
        await QueryExpander(model, 3).expand(QUESTION)


@pytest.mark.parametrize(
    "model",
    [
        FakeStructuredModel(
            error=httpx.ConnectError("a wording that must not be logged")
        ),
        FakeStructuredModel(VariantsReply(queries=[QUESTION])),
    ],
    ids=["model down", "no usable variant"],
)
async def test_the_log_never_holds_the_question_or_a_wording(
    model: FakeStructuredModel, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("DEBUG"), pytest.raises(QueryExpansionUnavailable):
        await QueryExpander(model, 3).expand(QUESTION)

    assert [message.split(":")[0] for message in caplog.messages] == ["query expansion"]
    assert [
        message
        for message in caplog.messages
        if QUESTION in message or "a wording" in message
    ] == []


def test_from_settings_gives_none_while_multi_query_is_off() -> None:
    assert QueryExpander.from_settings(Settings()) is None


def test_from_settings_builds_an_expander_with_the_variant_count_when_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY", "true")
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY_VARIANTS", "2")

    expander = QueryExpander.from_settings(Settings())

    assert expander is not None
    assert expander.variants == 2


async def test_a_reply_the_parser_refuses_is_unavailable_and_its_text_is_never_logged_or_chained(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`with_structured_output` parses inside `ainvoke`: the real parser raises `OutputParserException` with the model's raw text in it."""
    raw = "a wording the parser quotes back"
    model = FakeStructuredModel(error=OutputParserException(f"Failed to parse: {raw}"))

    with caplog.at_level("DEBUG"), pytest.raises(QueryExpansionUnavailable) as caught:
        await QueryExpander(model, 3).expand(QUESTION)

    assert caught.value.__cause__ is None
    assert [message for message in caplog.messages if raw in message] == []
    assert [message.split(":")[0] for message in caplog.messages] == ["query expansion"]
