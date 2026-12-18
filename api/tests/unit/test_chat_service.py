"""ChatService with a fake retriever and a fake model. Task: RAG-4.2."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import replace

import httpx
import pytest
from utils.chat import CHUNK, FakeModel, FakeRetriever

from app.core.errors import ServiceUnavailableError
from app.services.chat.chat import ChatService
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.chat.chat_sources import SourceEntry
from app.services.chat.retrieval.chunks import RetrievedChunk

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
