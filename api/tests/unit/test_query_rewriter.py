"""`QueryRewriter`: the prompt, the cleaning of the reply, and what an unusable model or reply becomes. Task: RAG-6.4 (ADR-139)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError

from app.config import Settings
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.schemas.chat.chat import MAX_QUESTION_LENGTH
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.retrievals.query_rewriting.query_rewriter import (
    ANSWER_LIMIT,
    QueryRewriter,
    QueryRewriteUnavailable,
    RewriteReply,
)

FOLLOW_UP = "How do I apply it to a single controller?"
TURNS = [
    StoredTurn(
        "What is a guard in NestJS?", "A guard decides whether a request is handled."
    )
]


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


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            "How do I apply a guard to one controller?",
            "How do I apply a guard to one controller?",
        ),
        ("  How do I   apply a guard?  ", "How do I apply a guard?"),
        ("Standalone question: How do I apply a guard?", "How do I apply a guard?"),
        ("Question: How do I apply a guard?", "How do I apply a guard?"),
        ('"How do I apply a guard?"', "How do I apply a guard?"),
        (
            "\nHow do I apply a guard?\nBecause it names the subject.",
            "How do I apply a guard?",
        ),
        ("", ""),
        ("  \n  ", ""),
    ],
    ids=[
        "plain",
        "spaces",
        "label",
        "short-label",
        "quotes",
        "extra-lines",
        "empty",
        "blank",
    ],
)
def test_the_reply_is_cleaned_to_one_line_of_a_question(
    reply: str, expected: str
) -> None:
    assert QueryRewriter.clean(reply) == expected


def test_a_reply_over_the_length_of_a_question_is_cut() -> None:
    assert (
        len(QueryRewriter.clean("q" * (MAX_QUESTION_LENGTH + 500)))
        == MAX_QUESTION_LENGTH
    )


def test_a_stored_answer_over_the_limit_is_cut_in_the_conversation() -> None:
    conversation = QueryRewriter.conversation(
        [StoredTurn("q", "a" * (ANSWER_LIMIT + 100))]
    )

    assert conversation == "User: q\nAssistant: " + "a" * ANSWER_LIMIT


async def test_the_prompt_holds_the_turns_and_the_question_and_nothing_else() -> None:
    model = FakeStructuredModel(
        RewriteReply(question="How do I apply a guard to one controller?")
    )

    await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)

    assert model.prompts == [
        QueryRewriter.PROMPT.format(
            history="User: What is a guard in NestJS?\nAssistant: A guard decides whether a request is handled.",
            question=FOLLOW_UP,
        )
    ]


async def test_only_the_last_turns_are_given_to_the_model() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))
    turns = [StoredTurn(f"q{n}", f"a{n}") for n in range(1, 5)]

    await QueryRewriter(model, 2).rewrite(FOLLOW_UP, turns)

    assert "q2" not in model.prompts[0]
    assert "User: q3\nAssistant: a3\nUser: q4\nAssistant: a4" in model.prompts[0]


async def test_a_valid_reply_comes_back_cleaned() -> None:
    model = FakeStructuredModel(
        RewriteReply(question='"How do I apply a guard to one controller?"')
    )

    assert (
        await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)
        == "How do I apply a guard to one controller?"
    )


async def test_a_reply_as_a_dict_is_read_too() -> None:
    model = FakeStructuredModel({"question": "How do I apply a guard?"})

    assert (
        await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)
        == "How do I apply a guard?"
    )


async def test_with_no_model_the_question_comes_back_and_nothing_is_called() -> None:
    rewriter = QueryRewriter(None, 3)

    assert rewriter.history_turns == 0
    assert await rewriter.rewrite(FOLLOW_UP, TURNS) == FOLLOW_UP


async def test_with_no_earlier_turn_the_question_comes_back_and_the_model_is_not_called() -> (
    None
):
    model = FakeStructuredModel(RewriteReply(question="never used"))

    assert await QueryRewriter(model, 3).rewrite(FOLLOW_UP, []) == FOLLOW_UP
    assert model.prompts == []


def test_the_rewriter_of_the_settings_does_nothing_while_the_setting_is_off() -> None:
    assert QueryRewriter.from_settings(Settings()).history_turns == 0


def test_the_rewriter_of_the_settings_reads_the_configured_turns_when_on() -> None:
    settings = Settings(chat_query_rewrite=True, chat_rewrite_history_turns=4)

    assert QueryRewriter.from_settings(settings).history_turns == 4


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError("down"),
        ResponseError("model not loaded", 500),
        httpx.ConnectError("no route"),
        OutputParserException("not json: SECRET QUESTION TEXT"),
    ],
    ids=["refused", "ollama-error", "http-error", "unparsable"],
)
async def test_a_model_that_fails_is_unavailable(error: Exception) -> None:
    model = FakeStructuredModel(error=error)

    with pytest.raises(QueryRewriteUnavailable):
        await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)


@pytest.mark.parametrize(
    "reply",
    [{"unexpected": 1}, None, RewriteReply(question="  \n ")],
    ids=["wrong-shape", "none", "blank"],
)
async def test_a_reply_without_a_usable_question_is_unavailable(reply: object) -> None:
    model = FakeStructuredModel(reply)

    with pytest.raises(QueryRewriteUnavailable):
        await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)


async def test_a_failure_is_logged_by_its_class_and_never_with_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeStructuredModel(
        error=OutputParserException("raw: SECRET QUESTION TEXT")
    )

    with caplog.at_level(logging.WARNING), pytest.raises(QueryRewriteUnavailable):
        await QueryRewriter(model, 3).rewrite(FOLLOW_UP, TURNS)

    assert "OutputParserException" in caplog.text
    for text in ("SECRET QUESTION TEXT", FOLLOW_UP, "What is a guard"):
        assert text not in caplog.text


BUDGET = PromptBudget(
    num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
)
SUMMARY = "The user asked about interceptors and @UseInterceptors()."


async def test_a_budget_that_everything_fits_leaves_the_prompt_as_it_was() -> None:
    # RAG-6.12: with no summary and room enough the prompt has the bytes of ADR-139, so the multi-turn eval stays comparable.
    model = FakeStructuredModel(RewriteReply(question="standalone"))
    turns = [StoredTurn(f"q{n}", f"a{n}") for n in range(1, 6)]

    await QueryRewriter(model, 3, BUDGET).rewrite(FOLLOW_UP, turns)

    assert model.prompts == [
        QueryRewriter.PROMPT.format(
            history="User: q3\nAssistant: a3\nUser: q4\nAssistant: a4\nUser: q5\nAssistant: a5",
            question=FOLLOW_UP,
        )
    ]


async def test_the_answers_are_still_cut_to_the_limit_with_a_budget() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))

    await QueryRewriter(model, 3, BUDGET).rewrite(
        FOLLOW_UP, [StoredTurn("q", "a" * (ANSWER_LIMIT + 100))]
    )

    assert "a" * ANSWER_LIMIT + "\nFollow-up" in model.prompts[0]
    assert "a" * (ANSWER_LIMIT + 1) not in model.prompts[0]


async def test_a_summary_goes_in_front_of_the_conversation() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))

    await QueryRewriter(model, 3, BUDGET).rewrite(FOLLOW_UP, TURNS, SUMMARY)

    assert model.prompts == [
        QueryRewriter.PROMPT_WITH_SUMMARY.format(
            summary=SUMMARY,
            history="User: What is a guard in NestJS?\nAssistant: A guard decides whether a request is handled.",
            question=FOLLOW_UP,
        )
    ]
    assert model.prompts[0].index("Summary of earlier") < model.prompts[0].index(
        "Conversation:"
    )


async def test_the_oldest_turns_are_left_out_when_the_budget_is_small() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))
    small = PromptBudget(
        num_ctx=4096, answer_reserve=1000, history_budget=120, summary_max_tokens=300
    )
    turns = [StoredTurn(f"q{n} " + "x" * 200, "a" * 100) for n in range(1, 4)]

    await QueryRewriter(model, 3, small).rewrite(FOLLOW_UP, turns)

    assert "q1 " not in model.prompts[0]
    assert "q3 " in model.prompts[0]


async def test_with_every_turn_too_big_and_no_summary_the_model_is_not_asked() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))
    tiny = PromptBudget(
        num_ctx=4096, answer_reserve=1000, history_budget=100, summary_max_tokens=300
    )

    rewritten = await QueryRewriter(model, 3, tiny).rewrite(
        FOLLOW_UP, [StoredTurn("q" * 2000, "a")]
    )

    assert (rewritten, model.prompts) == (FOLLOW_UP, [])


async def test_a_summary_alone_is_enough_to_ask_the_model() -> None:
    model = FakeStructuredModel(RewriteReply(question="standalone"))
    tiny = PromptBudget(
        num_ctx=4096, answer_reserve=1000, history_budget=100, summary_max_tokens=300
    )

    await QueryRewriter(model, 3, tiny).rewrite(
        FOLLOW_UP, [StoredTurn("q" * 2000, "a")], SUMMARY
    )

    assert SUMMARY in model.prompts[0]
    assert "q" * 2000 not in model.prompts[0]


async def test_with_no_turn_and_no_summary_the_model_is_not_called_even_with_a_budget() -> (
    None
):
    model = FakeStructuredModel(RewriteReply(question="standalone"))

    assert await QueryRewriter(model, 3, BUDGET).rewrite(FOLLOW_UP, []) == FOLLOW_UP
    assert model.prompts == []


def test_the_rewriter_of_the_settings_carries_the_budget_of_the_settings() -> None:
    rewriter = QueryRewriter.from_settings(Settings(chat_query_rewrite=True))

    assert rewriter.budget == BUDGET
