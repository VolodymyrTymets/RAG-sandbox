"""`GraphSearcher` with the real turn graph and fake collaborators: the chunks the loop ends with, and no wait for the answer. Task: RAG-6.10.a."""

import asyncio
from dataclasses import replace

import pytest
from utils.chat import CHUNK, FakeModel
from utils.corrective import FakeGrader, FakeReformulator, ScriptedRetriever

from app.graph.graph import GraphBuilder
from app.services.chat.chat import ChatService
from app.services.eval.graph_searcher import GraphSearcher

QUESTION = "How do I apply a guard to one controller?"
OTHER = "NestJS UseGuards decorator controller"
FIRST = replace(CHUNK, chunk_id="first", content="Pipes validate input.")
SECOND = replace(CHUNK, chunk_id="second", content="Use @UseGuards() on the class.")
TOP_K = 3
GRAPH = GraphBuilder.build()


def searcher(
    retriever: ScriptedRetriever,
    grader: FakeGrader,
    model: FakeModel | None = None,
    reformulator: FakeReformulator | None = None,
) -> GraphSearcher:
    chat = ChatService(
        retriever, model or FakeModel(["answer"]), top_k=TOP_K, max_distance=0.5
    )
    return GraphSearcher(
        GRAPH, chat, grader, reformulator or FakeReformulator([OTHER]), TOP_K
    )


async def test_the_chunks_of_an_accepted_search_are_returned() -> None:
    found = searcher(ScriptedRetriever({QUESTION: [SECOND]}), FakeGrader([True]))

    assert await found.search(QUESTION, TOP_K) == [SECOND]


async def test_a_rejected_search_is_redone_and_the_second_set_is_returned() -> None:
    retriever = ScriptedRetriever({QUESTION: [FIRST], OTHER: [SECOND]})
    found = searcher(retriever, FakeGrader([False, True]))

    assert await found.search(QUESTION, TOP_K) == [SECOND]
    assert retriever.queries == [QUESTION, OTHER]


async def test_a_turn_that_ends_not_found_returns_no_chunk() -> None:
    found = searcher(
        ScriptedRetriever({QUESTION: [FIRST], OTHER: [FIRST]}),
        FakeGrader([False]),
    )

    assert await found.search(QUESTION, TOP_K) == []


async def test_the_answering_model_is_closed_without_waiting_for_its_answer() -> None:
    model = FakeModel(["a", "b"], gate=asyncio.Event())  # never set: held after "a"
    found = searcher(ScriptedRetriever({QUESTION: [SECOND]}), FakeGrader([True]), model)

    chunks = await found.search(QUESTION, TOP_K)

    async with asyncio.timeout(2):
        await model.closed_event.wait()
    assert (chunks, model.closed) == ([SECOND], True)


async def test_a_k_other_than_the_chats_is_refused() -> None:
    found = searcher(ScriptedRetriever({}), FakeGrader([True]))

    with pytest.raises(ValueError, match="k=3"):
        await found.search(QUESTION, TOP_K + 1)


async def test_unanswered_counts_the_questions_that_end_with_no_chunk() -> None:
    found = searcher(
        ScriptedRetriever({QUESTION: [SECOND]}),
        FakeGrader([True]),
    )

    assert await found.unanswered([QUESTION, "an empty search", "another"]) == 2
