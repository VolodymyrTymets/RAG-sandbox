"""ChatService with a fake retriever and a fake model. Task: RAG-4.2."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import replace

import httpx
import pytest
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.query_rewriter import FakeQueryRewriter

from app.core.errors import ServiceUnavailableError
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.chat_sources import SourceEntry
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.query_rewriting.query_rewriter import (
    QueryRewriteUnavailable,
)

QUESTION = "a question that must stay out of the logs"


def service(model: FakeModel, retriever: FakeRetriever | None = None) -> ChatService:
    return ChatService(
        retriever or FakeRetriever([CHUNK]), model, top_k=3, max_distance=0.5
    )


async def collect(stream: AsyncGenerator[str]) -> list[str]:
    return [piece async for piece in stream]


async def test_retrieve_asks_for_the_configured_number_of_chunks() -> None:
    retriever = FakeRetriever([CHUNK])

    chunks = await service(FakeModel([]), retriever).retrieve(QUESTION)

    assert (chunks, retriever.calls) == ([CHUNK], [(QUESTION, 3)])


def chunk_at(distance: float) -> RetrievedChunk:
    return replace(CHUNK, chunk_id=f"c-{distance}", distance=distance)


@pytest.mark.parametrize(
    ("distances", "kept"),
    [
        pytest.param([0.51, 0.6], 0, id="nearest beyond the limit"),
        pytest.param([0.5], 1, id="exactly the limit"),
        pytest.param([0.2, 0.9], 2, id="a far second one stays"),
        pytest.param([], 0, id="no chunk"),
    ],
)
async def test_only_the_nearest_chunk_decides_whether_anything_is_relevant(
    distances: list[float], kept: int
) -> None:
    chunks = [chunk_at(distance) for distance in distances]

    found = await service(FakeModel([]), FakeRetriever(chunks)).retrieve(QUESTION)

    assert found == chunks[:kept]


@pytest.mark.parametrize(
    ("distances", "kept"),
    [
        pytest.param([0.9, 0.3], 2, id="a near chunk after a far first one answers"),
        pytest.param([0.6, 0.9, 0.2], 3, id="the nearest is last"),
        pytest.param([0.9, 0.7, 0.51], 0, id="every chunk beyond the limit refuses"),
    ],
)
async def test_the_nearest_of_the_list_decides_even_when_it_is_not_first(
    distances: list[float], kept: int
) -> None:
    """RAG-6.1 (ADR-134): hybrid search returns chunks in fused order, so the first is not always the nearest."""
    chunks = [chunk_at(distance) for distance in distances]

    found = await service(FakeModel([]), FakeRetriever(chunks)).retrieve(QUESTION)

    assert found == chunks[:kept]


async def test_the_log_of_a_refusal_names_the_nearest_distance_of_the_list(
    caplog: pytest.LogCaptureFixture,
) -> None:
    retriever = FakeRetriever([chunk_at(0.9), chunk_at(0.6)])

    with caplog.at_level(logging.DEBUG):
        await service(FakeModel([]), retriever).retrieve(QUESTION)

    assert "0.600" in caplog.text
    assert "0.900" not in caplog.text


async def test_refusing_by_distance_logs_the_distance_and_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    retriever = FakeRetriever([chunk_at(0.75)])

    with caplog.at_level(logging.DEBUG):
        await service(FakeModel([]), retriever).retrieve(QUESTION)

    assert "0.750" in caplog.text
    assert QUESTION not in caplog.text
    assert CHUNK.content not in caplog.text


async def test_the_pieces_come_out_in_order_and_empty_ones_are_skipped() -> None:
    model = FakeModel(["A guard", "", " decides", ""])

    pieces = await collect(service(model).stream_answer(QUESTION, [CHUNK]))

    assert pieces == ["A guard", " decides"]


async def test_the_model_gets_the_question_and_the_chunk_text() -> None:
    model = FakeModel(["ok"])

    await collect(service(model).stream_answer(QUESTION, [CHUNK]))

    (messages,) = model.calls
    assert messages[-1].content == QUESTION
    assert "Guards decide access." in str(messages[0].content)


async def test_the_first_piece_arrives_before_the_model_has_finished() -> None:
    gate = asyncio.Event()
    stream = service(FakeModel(["first", "second"], gate=gate)).stream_answer(
        QUESTION, [CHUNK]
    )

    # The model is held after its first piece, so this only returns if pieces are passed on as they come.
    first = await asyncio.wait_for(anext(stream), timeout=1)
    gate.set()
    rest = await collect(stream)

    assert [first, *rest] == ["first", "second"]


async def test_no_chunk_gives_the_not_found_text_and_never_calls_the_model() -> None:
    model = FakeModel(["must not be used"])

    pieces = await collect(service(model).stream_answer(QUESTION, []))

    assert (pieces, model.calls) == ([NOT_FOUND_TEXT], [])


async def test_closing_the_answer_closes_the_model_stream() -> None:
    gate = asyncio.Event()
    model = FakeModel(["first", "second"], gate=gate)
    stream = service(model).stream_answer(QUESTION, [CHUNK])
    await anext(stream)

    await stream.aclose()  # what a disconnecting client causes

    assert model.closed is True


async def test_a_model_that_is_down_is_a_503_and_the_question_is_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel([], error=httpx.ConnectError("refused"))

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await collect(service(model).stream_answer(QUESTION, [CHUNK]))

    assert QUESTION not in caplog.text
    assert CHUNK.content not in caplog.text
    assert "ConnectError" in caplog.text


async def test_an_unexpected_model_error_is_not_turned_into_a_503() -> None:
    model = FakeModel([], error=KeyError("bug"))

    with pytest.raises(KeyError):
        await collect(service(model).stream_answer(QUESTION, [CHUNK]))


def test_the_sources_of_an_answer_come_from_the_chunks_it_was_given() -> None:
    entries = service(FakeModel([])).sources("A guard decides.", [CHUNK])

    assert entries == [SourceEntry("guards.md", ("Guards",))]


async def test_a_model_that_says_nothing_ends_as_not_found_not_as_a_blank_answer() -> (
    None
):
    pieces = await collect(
        service(FakeModel(["", ""])).stream_answer(QUESTION, [CHUNK])
    )

    assert pieces == [NOT_FOUND_TEXT]


TURNS = [StoredTurn("What is a guard?", "A class that decides access.")]


def rewriting_service(rewriter: FakeQueryRewriter) -> ChatService:
    return ChatService(
        FakeRetriever([CHUNK]),
        FakeModel([]),
        top_k=3,
        max_distance=0.5,
        query_rewriter=rewriter,
    )


async def test_without_a_rewriter_the_question_is_searched_as_asked_and_no_history_is_wanted() -> (
    None
):
    chat = service(FakeModel([]))

    assert chat.history_turns == 0
    assert await chat.standalone_question(QUESTION, TURNS) == QUESTION


async def test_the_rewriter_s_turn_count_is_what_the_chat_asks_the_history_for() -> (
    None
):
    assert rewriting_service(FakeQueryRewriter(history_turns=4)).history_turns == 4


async def test_the_rewrite_of_a_follow_up_is_what_the_service_gives_back() -> None:
    rewriter = FakeQueryRewriter("How do I apply a guard to a controller?")

    rewritten = await rewriting_service(rewriter).standalone_question(QUESTION, TURNS)

    assert (rewritten, rewriter.calls) == (
        "How do I apply a guard to a controller?",
        [(QUESTION, TURNS)],
    )


async def test_a_rewriter_that_cannot_answer_is_a_503_with_no_fallback() -> None:
    rewriter = FakeQueryRewriter(error=QueryRewriteUnavailable())

    with pytest.raises(ServiceUnavailableError):
        await rewriting_service(rewriter).standalone_question(QUESTION, TURNS)


async def test_the_summary_reaches_the_rewriter_with_the_turns() -> None:
    rewriter = FakeQueryRewriter()

    await rewriting_service(rewriter).standalone_question(QUESTION, TURNS, "a summary")

    assert (rewriter.calls, rewriter.summaries) == ([(QUESTION, TURNS)], ["a summary"])


async def test_no_summary_is_an_empty_one() -> None:
    rewriter = FakeQueryRewriter()

    await rewriting_service(rewriter).standalone_question(QUESTION, TURNS)

    assert rewriter.summaries == [""]


BUDGET = PromptBudget(
    num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
)


def budgeted(model: FakeModel, budget: PromptBudget | None) -> ChatService:
    return ChatService(
        FakeRetriever([CHUNK]), model, top_k=3, max_distance=0.5, prompt_budget=budget
    )


async def test_a_budget_does_not_change_the_prompt_the_model_is_given(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # RAG-6.12: the budget only checks the answering prompt (P2, P3).
    plain, checked = FakeModel(["ok"]), FakeModel(["ok"])

    await collect(budgeted(plain, None).stream_answer(QUESTION, [CHUNK]))
    with caplog.at_level(logging.WARNING):
        await collect(budgeted(checked, BUDGET).stream_answer(QUESTION, [CHUNK]))

    assert checked.calls == plain.calls
    assert caplog.records == []


async def test_a_prompt_that_does_not_fit_is_still_sent_and_a_warning_names_the_numbers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    model = FakeModel(["ok"])
    small = PromptBudget(
        num_ctx=2048, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
    )
    big = replace(CHUNK, content="z" * 6000)

    with caplog.at_level(logging.WARNING):
        pieces = await collect(budgeted(model, small).stream_answer(QUESTION, [big]))

    assert pieces == ["ok"]
    assert len(model.calls) == 1
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert "2048" in caplog.text and QUESTION not in caplog.text
