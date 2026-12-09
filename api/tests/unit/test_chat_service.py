"""ChatService with a fake retriever and a fake model. Task: RAG-4.2."""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator

import httpx
import pytest
from langchain_core.messages import AIMessageChunk, BaseMessage

from app.core.errors import ServiceUnavailableError
from app.services.chat import ChatService
from app.services.chat_prompt import NOT_FOUND_TEXT
from app.services.retrieval import RetrievedChunk

QUESTION = "a question that must stay out of the logs"
CHUNK = RetrievedChunk("c1", "guards.md", ("Guards",), "Guards decide access.")


class FakeRetriever:
    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        self.chunks = chunks
        self.calls: list[tuple[str, int]] = []

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        self.calls.append((question, k))
        return self.chunks


class FakeModel:
    """Streams `pieces`, then raises `error` if given; `gate` holds the stream after the first piece."""

    def __init__(
        self,
        pieces: list[str],
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
    ) -> None:
        self.pieces = pieces
        self.error = error
        self.gate = gate
        self.calls: list[list[BaseMessage]] = []
        self.closed = False

    async def astream(self, input: list[BaseMessage]) -> AsyncIterator[AIMessageChunk]:
        self.calls.append(input)
        try:
            for index, piece in enumerate(self.pieces):
                yield AIMessageChunk(content=piece)
                if index == 0 and self.gate is not None:
                    await self.gate.wait()
            if self.error is not None:
                raise self.error
        finally:
            self.closed = True


def service(model: FakeModel, retriever: FakeRetriever | None = None) -> ChatService:
    return ChatService(retriever or FakeRetriever([CHUNK]), model, top_k=3)


async def collect(stream: AsyncGenerator[str]) -> list[str]:
    return [piece async for piece in stream]


async def test_retrieve_asks_for_the_configured_number_of_chunks() -> None:
    retriever = FakeRetriever([CHUNK])

    chunks = await service(FakeModel([]), retriever).retrieve(QUESTION)

    assert (chunks, retriever.calls) == ([CHUNK], [(QUESTION, 3)])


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
    assert "ConnectError" in caplog.text


async def test_an_unexpected_model_error_is_not_turned_into_a_503() -> None:
    model = FakeModel([], error=KeyError("bug"))

    with pytest.raises(KeyError):
        await collect(service(model).stream_answer(QUESTION, [CHUNK]))
