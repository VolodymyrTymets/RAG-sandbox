"""`PromptBudget`: what the earlier turns may take, and whether the answering prompt fits the context. Task: RAG-6.12 (ADR-150)."""

import logging

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from app.config import Settings
from app.graph.memory.summarize.utils.token_budget import (
    REWRITE_REPLY_TOKENS,
    PromptBudget,
)
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import build_messages
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter

BUDGET = PromptBudget(
    num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
)
QUESTION_TEXT = "THE TEXT OF A QUESTION"


def turn(number: int, size: int = 40) -> StoredTurn:
    return StoredTurn(f"q{number} " + "x" * size, f"a{number} " + "y" * size)


def full_chunk(number: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"c{number}",
        source_path=f"guards/file{number}.md",
        headings=("Guards", "Binding guards"),
        content="z" * 1000,
        distance=0.1,
    )


def test_the_budget_is_read_from_the_settings() -> None:
    assert PromptBudget.from_settings(Settings()) == BUDGET


def test_a_text_costs_about_a_quarter_of_its_characters_and_a_few_for_the_message() -> (
    None
):
    # An estimate, not the tokenizer of qwen3: the bounds say how it reads, not the library's exact arithmetic.
    assert 100 < PromptBudget.count_text("a" * 400) <= 110
    one = PromptBudget.count([HumanMessage("b" * 40)])
    both = PromptBudget.count([SystemMessage("a" * 40), HumanMessage("b" * 40)])
    assert both > one + 10


def test_the_history_allowance_is_the_budget_when_the_context_has_room() -> None:
    assert BUDGET.history_allowance("a short prompt") == 1500


def test_the_history_allowance_is_what_the_context_has_left_when_the_prompt_is_big() -> (
    None
):
    fixed = "w" * 12000

    assert (
        BUDGET.history_allowance(fixed)
        == 4096 - PromptBudget.count_text(fixed) - REWRITE_REPLY_TOKENS
    )


def test_the_history_allowance_is_never_below_zero() -> None:
    assert BUDGET.history_allowance("w" * 40000) == 0


def test_the_summary_allowance_leaves_room_for_the_instructions_the_old_summary_and_the_new_one() -> (
    None
):
    instructions = "i" * 400
    old = "s" * 800

    assert BUDGET.summary_allowance(instructions, old) == (
        4096
        - PromptBudget.count_text(instructions)
        - PromptBudget.count_text(old)
        - 300
    )


def test_the_summary_allowance_is_never_below_zero() -> None:
    assert BUDGET.summary_allowance("i" * 40000, "") == 0


def test_every_turn_that_fits_is_kept_in_order() -> None:
    turns = [turn(1), turn(2), turn(3)]

    assert PromptBudget.trim_turns(turns, 1500) == turns


def test_the_oldest_whole_turns_go_first_when_they_do_not_fit() -> None:
    turns = [turn(n, size=400) for n in range(1, 6)]  # about 206 tokens a turn

    kept = PromptBudget.trim_turns(turns, 450)

    assert kept == turns[-2:]


def test_a_turn_bigger_than_the_allowance_is_dropped_and_not_cut() -> None:
    small, huge = turn(1), turn(2, size=8000)

    assert PromptBudget.trim_turns([small, huge], 300) == []
    assert PromptBudget.trim_turns([huge, small], 300) == [small]


def test_nothing_is_kept_with_no_allowance() -> None:
    assert PromptBudget.trim_turns([turn(1)], 0) == []


def test_three_large_kept_turns_are_trimmed_to_the_budget() -> None:
    # Three turns of about 900 tokens each against the 1500 of the budget: only the newest fits.
    turns = [turn(n, size=1800) for n in range(1, 4)]

    kept = PromptBudget.trim_turns(turns, BUDGET.history_budget)

    assert kept == turns[-1:]


def test_an_answer_is_counted_at_its_limit_when_a_limit_is_given() -> None:
    long_answer = StoredTurn("q", "a" * 4000)

    assert PromptBudget.trim_turns([long_answer], 120) == []
    assert PromptBudget.trim_turns([long_answer], 120, answer_limit=40) == [long_answer]


def test_the_turns_returned_are_the_stored_ones_not_copies() -> None:
    turns = [turn(1), turn(2)]

    kept = PromptBudget.trim_turns(turns, 1500, answer_limit=10)

    assert [id(item) for item in kept] == [id(item) for item in turns]


def test_five_full_chunks_and_a_long_question_fit_the_context_without_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    messages = build_messages(
        "q" * 2000, [full_chunk(number) for number in range(1, 6)]
    )

    with caplog.at_level(logging.WARNING):
        fits = BUDGET.check_answer(messages)

    assert (fits, caplog.records) == (True, [])


def test_an_oversized_prompt_logs_one_warning_with_numbers_and_never_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    messages = build_messages(QUESTION_TEXT + "q" * 14000, [full_chunk(1)])

    with caplog.at_level(logging.WARNING):
        fits = BUDGET.check_answer(messages)

    assert fits is False
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "4096" in caplog.text and "1000" in caplog.text
    assert QUESTION_TEXT not in caplog.text and "zzzz" not in caplog.text


def test_the_oldest_whole_turns_that_fit_are_taken() -> None:
    turns = [turn(n, size=400) for n in range(1, 6)]  # about 206 tokens a turn

    assert PromptBudget.take_oldest(turns, 450) == 2
    assert PromptBudget.take_oldest(turns, 100_000) == 5


def test_no_turn_is_taken_when_the_first_does_not_fit() -> None:
    assert PromptBudget.take_oldest([turn(1, size=8000)], 300) == 0
    assert PromptBudget.take_oldest([turn(1)], 0) == 0


def test_the_answers_are_counted_at_their_limit_when_taking_the_oldest() -> None:
    long_answer = StoredTurn("q", "a" * 4000)

    assert PromptBudget.take_oldest([long_answer], 120) == 0
    assert PromptBudget.take_oldest([long_answer], 120, answer_limit=40) == 1


def test_the_rewrite_prompt_with_the_most_memories_the_defaults_allow_fits_the_context() -> (
    None
):
    # RAG-6.13: 5 recalled memories of 300 characters each, a long question and the summary the budget allows, on top of the turns it leaves room for.
    settings = Settings()
    budget = PromptBudget.from_settings(settings)
    memories = ["m" * settings.memory_text_limit] * settings.memory_recall_limit
    question = "q" * 2000
    summary = "s" * settings.chat_summary_max_tokens * 4
    fixed = QueryRewriter.build_prompt(question, [], summary, memories)

    allowance = budget.history_allowance(fixed)

    assert budget.count_text(fixed) + allowance + 200 <= settings.chat_num_ctx
