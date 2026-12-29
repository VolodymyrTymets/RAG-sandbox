"""`get_retrieval_service` and `RetrievalService.from_settings` hand the retrieval settings to the service. Tasks: RAG-6.1 (ADR-134), RAG-6.2 (ADR-135), RAG-6.2.a (ADR-136)."""

from collections.abc import Sequence
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from utils.documents import FakeEmbeddings
from utils.hypothetical_passage import FakePassageGenerator
from utils.query_expander import FakeQueryExpander
from utils.section_extractor import FakeSectionExtractor

from app.config import Settings
from app.core.rerank import RerankerClient
from app.dependencies import get_retrieval_service
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.hyde.passage import PassageGenerating
from app.services.retrievals.mmr.reranking import MmrReranking
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.reranking.cross_encoder import CrossEncoderReranking
from app.services.retrievals.self_query.extractor import SectionExtracting
from app.services.retrievals.service import RetrievalService
from app.services.retrievals.strategies import RankedId

GRAPH_LOGIN = "test-graph-login"


class FakeQuestionEntities:
    def __init__(self, names: list[str]) -> None:
        self._names = names

    async def extract(self, question: str) -> list[str]:
        return self._names


class FakeGraphReader:
    def __init__(self, hits: list[RankedId]) -> None:
        self._hits = hits

    async def read(self, entities: Sequence[str]) -> list[RankedId]:
        return self._hits


def request_with_state(
    reranker: RerankerClient | None = None,
    query_expander: QueryExpanding | None = None,
    hypothetical_passage: PassageGenerating | None = None,
    section_extractor: SectionExtracting | None = None,
    graph_rag: GraphRag | None = None,
) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=reranker,
        query_expander=query_expander,
        hypothetical_passage=hypothetical_passage,
        section_extractor=section_extractor,
        graph_rag=graph_rag,
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_the_provider_builds_the_baseline_service_by_default() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert service.mode == "vector"


def test_the_provider_passes_the_hybrid_mode_on() -> None:
    settings = Settings(retrieval_mode="hybrid")

    service = get_retrieval_service(request_with_state(), settings)

    assert service.mode == "hybrid"


def test_the_provider_builds_a_service_without_a_reranker_by_default() -> None:
    assert get_retrieval_service(request_with_state(), Settings()).reranker is None


async def test_the_provider_hands_the_reranker_of_the_app_state_to_the_service() -> (
    None
):
    reranker = RerankerClient("http://localhost:8081", 5)
    settings = Settings(retrieval_rerank=True)

    service = get_retrieval_service(request_with_state(reranker), settings)

    # The very object of the app state: a client built per request would never be closed (ADR-135).
    assert service.reranker is reranker
    await reranker.aclose()


def test_every_retrieval_setting_arrives_in_the_service() -> None:
    settings = Settings(
        retrieval_mode="hybrid",
        retrieval_rrf_k=30,
        retrieval_candidates=40,
        retrieval_rerank_candidates=15,
    )

    service = get_retrieval_service(request_with_state(), settings)

    assert (
        service.mode,
        service.rrf_k,
        service.candidates,
        service.rerank_candidates,
    ) == (
        "hybrid",
        30,
        40,
        15,
    )


async def test_from_settings_is_what_the_eval_and_the_app_both_call() -> None:
    reranker = RerankerClient("http://localhost:8081", 5)
    settings = Settings(retrieval_mode="hybrid", retrieval_rerank=True)

    service = RetrievalService.from_settings(
        settings, async_sessionmaker(), FakeEmbeddings([0.0]), reranker
    )

    assert (service.mode, service.reranker) == ("hybrid", reranker)
    await reranker.aclose()


async def test_a_reranker_with_the_setting_off_is_refused() -> None:
    reranker = RerankerClient("http://localhost:8081", 5)

    with pytest.raises(RuntimeError, match="disagree"):
        RetrievalService.from_settings(
            Settings(), async_sessionmaker(), FakeEmbeddings([0.0]), reranker
        )
    await reranker.aclose()


def test_the_setting_on_with_no_reranker_is_refused() -> None:
    with pytest.raises(RuntimeError, match="disagree"):
        RetrievalService.from_settings(
            Settings(retrieval_rerank=True),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
        )


# RAG-6.3 (ADR-137): the expander.


def test_the_provider_builds_a_service_without_an_expander_by_default() -> None:
    assert (
        get_retrieval_service(request_with_state(), Settings()).query_expander is None
    )


def test_the_provider_hands_the_expander_of_the_app_state_to_the_service() -> None:
    expander = FakeQueryExpander(["a", "b"])
    settings = Settings(retrieval_multi_query=True)

    service = get_retrieval_service(
        request_with_state(query_expander=expander), settings
    )

    # The very object of the app state: one client built at startup, never one per request.
    assert service.query_expander is expander


def test_an_expander_with_the_setting_off_is_refused() -> None:
    with pytest.raises(RuntimeError, match="RETRIEVAL_MULTI_QUERY"):
        RetrievalService.from_settings(
            Settings(),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
            query_expander=FakeQueryExpander(["a"]),
        )


def test_the_setting_on_with_no_expander_is_refused() -> None:
    with pytest.raises(RuntimeError, match="RETRIEVAL_MULTI_QUERY"):
        RetrievalService.from_settings(
            Settings(retrieval_multi_query=True),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
        )


# RAG-6.5 (ADR-142): the passage generator.


def test_the_provider_builds_a_service_without_a_passage_generator_by_default() -> None:
    assert (
        get_retrieval_service(request_with_state(), Settings()).passage_generator
        is None
    )


def test_the_provider_hands_the_generator_of_the_app_state_to_the_service() -> None:
    generator = FakePassageGenerator("a passage")

    service = get_retrieval_service(
        request_with_state(hypothetical_passage=generator),
        Settings(retrieval_hyde=True),
    )

    assert service.passage_generator is generator


def test_a_generator_with_the_setting_off_is_refused() -> None:
    with pytest.raises(RuntimeError, match="RETRIEVAL_HYDE"):
        RetrievalService.from_settings(
            Settings(),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
            passage_generator=FakePassageGenerator("a passage"),
        )


def test_hyde_on_with_no_generator_is_refused() -> None:
    with pytest.raises(RuntimeError, match="RETRIEVAL_HYDE"):
        RetrievalService.from_settings(
            Settings(retrieval_hyde=True),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
        )


def test_the_provider_builds_a_service_without_a_section_extractor_by_default() -> None:
    assert (
        get_retrieval_service(request_with_state(), Settings()).section_extractor
        is None
    )


def test_the_provider_hands_the_extractor_of_the_app_state_to_the_service() -> None:
    extractor = FakeSectionExtractor()

    service = get_retrieval_service(
        request_with_state(section_extractor=extractor),
        Settings(retrieval_self_query=True),
    )

    assert service.section_extractor is extractor


@pytest.mark.parametrize(
    ("enabled", "extractor"),
    [(False, FakeSectionExtractor()), (True, None)],
    ids=["extractor-with-setting-off", "setting-on-without-extractor"],
)
def test_a_setting_and_an_extractor_that_disagree_are_refused(
    enabled: bool, extractor: SectionExtracting | None
) -> None:
    with pytest.raises(RuntimeError, match="RETRIEVAL_SELF_QUERY"):
        RetrievalService.from_settings(
            Settings(retrieval_self_query=enabled),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
            section_extractor=extractor,
        )


def test_with_mmr_off_the_default_lambda_does_not_switch_it_on() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert service.mmr_lambda is None
    assert isinstance(service.reranking, CrossEncoderReranking)
    assert service.reranking.pool(5) == 5


def test_the_provider_passes_the_mmr_settings_on() -> None:
    settings = Settings(
        retrieval_mmr=True, retrieval_mmr_lambda=0.3, retrieval_mmr_candidates=30
    )

    service = get_retrieval_service(request_with_state(), settings)

    assert service.mmr_lambda == 0.3
    assert isinstance(service.reranking, MmrReranking)
    assert service.reranking.pool(5) == 30


# RAG-6.11 (ADR-149): the graph.
def test_the_provider_builds_a_service_without_a_graph_by_default() -> None:
    service = get_retrieval_service(request_with_state(), Settings())

    assert service.graph_rag is None


def test_the_provider_hands_the_graph_of_the_app_state_to_the_service() -> None:
    graph = GraphRag(FakeQuestionEntities([]), FakeGraphReader([]))
    settings = Settings(
        retrieval_graph=True,
        neo4j_uri="bolt://localhost:7687",
        neo4j_password=SecretStr(GRAPH_LOGIN),
    )

    service = get_retrieval_service(request_with_state(graph_rag=graph), settings)

    assert service.graph_rag is graph
