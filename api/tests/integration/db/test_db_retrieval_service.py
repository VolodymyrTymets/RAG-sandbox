"""RetrievalService on a real Postgres with fake embeddings (the Ollama boundary). Task: RAG-4.2.

Each test has its own database (`unseeded_session_factory`), because the service reads what is committed.
"""

import logging

import httpx
import pytest
from langchain_core.embeddings import Embeddings
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from utils.hypothetical_passage import FakePassageGenerator
from utils.query_expander import FakeQueryExpander
from utils.rerank import FakeReranker
from utils.section_extractor import FakeSectionExtractor

from app.config import RetrievalMode, get_settings
from app.core.errors import ServiceUnavailableError
from app.core.rerank import RerankError, RerankUnavailable
from app.models import Chunk, Document
from app.services.retrievals.hybrid_search.factory import SearchFactory
from app.services.retrievals.hyde.passage import PassageUnavailable
from app.services.retrievals.multi_query.query_expander import QueryExpansionUnavailable
from app.services.retrievals.self_query.extractor import SectionExtractionUnavailable
from app.services.retrievals.service import RetrievalService

Factory = async_sessionmaker[AsyncSession]
DIMENSION = get_settings().vector_dimension
QUESTION = "a question that must stay out of the logs"


def one_hot(position: int, weight: float = 1.0) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[position] = weight
    return vector


class FakeEmbeddings(Embeddings):
    """Returns a fixed vector for any question, or raises what Ollama's client would."""

    def __init__(self, vector: list[float], error: Exception | None = None) -> None:
        self._vector = vector
        self._error = error

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError

    async def aembed_query(self, text: str) -> list[float]:
        if self._error is not None:
            raise self._error
        return self._vector


async def add_document(factory: Factory, path: str, *, deleted: bool = False) -> str:
    async with factory() as session, session.begin():
        document = Document(
            source_path=path, title=path, content_hash="0" * 64, deleted=deleted
        )
        session.add(document)
        await session.flush()
        return document.id


async def add_chunk(
    factory: Factory,
    document_id: str,
    index: int,
    embedding: list[float],
    *,
    deleted: bool = False,
    metadata: dict[str, object] | None = None,
    content: str | None = None,
) -> str:
    async with factory() as session, session.begin():
        chunk = Chunk(
            document_id=document_id,
            chunk_index=index,
            content=content if content is not None else f"chunk {index}",
            embedding=embedding,
            chunk_metadata=metadata if metadata is not None else {},
            deleted=deleted,
        )
        session.add(chunk)
        await session.flush()
        return chunk.id


def service(factory: Factory, vector: list[float]) -> RetrievalService:
    return RetrievalService(factory, FakeEmbeddings(vector), DIMENSION)


async def test_the_nearest_chunks_come_first_and_k_caps_the_result(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    for index in range(3):
        await add_chunk(unseeded_session_factory, document_id, index, one_hot(index))
    # Mostly the second axis, a little of the first: chunk 1 is nearest, chunk 0 next.
    query = one_hot(1)
    query[0] = 0.1

    found = await service(unseeded_session_factory, query).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 1", "chunk 0"]


async def test_each_chunk_carries_its_cosine_distance_nearest_first(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    # Orthogonal to the query first, so the order below comes from the distance and not from the insert order.
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(1))
    await add_chunk(unseeded_session_factory, document_id, 1, one_hot(0))

    found = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 1", "chunk 0"]
    assert [chunk.distance for chunk in found] == pytest.approx([0.0, 1.0])


async def test_a_chunk_carries_its_file_and_heading_path(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "techniques/caching.md")
    await add_chunk(
        unseeded_session_factory,
        document_id,
        0,
        one_hot(0),
        metadata={"headings": ["Caching", "Cache manager"]},
    )

    (found,) = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert (found.source_path, found.headings) == (
        "techniques/caching.md",
        ("Caching", "Cache manager"),
    )


async def test_a_chunk_without_a_heading_path_has_an_empty_one(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(0))

    (found,) = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert found.headings == ()


async def test_a_deleted_chunk_and_a_chunk_of_a_deleted_document_are_never_returned(
    unseeded_session_factory: Factory,
) -> None:
    live = await add_document(unseeded_session_factory, "live.md")
    gone = await add_document(unseeded_session_factory, "gone.md", deleted=True)
    # Both unwanted chunks are the very nearest to the query.
    await add_chunk(unseeded_session_factory, live, 0, one_hot(0), deleted=True)
    await add_chunk(unseeded_session_factory, gone, 1, one_hot(0))
    kept = await add_chunk(unseeded_session_factory, live, 2, one_hot(1))

    found = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5)

    assert [chunk.chunk_id for chunk in found] == [kept]


async def test_an_empty_corpus_gives_an_empty_list(
    unseeded_session_factory: Factory,
) -> None:
    assert await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 5) == []


async def test_ollama_being_down_is_a_503_that_never_logs_the_question(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    embeddings = FakeEmbeddings(one_hot(0), error=httpx.ConnectError("refused"))

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await RetrievalService(unseeded_session_factory, embeddings, DIMENSION).search(
            QUESTION, 5
        )

    assert QUESTION not in caplog.text
    assert "ConnectError" in caplog.text


async def test_postgres_being_down_is_a_503_that_never_logs_the_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Port 1 has no listener, so the connection is refused as it is when Postgres is stopped.
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    down = service(async_sessionmaker(engine), one_hot(0))

    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
            await down.search(QUESTION, 5)
    finally:
        await engine.dispose()

    assert QUESTION not in caplog.text
    assert "database is down" in caplog.text


async def test_an_unexpected_error_is_not_turned_into_a_503(
    unseeded_session_factory: Factory,
) -> None:
    embeddings = FakeEmbeddings(one_hot(0), error=KeyError("bug"))

    with pytest.raises(KeyError):
        await RetrievalService(unseeded_session_factory, embeddings, DIMENSION).search(
            QUESTION, 5
        )


async def test_an_embedding_of_the_wrong_length_is_a_bug_not_a_503(
    unseeded_session_factory: Factory,
) -> None:
    # The embedding model and VECTOR_DIMENSION disagree: a configuration bug that must not read as "Ollama is down".
    short = [0.1] * (DIMENSION - 1)

    with pytest.raises(RuntimeError, match="VECTOR_DIMENSION"):
        await service(unseeded_session_factory, short).search(QUESTION, 5)


# Hybrid mode (RAG-6.1, ADR-134). The question holds a word only one chunk has, so the keyword leg can be told apart.
RARE_QUESTION = "How does the zebracorn adapter work?"


def hybrid_service(
    factory: Factory, vector: list[float], *, candidates: int = 20
) -> RetrievalService:
    return RetrievalService(
        factory, FakeEmbeddings(vector), DIMENSION, mode="hybrid", candidates=candidates
    )


async def add_fillers(factory: Factory, document_id: str, count: int) -> list[str]:
    """Chunks with no word of the question, ranked by the vector leg in the order they are added (axis 0, then less)."""
    ids = []
    for index in range(count):
        embedding = one_hot(0)
        embedding[1] = 0.1 * (index + 1)
        ids.append(
            await add_chunk(
                factory,
                document_id,
                index,
                embedding,
                content=f"filler text number {index}",
            )
        )
    return ids


async def test_hybrid_brings_up_a_chunk_that_only_the_keyword_leg_ranks_high(
    unseeded_session_factory: Factory,
) -> None:
    """AC3: the rare-word chunk is the vector leg's last of 8 and the keyword leg's only hit."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_fillers(unseeded_session_factory, document_id, 7)
    rare = await add_chunk(
        unseeded_session_factory,
        document_id,
        99,
        one_hot(5),
        content="The zebracorn adapter is wired in the module",
    )
    query = one_hot(0)

    vector_only = await service(unseeded_session_factory, query).search(
        RARE_QUESTION, 3
    )
    hybrid = await hybrid_service(unseeded_session_factory, query).search(
        RARE_QUESTION, 3
    )

    assert rare not in [chunk.chunk_id for chunk in vector_only]
    assert hybrid[0].chunk_id == rare


async def test_hybrid_puts_a_chunk_both_legs_rank_high_first(
    unseeded_session_factory: Factory,
) -> None:
    """AC3: nearest by vector and holding the word beats a chunk that only one leg likes."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    keyword_only = await add_chunk(
        unseeded_session_factory,
        document_id,
        0,
        one_hot(5),
        content="the zebracorn adapter",
    )
    both = await add_chunk(
        unseeded_session_factory,
        document_id,
        1,
        one_hot(0),
        # More occurrences of the word rank it first in the keyword leg; without that, two equal ranks fall back to the
        # random id and the test would not say what it means.
        content="the zebracorn adapter and the zebracorn adapter again",
    )
    # Not the same direction as `both`, so the vector leg ranks `both` first by distance and not by id.
    slanted = one_hot(0)
    slanted[1] = 0.5
    vector_only = await add_chunk(
        unseeded_session_factory, document_id, 2, slanted, content="unrelated"
    )

    found = await hybrid_service(unseeded_session_factory, one_hot(0)).search(
        RARE_QUESTION, 3
    )

    assert found[0].chunk_id == both
    assert {chunk.chunk_id for chunk in found} == {both, keyword_only, vector_only}


async def test_a_chunk_found_only_by_keywords_still_carries_its_cosine_distance(
    unseeded_session_factory: Factory,
) -> None:
    """AC4: the chat's limit reads this distance, so a keyword-only hit must not come back without one."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_fillers(unseeded_session_factory, document_id, 5)
    rare = await add_chunk(
        unseeded_session_factory,
        document_id,
        99,
        one_hot(5),
        content="the zebracorn adapter",
    )

    found = await hybrid_service(
        unseeded_session_factory, one_hot(0), candidates=2
    ).search(RARE_QUESTION, 5)

    distance = {chunk.chunk_id: chunk.distance for chunk in found}[rare]
    assert distance == pytest.approx(1.0)


async def test_hybrid_returns_each_chunk_once_at_most_k_and_never_a_deleted_one(
    unseeded_session_factory: Factory,
) -> None:
    """AC4."""
    live = await add_document(unseeded_session_factory, "live.md")
    gone = await add_document(unseeded_session_factory, "gone.md", deleted=True)
    await add_chunk(
        unseeded_session_factory,
        live,
        0,
        one_hot(0),
        content="the zebracorn adapter",
        deleted=True,
    )
    await add_chunk(
        unseeded_session_factory,
        gone,
        1,
        one_hot(0),
        content="the zebracorn adapter",
    )
    kept = [
        await add_chunk(
            unseeded_session_factory,
            live,
            index,
            one_hot(index),
            content="the zebracorn adapter",
        )
        for index in range(2, 6)
    ]

    found = await hybrid_service(unseeded_session_factory, one_hot(2)).search(
        RARE_QUESTION, 3
    )

    ids = [chunk.chunk_id for chunk in found]
    assert len(ids) == 3
    assert len(set(ids)) == 3
    assert set(ids) <= set(kept)


async def test_hybrid_gives_the_same_order_every_time_when_scores_tie(
    unseeded_session_factory: Factory,
) -> None:
    """AC4: equal fused scores are ordered by id."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    for index in range(4):
        await add_chunk(
            unseeded_session_factory,
            document_id,
            index,
            one_hot(0),
            content="the zebracorn adapter",
        )
    searcher = hybrid_service(unseeded_session_factory, one_hot(0))

    first = [chunk.chunk_id for chunk in await searcher.search(RARE_QUESTION, 4)]
    second = [chunk.chunk_id for chunk in await searcher.search(RARE_QUESTION, 4)]

    assert first == second == sorted(first)


async def test_a_question_with_no_word_any_chunk_has_leaves_the_vector_order(
    unseeded_session_factory: Factory,
) -> None:
    """AC5: stop words only, so the keyword leg is empty and the vector ranking stands."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_fillers(unseeded_session_factory, document_id, 4)
    query = one_hot(0)
    stop_words = "what is the of and to"

    vector = await service(unseeded_session_factory, query).search(stop_words, 3)
    hybrid = await hybrid_service(unseeded_session_factory, query).search(stop_words, 3)

    assert [chunk.chunk_id for chunk in hybrid] == [chunk.chunk_id for chunk in vector]


async def test_a_pool_smaller_than_k_still_gives_k_chunks(
    unseeded_session_factory: Factory,
) -> None:
    """Edge case of the spec: `RETRIEVAL_CANDIDATES` below `k` must not shorten the list."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_fillers(unseeded_session_factory, document_id, 8)

    found = await hybrid_service(
        unseeded_session_factory, one_hot(0), candidates=2
    ).search(RARE_QUESTION, 5)

    assert len(found) == 5


async def test_the_read_by_id_skips_a_chunk_deleted_after_the_legs_ran(
    unseeded_session_factory: Factory,
) -> None:
    """A re-ingestion (ADR-121) can soft-delete a chunk between the leg statements and the read of its row."""
    live_document = await add_document(unseeded_session_factory, "live.md")
    gone_document = await add_document(
        unseeded_session_factory, "gone.md", deleted=True
    )
    kept = await add_chunk(unseeded_session_factory, live_document, 0, one_hot(0))
    deleted_chunk = await add_chunk(
        unseeded_session_factory, live_document, 1, one_hot(0), deleted=True
    )
    of_deleted_document = await add_chunk(
        unseeded_session_factory, gone_document, 2, one_hot(0)
    )

    async with unseeded_session_factory() as session:
        rows = (
            await session.execute(
                RetrievalService._by_id_statement(
                    one_hot(0), [kept, deleted_chunk, of_deleted_document]
                )
            )
        ).all()

    assert [row.id for row in rows] == [kept]


async def test_hybrid_with_ollama_down_is_a_503_that_never_logs_the_question(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    """AC6."""
    embeddings = FakeEmbeddings(one_hot(0), error=httpx.ConnectError("refused"))
    searcher = RetrievalService(
        unseeded_session_factory, embeddings, DIMENSION, mode="hybrid"
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await searcher.search(QUESTION, 5)

    assert QUESTION not in caplog.text


async def test_hybrid_with_postgres_down_is_a_503_that_never_logs_the_question(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC6."""
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    down = hybrid_service(async_sessionmaker(engine), one_hot(0))

    try:
        with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
            await down.search(QUESTION, 5)
    finally:
        await engine.dispose()

    assert QUESTION not in caplog.text
    assert "database is down" in caplog.text


# RAG-6.2 (ADR-135): the rerank step.


def reranking_service(
    factory: Factory,
    vector: list[float],
    reranker: FakeReranker,
    *,
    rerank_candidates: int = 20,
    mode: str = "vector",
) -> RetrievalService:
    return RetrievalService(
        factory,
        FakeEmbeddings(vector),
        DIMENSION,
        mode="hybrid" if mode == "hybrid" else "vector",
        reranker=reranker,
        rerank_candidates=rerank_candidates,
    )


async def add_ranked_chunks(factory: Factory, document_id: str, count: int) -> None:
    """`count` chunks that the vector leg ranks in the order they are added: `chunk 0` is the nearest of one_hot(0)."""
    for index in range(count):
        embedding = one_hot(0)
        embedding[1] = 0.05 * (index + 1)
        await add_chunk(factory, document_id, index, embedding)


async def test_a_chunk_the_vector_leg_ranks_fifteenth_comes_first_when_the_reranker_scores_it_highest(
    unseeded_session_factory: Factory,
) -> None:
    """AC2."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 20)
    reranker = FakeReranker({"chunk 14": 9.0, "chunk 3": 5.0, "chunk 0": 1.0})

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker
    ).search(QUESTION, 3)

    assert [chunk.content for chunk in found] == ["chunk 14", "chunk 3", "chunk 0"]


async def test_a_reranked_chunk_keeps_its_cosine_distance(
    unseeded_session_factory: Factory,
) -> None:
    """AC2."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(0))
    await add_chunk(unseeded_session_factory, document_id, 1, one_hot(1))
    reranker = FakeReranker({"chunk 1": 4.0})

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker
    ).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 1", "chunk 0"]
    assert [chunk.distance for chunk in found] == pytest.approx([1.0, 0.0])


async def test_a_deleted_chunk_is_neither_scored_nor_returned(
    unseeded_session_factory: Factory,
) -> None:
    """AC2."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_chunk(unseeded_session_factory, document_id, 0, one_hot(0))
    await add_chunk(unseeded_session_factory, document_id, 1, one_hot(0), deleted=True)
    await add_chunk(unseeded_session_factory, document_id, 2, one_hot(1))
    reranker = FakeReranker({"chunk 1": 99.0})

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker
    ).search(QUESTION, 5)

    assert "chunk 1" not in reranker.calls[0][1]
    assert sorted(chunk.content for chunk in found) == ["chunk 0", "chunk 2"]


async def test_the_reranker_gets_the_question_and_the_pool_texts_only(
    unseeded_session_factory: Factory,
) -> None:
    """AC3: the pool is `rerank_candidates` while it is larger than k, in the first-stage order."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 10)
    reranker = FakeReranker()

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker, rerank_candidates=4
    ).search(QUESTION, 2)

    assert reranker.calls == [(QUESTION, ["chunk 0", "chunk 1", "chunk 2", "chunk 3"])]
    # All scores are equal, so the first stage decides.
    assert [chunk.content for chunk in found] == ["chunk 0", "chunk 1"]


async def test_a_k_larger_than_the_pool_setting_still_gets_k_chunks_scored(
    unseeded_session_factory: Factory,
) -> None:
    """AC3 and the edge case: the pool is max(k, rerank_candidates)."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 10)
    reranker = FakeReranker()

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker, rerank_candidates=3
    ).search(QUESTION, 6)

    assert len(reranker.calls[0][1]) == 6
    assert len(found) == 6


@pytest.mark.parametrize("count", [0, 1])
async def test_a_pool_of_at_most_one_chunk_makes_no_request(
    unseeded_session_factory: Factory, count: int
) -> None:
    """AC3."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, count)
    reranker = FakeReranker()

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker
    ).search(QUESTION, 5)

    assert (reranker.calls, len(found)) == ([], count)


async def test_a_corpus_smaller_than_k_returns_all_of_it_reranked(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 3)
    reranker = FakeReranker({"chunk 2": 7.0})

    found = await reranking_service(
        unseeded_session_factory, one_hot(0), reranker
    ).search(QUESTION, 5)

    assert [chunk.content for chunk in found] == ["chunk 2", "chunk 0", "chunk 1"]


async def test_hybrid_mode_hands_its_fused_pool_to_the_reranker(
    unseeded_session_factory: Factory,
) -> None:
    """The edge case "hybrid with reranking": the fused list is cut to the pool, then reranked."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_fillers(unseeded_session_factory, document_id, 7)
    # Last of 8 for the vector leg, the only hit of the keyword leg: fusion puts it first.
    await add_chunk(
        unseeded_session_factory,
        document_id,
        99,
        one_hot(5),
        content="The zebracorn adapter is wired in the module",
    )
    reranker = FakeReranker({"filler text number 1": 5.0})

    found = await reranking_service(
        unseeded_session_factory,
        one_hot(0),
        reranker,
        rerank_candidates=3,
        mode="hybrid",
    ).search(RARE_QUESTION, 2)

    assert reranker.calls == [
        (
            RARE_QUESTION,
            [
                "The zebracorn adapter is wired in the module",
                "filler text number 0",
                "filler text number 1",
            ],
        )
    ]
    assert [chunk.content for chunk in found] == [
        "filler text number 1",
        "The zebracorn adapter is wired in the module",
    ]


async def test_a_reranker_that_is_down_is_a_503_with_no_fallback_and_no_question_in_the_log(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    """AC4."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 3)
    reranker = FakeReranker(error=RerankUnavailable("the reranker is unreachable"))

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await reranking_service(unseeded_session_factory, one_hot(0), reranker).search(
            QUESTION, 2
        )

    assert QUESTION not in caplog.text


async def test_a_bad_reranker_reply_is_a_bug_that_propagates(
    unseeded_session_factory: Factory,
) -> None:
    """AC5."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_ranked_chunks(unseeded_session_factory, document_id, 3)
    reranker = FakeReranker(error=RerankError("the reranker did not return 3 results"))

    with pytest.raises(RerankError):
        await reranking_service(unseeded_session_factory, one_hot(0), reranker).search(
            QUESTION, 2
        )


# RAG-6.3 (ADR-137): multi-query.


class WordingEmbeddings(Embeddings):
    """A vector per text (`default` for any other), or an error for the texts named in `errors`."""

    def __init__(
        self,
        vectors: dict[str, list[float]],
        default: list[float],
        errors: dict[str, Exception] | None = None,
    ) -> None:
        self._vectors = vectors
        self._default = default
        self._errors = errors or {}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError

    async def aembed_query(self, text: str) -> list[float]:
        if text in self._errors:
            raise self._errors[text]
        return self._vectors.get(text, self._default)


def near(axis: int, *, second: int, weight: float = 0.3) -> list[float]:
    """Mostly `axis`, a little of `second`: the chunks on those axes rank first and second, in that order, with no tie."""
    vector = one_hot(axis)
    vector[second] = weight
    return vector


def multi_query_service(
    factory: Factory,
    embeddings: Embeddings,
    expander: FakeQueryExpander,
    *,
    mode: str = "vector",
    reranker: FakeReranker | None = None,
    rerank_candidates: int = 20,
) -> RetrievalService:
    return RetrievalService(
        factory,
        embeddings,
        DIMENSION,
        mode="hybrid" if mode == "hybrid" else "vector",
        reranker=reranker,
        rerank_candidates=rerank_candidates,
        query_expander=expander,
    )


async def add_axis_chunks(factory: Factory, document_id: str, count: int) -> None:
    """`count` chunks, `chunk i` on axis i, so a query on one axis finds that chunk."""
    for index in range(count):
        await add_chunk(factory, document_id, index, one_hot(index))


async def test_a_chunk_only_a_variant_finds_is_returned_with_its_distance_to_the_question(
    unseeded_session_factory: Factory,
) -> None:
    """AC2 and AC3: chunk 5 is orthogonal to the question, so its distance to it is 1, not the 0 the variant gives it."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 8)
    embeddings = WordingEmbeddings(
        {"other words": near(5, second=6)}, near(0, second=1)
    )
    expander = FakeQueryExpander(["other words"])

    found = await multi_query_service(
        unseeded_session_factory, embeddings, expander
    ).search(QUESTION, 2)

    # The pool is 2: the question ranks chunks 0 and 1, the variant chunks 5 and 6, and chunks 0 and 5 tie at the top.
    by_content = {chunk.content: chunk.distance for chunk in found}
    assert {"chunk 0", "chunk 5"} == set(by_content)
    assert by_content["chunk 5"] == pytest.approx(1.0)
    assert by_content["chunk 0"] < by_content["chunk 5"]


async def test_a_chunk_two_variants_rank_first_comes_before_the_one_the_question_ranks_first(
    unseeded_session_factory: Factory,
) -> None:
    """AC2: chunk 5 is in two rankings, chunk 0 in one."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 8)
    embeddings = WordingEmbeddings(
        {"first": near(5, second=6), "second": near(5, second=7)},
        near(0, second=1),
    )
    expander = FakeQueryExpander(["first", "second"])

    found = await multi_query_service(
        unseeded_session_factory, embeddings, expander
    ).search(QUESTION, 2)

    assert [chunk.content for chunk in found] == ["chunk 5", "chunk 0"]


async def test_the_expander_is_asked_once_with_the_question_and_nothing_else(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    expander = FakeQueryExpander(["other words"])

    await multi_query_service(
        unseeded_session_factory,
        WordingEmbeddings({}, near(0, second=1)),
        expander,
    ).search(QUESTION, 2)

    assert expander.calls == [QUESTION]


async def test_a_deleted_chunk_a_variant_would_find_is_never_returned(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    await add_chunk(unseeded_session_factory, document_id, 5, one_hot(5), deleted=True)
    deleted_document = await add_document(
        unseeded_session_factory, "gone.md", deleted=True
    )
    await add_chunk(unseeded_session_factory, deleted_document, 0, one_hot(6))
    embeddings = WordingEmbeddings(
        {"other words": near(5, second=6)}, near(0, second=1)
    )

    found = await multi_query_service(
        unseeded_session_factory, embeddings, FakeQueryExpander(["other words"])
    ).search(QUESTION, 10)

    assert sorted(chunk.content for chunk in found) == ["chunk 0", "chunk 1", "chunk 2"]


async def test_hybrid_mode_ranks_each_variant_with_its_own_words(
    unseeded_session_factory: Factory,
) -> None:
    """The keyword leg of a variant reads the variant: no word of the question is in the chunk, the word of the variant is.

    The chunk points away from the question (distance about 2), so only the variant's keyword leg can put it in the top 3: with the
    question's own words it would rank last, whatever the random chunk ids do to the ties among the other chunks.
    """
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 4)
    rare = await add_chunk(
        unseeded_session_factory,
        document_id,
        50,
        one_hot(0, weight=-1.0),
        content="The zebracorn adapter is wired in the module",
    )
    embeddings = WordingEmbeddings({}, near(0, second=1))
    expander = FakeQueryExpander(["zebracorn adapter"])

    found = await multi_query_service(
        unseeded_session_factory, embeddings, expander, mode="hybrid"
    ).search(QUESTION, 3)

    assert rare in [chunk.chunk_id for chunk in found]


async def test_the_reranker_gets_the_original_question_and_the_fused_pool(
    unseeded_session_factory: Factory,
) -> None:
    """AC6."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 8)
    embeddings = WordingEmbeddings(
        {"other words": near(5, second=6)}, near(0, second=1)
    )
    reranker = FakeReranker({"chunk 5": 9.0})

    # A pool of 2: the question ranks chunks 0 and 1, the variant 5 and 6, and the fusion keeps one of each top pair.
    found = await multi_query_service(
        unseeded_session_factory,
        embeddings,
        FakeQueryExpander(["other words"]),
        reranker=reranker,
        rerank_candidates=2,
    ).search(QUESTION, 2)

    (query, texts) = reranker.calls[0]
    assert query == QUESTION
    assert set(texts) == {"chunk 0", "chunk 5"}
    assert [chunk.content for chunk in found] == ["chunk 5", "chunk 0"]


async def test_an_expander_that_cannot_answer_is_a_503_with_no_fallback_and_no_question_in_the_log(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    """AC5."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    expander = FakeQueryExpander(error=QueryExpansionUnavailable())

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await multi_query_service(
            unseeded_session_factory,
            WordingEmbeddings({}, near(0, second=1)),
            expander,
        ).search(QUESTION, 2)

    assert QUESTION not in caplog.text


async def test_ollama_down_while_embedding_a_variant_is_a_503_that_never_logs_the_wording(
    unseeded_session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    wording = "a wording that must stay out of the logs"
    embeddings = WordingEmbeddings(
        {}, near(0, second=1), errors={wording: httpx.ConnectError(wording)}
    )

    with caplog.at_level(logging.DEBUG), pytest.raises(ServiceUnavailableError):
        await multi_query_service(
            unseeded_session_factory, embeddings, FakeQueryExpander([wording])
        ).search(QUESTION, 2)

    assert wording not in caplog.text


async def test_a_variant_embedding_of_the_wrong_length_is_a_bug_not_a_503(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    embeddings = WordingEmbeddings({"short": [1.0, 0.0]}, near(0, second=1))

    with pytest.raises(RuntimeError, match="VECTOR_DIMENSION"):
        await multi_query_service(
            unseeded_session_factory, embeddings, FakeQueryExpander(["short"])
        ).search(QUESTION, 2)


# RAG-6.5 (ADR-142): HyDE.

PASSAGE = "a hypothetical passage that answers"


def hyde_service(
    factory: Factory,
    embeddings: Embeddings,
    generator: FakePassageGenerator,
    *,
    mode: str = "vector",
    reranker: FakeReranker | None = None,
    rerank_candidates: int = 20,
) -> RetrievalService:
    return RetrievalService(
        factory,
        embeddings,
        DIMENSION,
        mode="hybrid" if mode == "hybrid" else "vector",
        reranker=reranker,
        rerank_candidates=rerank_candidates,
        passage_generator=generator,
    )


async def test_a_chunk_only_the_passage_finds_is_returned_with_its_distance_to_the_question(
    unseeded_session_factory: Factory,
) -> None:
    """AC2 and AC3: chunk 5 is orthogonal to the question, so its distance to it is 1, not the 0 the passage gives it."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 8)
    embeddings = WordingEmbeddings({PASSAGE: near(5, second=6)}, near(0, second=1))
    generator = FakePassageGenerator(PASSAGE)

    found = await hyde_service(unseeded_session_factory, embeddings, generator).search(
        QUESTION, 2
    )

    by_content = {chunk.content: chunk.distance for chunk in found}
    assert {"chunk 0", "chunk 5"} == set(by_content)
    assert by_content["chunk 5"] == pytest.approx(1.0)
    assert by_content["chunk 0"] < by_content["chunk 5"]
    assert generator.calls == [QUESTION]


async def test_hyde_never_returns_a_deleted_chunk_the_passage_would_find(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)
    await add_chunk(unseeded_session_factory, document_id, 5, one_hot(5), deleted=True)
    embeddings = WordingEmbeddings({PASSAGE: near(5, second=1)}, near(0, second=1))

    found = await hyde_service(
        unseeded_session_factory, embeddings, FakePassageGenerator(PASSAGE)
    ).search(QUESTION, 10)

    assert sorted(chunk.content for chunk in found) == ["chunk 0", "chunk 1", "chunk 2"]


async def test_hybrid_mode_ranks_the_passage_with_its_own_words(
    unseeded_session_factory: Factory,
) -> None:
    """As for a multi-query wording: the chunk points away from the question, so only the passage's keyword leg can bring it up."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 4)
    rare = await add_chunk(
        unseeded_session_factory,
        document_id,
        50,
        one_hot(0, weight=-1.0),
        content="The zebracorn adapter is wired in the module",
    )

    found = await hyde_service(
        unseeded_session_factory,
        WordingEmbeddings({}, near(0, second=1)),
        FakePassageGenerator("zebracorn adapter"),
        mode="hybrid",
    ).search(QUESTION, 3)

    assert rare in [chunk.chunk_id for chunk in found]


async def test_with_hyde_the_reranker_gets_the_original_question(
    unseeded_session_factory: Factory,
) -> None:
    """AC7."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 8)
    embeddings = WordingEmbeddings({PASSAGE: near(5, second=6)}, near(0, second=1))
    reranker = FakeReranker({"chunk 5": 9.0})

    await hyde_service(
        unseeded_session_factory,
        embeddings,
        FakePassageGenerator(PASSAGE),
        reranker=reranker,
        rerank_candidates=2,
    ).search(QUESTION, 2)

    (query, texts) = reranker.calls[0]
    assert query == QUESTION
    assert set(texts) == {"chunk 0", "chunk 5"}


async def test_a_passage_that_cannot_be_written_is_a_503_with_no_fallback(
    unseeded_session_factory: Factory,
) -> None:
    """AC5. What is logged is covered by `test_hypothetical_passage.py`: the fake raises before anything logs."""
    document_id = await add_document(unseeded_session_factory, "a.md")
    await add_axis_chunks(unseeded_session_factory, document_id, 3)

    with pytest.raises(ServiceUnavailableError):
        await hyde_service(
            unseeded_session_factory,
            WordingEmbeddings({}, near(0, second=1)),
            FakePassageGenerator(error=PassageUnavailable()),
        ).search(QUESTION, 2)


async def add_one_chunk(factory: Factory, path: str, embedding: list[float]) -> str:
    document_id = await add_document(factory, path)
    return await add_chunk(
        factory, document_id, 0, embedding, content=f"a guard in {path}"
    )


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
async def test_a_section_keeps_only_its_live_chunks_and_not_a_folder_that_starts_alike(
    unseeded_session_factory: Factory, mode: RetrievalMode
) -> None:
    factory = unseeded_session_factory
    inside = await add_one_chunk(factory, "cli/a.md", one_hot(1))
    await add_one_chunk(factory, "client/a.md", one_hot(0))
    await add_one_chunk(factory, "cli.md", one_hot(0))
    gone = await add_document(factory, "cli/gone.md", deleted=True)
    await add_chunk(factory, gone, 0, one_hot(0), content="a guard long gone")
    search = SearchFactory.create(mode, candidates=20, rrf_k=60)

    async with factory() as session:
        rows = await search.rank(session, "guard", one_hot(0), 10, "cli")

    assert [row.id for row in rows] == [inside]


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
async def test_a_section_far_from_the_query_still_fills_its_pool(
    unseeded_session_factory: Factory, mode: RetrievalMode
) -> None:
    factory = unseeded_session_factory
    # More nearer chunks outside than `hnsw.ef_search` (40): an index scan that filtered afterwards would come back empty.
    outside = await add_document(factory, "other/a.md")
    for index in range(50):
        await add_chunk(factory, outside, index, one_hot(0), content="a guard")
    inside = await add_document(factory, "small/a.md")
    for index in range(3):
        await add_chunk(factory, inside, index, one_hot(1), content="a guard")
    search = SearchFactory.create(mode, candidates=20, rrf_k=60)

    async with factory() as session:
        rows = await search.rank(session, "guard", one_hot(0), 5, "small")

    assert [row.source_path for row in rows] == ["small/a.md"] * 3


# RAG-6.6 (ADR-143): self-query. The question points along the first axis; `inside/` holds chunks farther from it than `outside/`.


async def add_two_sections(factory: Factory) -> None:
    for folder, weight in (("outside", 0.1), ("inside", 0.9)):
        document_id = await add_document(factory, f"{folder}/a.md")
        for index in range(3):
            vector = one_hot(0)
            vector[1] = weight + index * 0.01
            await add_chunk(
                factory,
                document_id,
                index,
                vector,
                content=f"{folder} {index}",
            )


def self_query_service(
    factory: Factory,
    extractor: FakeSectionExtractor,
    *,
    mode: RetrievalMode = "vector",
    reranker: FakeReranker | None = None,
) -> RetrievalService:
    return RetrievalService(
        factory,
        FakeEmbeddings(one_hot(0)),
        DIMENSION,
        mode=mode,
        reranker=reranker,
        rerank_candidates=2,
        section_extractor=extractor,
    )


@pytest.mark.parametrize("mode", ["vector", "hybrid"])
async def test_the_picked_section_is_fused_in_and_the_rest_is_not_removed(
    unseeded_session_factory: Factory, mode: RetrievalMode
) -> None:
    """AC2, AC3 and AC5: `inside 0` is outside the unfiltered top 2, and its distance stays the one to the question."""
    await add_two_sections(unseeded_session_factory)
    extractor = FakeSectionExtractor("inside")

    plain = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 2)
    found = await self_query_service(
        unseeded_session_factory, extractor, mode=mode
    ).search(QUESTION, 2)

    assert {chunk.content for chunk in plain} == {"outside 0", "outside 1"}
    assert sorted(chunk.content for chunk in found) == ["inside 0", "outside 0"]
    distances = {chunk.content: chunk.distance for chunk in found}
    assert distances["outside 0"] < distances["inside 0"]
    assert distances["inside 0"] == pytest.approx(1 - 1 / (1 + 0.9**2) ** 0.5)
    assert extractor.calls == [(QUESTION, {"inside": ["a"], "outside": ["a"]})]


async def test_with_no_section_picked_the_result_is_the_plain_search(
    unseeded_session_factory: Factory,
) -> None:
    """AC4."""
    await add_two_sections(unseeded_session_factory)

    plain = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 4)
    found = await self_query_service(
        unseeded_session_factory, FakeSectionExtractor(None)
    ).search(QUESTION, 4)

    assert found == plain


async def test_a_deleted_document_offers_no_section(
    unseeded_session_factory: Factory,
) -> None:
    await add_document(unseeded_session_factory, "gone/a.md", deleted=True)
    await add_document(unseeded_session_factory, "guards.md")
    extractor = FakeSectionExtractor(None)

    await self_query_service(unseeded_session_factory, extractor).search(QUESTION, 2)

    assert extractor.calls == [(QUESTION, {"": ["guards"]})]


async def test_with_self_query_the_reranker_gets_the_original_question(
    unseeded_session_factory: Factory,
) -> None:
    await add_two_sections(unseeded_session_factory)
    reranker = FakeReranker({"inside 0": 9.0})

    found = await self_query_service(
        unseeded_session_factory,
        FakeSectionExtractor("inside"),
        reranker=reranker,
    ).search(QUESTION, 2)

    (query, texts) = reranker.calls[0]
    assert query == QUESTION
    assert set(texts) == {"inside 0", "outside 0"}
    assert found[0].content == "inside 0"


async def test_a_section_that_cannot_be_picked_is_a_503_with_no_fallback(
    unseeded_session_factory: Factory,
) -> None:
    """AC7. What is logged is covered by `test_section_extractor.py`."""
    await add_two_sections(unseeded_session_factory)
    extractor = FakeSectionExtractor(error=SectionExtractionUnavailable())

    with pytest.raises(ServiceUnavailableError):
        await self_query_service(unseeded_session_factory, extractor).search(
            QUESTION, 2
        )


class CountingEmbeddings(FakeEmbeddings):
    def __init__(self, vector: list[float]) -> None:
        super().__init__(vector)
        self.calls: list[str] = []

    async def aembed_query(self, text: str) -> list[float]:
        self.calls.append(text)
        return await super().aembed_query(text)


async def test_self_query_embeds_the_question_once(
    unseeded_session_factory: Factory,
) -> None:
    await add_two_sections(unseeded_session_factory)
    embeddings = CountingEmbeddings(one_hot(0))

    await RetrievalService(
        unseeded_session_factory,
        embeddings,
        DIMENSION,
        section_extractor=FakeSectionExtractor("inside"),
    ).search(QUESTION, 2)

    assert embeddings.calls == [QUESTION]


async def test_mmr_picks_a_different_chunk_before_a_copy_of_the_first(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    other = one_hot(1)
    other[0] = 0.5
    first = await add_chunk(unseeded_session_factory, document_id, 0, one_hot(0))
    copy = await add_chunk(unseeded_session_factory, document_id, 1, one_hot(0, 2.0))
    third = await add_chunk(unseeded_session_factory, document_id, 2, other)
    plain = service(unseeded_session_factory, one_hot(0))
    diverse = RetrievalService(
        unseeded_session_factory,
        FakeEmbeddings(one_hot(0)),
        DIMENSION,
        mmr_lambda=0.5,
    )

    without = await plain.search(QUESTION, 2)
    found = await diverse.search(QUESTION, 2)

    assert {chunk.chunk_id for chunk in without} == {first, copy}
    assert [chunk.chunk_id for chunk in found] == [without[0].chunk_id, third]
    # The distance is still the one to the question.
    nearest = {c.chunk_id: c.distance for c in await plain.search(QUESTION, 3)}
    assert found[1].distance == nearest[third]


async def test_mmr_with_lambda_one_returns_what_the_plain_search_returns(
    unseeded_session_factory: Factory,
) -> None:
    document_id = await add_document(unseeded_session_factory, "a.md")
    for index in range(4):
        await add_chunk(
            unseeded_session_factory, document_id, index, one_hot(index % 2)
        )
    relevance_only = RetrievalService(
        unseeded_session_factory,
        FakeEmbeddings(one_hot(0)),
        DIMENSION,
        mmr_lambda=1.0,
    )

    plain = await service(unseeded_session_factory, one_hot(0)).search(QUESTION, 3)

    assert await relevance_only.search(QUESTION, 3) == plain
