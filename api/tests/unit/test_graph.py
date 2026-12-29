"""The chat turn graph with fake collaborators: the corrective loop, the "not found" end, failures and an abandoned turn. Task: RAG-6.10 (ADR-148)."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace

import httpx
import pytest
from utils.chat import CHUNK, FakeModel
from utils.corrective import (
    FakeGrader,
    FakeReformulator,
    FakeStructuredModel,
    ScriptedRetriever,
)
from utils.memory_recall import FakeMemoryRecall, memory_of
from utils.query_rewriter import FakeQueryRewriter

from app.core.errors import ServiceUnavailableError
from app.graph.graph import GraphBuilder, TurnEvent
from app.graph.state import ChunksEvent, TokenEvent, TurnContext
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import (
    ChunkGrader,
    ChunkGradeUnavailable,
)
from app.services.retrievals.corrective.query_reformulator import (
    QueryReformulationUnavailable,
)

QUESTION = "How do I apply a guard to one controller?"
OTHER = "NestJS UseGuards decorator controller"
FIRST = replace(CHUNK, chunk_id="first", content="Pipes validate input.")
SECOND = replace(CHUNK, chunk_id="second", content="Use @UseGuards() on the class.")
GRAPH = GraphBuilder.build()


class SignalObserver:
    """An observer that sets `started` when the model is about to be asked."""

    def __init__(self, started: asyncio.Event) -> None:
        self._started = started

    def searching(self) -> None:
        return None

    def recalled(self, memories: Sequence[Memory], seconds: float) -> None:
        return None

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        return None

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        self._started.set()


class RecordingObserver:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def searching(self) -> None:
        self.calls.append("searching")

    def recalled(self, memories: Sequence[Memory], seconds: float) -> None:
        self.calls.append(f"recalled:{len(memories)}")

    def retrieved(self, chunks: Sequence[RetrievedChunk], attempts: int) -> None:
        self.calls.append(f"retrieved:{len(chunks)}:{attempts}")

    def generating(self, question: str, chunks: Sequence[RetrievedChunk]) -> None:
        self.calls.append("generating")


def context(
    retriever: ScriptedRetriever,
    model: FakeModel,
    grader: FakeGrader | ChunkGrader,
    reformulator: FakeReformulator | None = None,
    rewriter: FakeQueryRewriter | None = None,
) -> TurnContext:
    chat = ChatService(
        retriever, model, top_k=3, max_distance=0.5, query_rewriter=rewriter
    )
    return TurnContext(chat, grader, reformulator or FakeReformulator([OTHER]))


async def collect(
    ctx: TurnContext, history: Sequence[StoredTurn] = ()
) -> list[TurnEvent]:
    return [event async for event in GraphBuilder.run(GRAPH, QUESTION, history, ctx)]


def text(events: Sequence[TurnEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, TokenEvent))


async def test_a_search_the_grader_accepts_is_answered_from_with_one_search_and_one_grade() -> (
    None
):
    retriever = ScriptedRetriever({QUESTION: [SECOND]})
    grader = FakeGrader([True])
    reformulator = FakeReformulator([OTHER])
    ctx = context(retriever, FakeModel(["Use ", "guards."]), grader, reformulator)

    events = await collect(ctx)

    assert events == [
        ChunksEvent([SECOND], 1),
        TokenEvent("Use "),
        TokenEvent("guards."),
    ]
    assert (retriever.queries, len(grader.calls), reformulator.calls) == (
        [QUESTION],
        1,
        [],
    )


async def test_a_rejected_search_is_redone_with_the_reformulation_and_then_answered() -> (
    None
):
    retriever = ScriptedRetriever({QUESTION: [FIRST], OTHER: [SECOND]})
    grader = FakeGrader([False, True])
    model = FakeModel(["Use guards."])
    ctx = context(retriever, model, grader)

    events = await collect(ctx)

    assert retriever.queries == [QUESTION, OTHER]
    assert events[0] == ChunksEvent([SECOND], 2)
    assert grader.calls == [(QUESTION, ["first"]), (QUESTION, ["second"])]
    prompt = "\n".join(message.text for message in model.calls[0])
    assert "Use @UseGuards() on the class." in prompt
    assert "Pipes validate input." not in prompt


async def test_every_attempt_rejected_ends_as_not_found_after_exactly_the_retries_allowed_plus_one_searches() -> (
    None
):
    retriever = ScriptedRetriever(
        {QUESTION: [FIRST], "r1": [FIRST], "r2": [FIRST], "r3": [FIRST]}
    )
    grader = FakeGrader([False], max_retries=2)
    model = FakeModel(["must not be asked"])
    ctx = context(retriever, model, grader, FakeReformulator(["r1", "r2", "r3"]))

    events = await collect(ctx)

    assert events == [ChunksEvent([], 3), TokenEvent(NOT_FOUND_TEXT)]
    assert retriever.queries == [QUESTION, "r1", "r2"]
    assert model.calls == []


async def test_a_reformulation_that_repeats_a_query_ends_the_loop_as_not_found() -> (
    None
):
    retriever = ScriptedRetriever({QUESTION: [FIRST]})
    ctx = context(
        retriever,
        FakeModel(["x"]),
        FakeGrader([False]),
        FakeReformulator([QUESTION.upper()]),
    )

    events = await collect(ctx)

    assert events == [ChunksEvent([], 1), TokenEvent(NOT_FOUND_TEXT)]
    assert retriever.queries == [QUESTION]


async def test_an_empty_search_is_a_rejected_attempt_and_the_model_is_not_asked_to_grade() -> (
    None
):
    judge = FakeStructuredModel({"relevant": True})
    ctx = context(
        ScriptedRetriever({}),
        FakeModel(["x"]),
        ChunkGrader(judge, 1),
        FakeReformulator(["r1"]),
    )

    events = await collect(ctx)

    assert events == [ChunksEvent([], 2), TokenEvent(NOT_FOUND_TEXT)]
    assert judge.prompts == []


async def test_with_the_technique_off_a_search_is_answered_and_nothing_is_graded_or_reformulated() -> (
    None
):
    judge = FakeStructuredModel({"relevant": False})
    reformulator = FakeReformulator([OTHER])
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST]}),
        FakeModel(["Pipes."]),
        ChunkGrader(None, 0),
        reformulator,
    )

    events = await collect(ctx)

    assert events == [ChunksEvent([FIRST], 1), TokenEvent("Pipes.")]
    assert (judge.prompts, reformulator.calls) == ([], [])


async def test_with_the_technique_off_an_empty_search_is_the_fixed_answer_and_the_model_is_not_called() -> (
    None
):
    model = FakeModel(["x"])
    ctx = context(ScriptedRetriever({}), model, ChunkGrader(None, 0))

    events = await collect(ctx)

    assert events == [ChunksEvent([], 1), TokenEvent(NOT_FOUND_TEXT)]
    assert model.calls == []


async def test_a_model_that_says_nothing_gives_the_fixed_answer_and_never_a_blank_one() -> (
    None
):
    ctx = context(
        ScriptedRetriever({QUESTION: [SECOND]}), FakeModel([""]), FakeGrader([True])
    )

    assert text(await collect(ctx)) == NOT_FOUND_TEXT


async def test_the_rewrite_runs_once_and_the_reformulator_starts_from_the_standalone_form() -> (
    None
):
    retriever = ScriptedRetriever({"standalone": [FIRST], OTHER: [SECOND]})
    rewriter = FakeQueryRewriter("standalone")
    reformulator = FakeReformulator([OTHER])
    ctx = context(
        retriever,
        FakeModel(["ok"]),
        FakeGrader([False, True]),
        reformulator,
        rewriter,
    )

    await collect(ctx, [StoredTurn("What is a guard?", "A guard decides access.")])

    assert len(rewriter.calls) == 1
    assert retriever.queries == ["standalone", OTHER]
    assert reformulator.calls == [("standalone", ["standalone"])]


async def test_the_observer_hears_the_search_start_once_then_the_chunks_then_the_model() -> (
    None
):
    observer = RecordingObserver()
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST], OTHER: [SECOND]}),
        FakeModel(["ok"]),
        FakeGrader([False, True]),
    )
    ctx.observer = observer

    await collect(ctx)

    assert observer.calls == ["searching", "retrieved:1:2", "generating"]


async def test_a_grader_that_cannot_answer_is_unavailable_with_no_fallback() -> None:
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST]}),
        FakeModel(["x"]),
        FakeGrader([True], error=ChunkGradeUnavailable()),
    )

    with pytest.raises(ServiceUnavailableError):
        await collect(ctx)


async def test_a_reformulator_that_cannot_answer_is_unavailable_with_no_fallback() -> (
    None
):
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST]}),
        FakeModel(["x"]),
        FakeGrader([False]),
        FakeReformulator([OTHER], error=QueryReformulationUnavailable()),
    )

    with pytest.raises(ServiceUnavailableError):
        await collect(ctx)


async def test_a_search_that_fails_is_unavailable() -> None:
    class Broken:
        async def search(self, question: str, k: int) -> list[RetrievedChunk]:
            raise ServiceUnavailableError

    chat = ChatService(Broken(), FakeModel(["x"]), top_k=3, max_distance=0.5)
    ctx = TurnContext(chat, FakeGrader([True]), FakeReformulator([OTHER]))

    with pytest.raises(ServiceUnavailableError):
        await collect(ctx)


async def test_a_model_that_fails_midway_ends_in_unavailable_after_the_pieces_it_gave() -> (
    None
):
    ctx = context(
        ScriptedRetriever({QUESTION: [SECOND]}),
        FakeModel(["Use "], error=httpx.ConnectError("down")),
        FakeGrader([True]),
    )
    run = GraphBuilder.run(GRAPH, QUESTION, [], ctx)

    assert await anext(run) == ChunksEvent([SECOND], 1)
    assert await anext(run) == TokenEvent("Use ")
    with pytest.raises(ServiceUnavailableError):
        await anext(run)


async def test_reaching_the_recursion_limit_is_an_error_and_never_the_refusal_of_a_healthy_turn(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(GraphBuilder, "recursion_limit", staticmethod(lambda _: 3))
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST], "r1": [FIRST], "r2": [FIRST]}),
        FakeModel(["x"]),
        FakeGrader([False]),
        FakeReformulator(["r1", "r2"]),
    )

    with caplog.at_level(logging.ERROR), pytest.raises(ServiceUnavailableError):
        await collect(ctx)

    assert "GraphRecursionError" in caplog.text
    assert QUESTION not in caplog.text


async def test_a_turn_abandoned_while_the_model_answers_stops_the_model() -> None:
    gate = asyncio.Event()
    model = FakeModel(["a", "b", "c"], gate=gate)
    ctx = context(ScriptedRetriever({QUESTION: [SECOND]}), model, FakeGrader([True]))
    run = GraphBuilder.run(GRAPH, QUESTION, [], ctx)

    assert await anext(run) == ChunksEvent([SECOND], 1)
    assert await anext(run) == TokenEvent("a")
    # What the route's cleanup does when the client leaves: set the event, with no await.
    ctx.stop.set()
    gate.set()
    with pytest.raises(StopAsyncIteration):
        await anext(run)

    async with asyncio.timeout(2):
        await model.closed_event.wait()


async def test_a_turn_abandoned_while_the_model_is_between_two_pieces_ends_and_closes_its_stream() -> (
    None
):
    model = FakeModel(["a", "b"], gate=asyncio.Event())  # never set: held after "a"
    ctx = context(ScriptedRetriever({QUESTION: [SECOND]}), model, FakeGrader([True]))
    run = GraphBuilder.run(GRAPH, QUESTION, [], ctx)
    assert await anext(run) == ChunksEvent([SECOND], 1)
    assert await anext(run) == TokenEvent("a")

    ctx.stop.set()

    async with asyncio.timeout(2):
        with pytest.raises(StopAsyncIteration):
            await anext(run)
        await model.closed_event.wait()


async def test_leaving_the_stream_early_sets_stop_before_anything_is_awaited() -> None:
    gate = asyncio.Event()
    model = FakeModel(["a", "b"], gate=gate)
    ctx = context(ScriptedRetriever({QUESTION: [SECOND]}), model, FakeGrader([True]))
    run = GraphBuilder.run(GRAPH, QUESTION, [], ctx)
    await anext(run)
    await anext(run)

    await run.aclose()

    assert ctx.stop.is_set() is True
    async with asyncio.timeout(2):
        await model.closed_event.wait()


async def test_a_consumer_that_is_cancelled_still_sets_stop() -> None:
    started = asyncio.Event()
    ctx = context(
        ScriptedRetriever({QUESTION: [SECOND]}),
        FakeModel(["a", "b"], gate=asyncio.Event()),
        FakeGrader([True]),
    )
    ctx.observer = SignalObserver(started)

    async def consume() -> None:
        async for _ in GraphBuilder.run(GRAPH, QUESTION, [], ctx):
            pass

    task = asyncio.create_task(consume())
    async with asyncio.timeout(2):
        await started.wait()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)

    assert ctx.stop.is_set() is True


async def test_a_turn_abandoned_while_the_grader_works_searches_and_reformulates_no_more() -> (
    None
):
    retriever = ScriptedRetriever({QUESTION: [FIRST], OTHER: [SECOND]})
    grader = FakeGrader([False])
    reformulator = FakeReformulator([OTHER])
    ctx = context(retriever, FakeModel(["x"]), grader, reformulator)
    grader.on_call = ctx.stop.set

    events = await collect(ctx)

    assert events == [ChunksEvent([], 1), TokenEvent(NOT_FOUND_TEXT)]
    assert (retriever.queries, reformulator.calls) == ([QUESTION], [])


def test_the_recursion_limit_grows_with_the_retries_allowed() -> None:
    assert [GraphBuilder.recursion_limit(n) for n in (0, 1, 3)] == [8, 11, 17]


async def test_the_observer_hears_the_recalled_memories_before_the_search() -> None:
    observer = RecordingObserver()
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST]}), FakeModel(["ok"]), FakeGrader([True])
    )
    ctx.observer = observer
    ctx.account_id = "acct"
    ctx.memory_recall = FakeMemoryRecall([memory_of("The user uses Prisma.")])

    await collect(ctx)

    assert observer.calls == ["recalled:1", "searching", "retrieved:1:1", "generating"]


async def test_a_turn_that_recalls_nothing_reports_no_recall() -> None:
    observer = RecordingObserver()
    ctx = context(
        ScriptedRetriever({QUESTION: [FIRST]}), FakeModel(["ok"]), FakeGrader([True])
    )
    ctx.observer = observer
    ctx.account_id = "acct"
    ctx.memory_recall = FakeMemoryRecall([])

    await collect(ctx)

    assert observer.calls == ["searching", "retrieved:1:1", "generating"]
