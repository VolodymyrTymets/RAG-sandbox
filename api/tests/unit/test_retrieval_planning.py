"""The query planning plans nothing and calls nothing when multi-query is off. Task: RAG-6.4.0 (ADR-138)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession
from utils.query_expander import FakeQueryExpander

from app.config import Settings
from app.dependencies import get_retrieval_service
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.multi_query.query_expander import QueryExpanding


def request_with_expander(expander: QueryExpanding | None) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=None,
        query_expander=expander,
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


async def test_with_multi_query_off_the_planning_plans_nothing() -> None:
    service = get_retrieval_service(request_with_expander(None), Settings())

    assert isinstance(service.planning, MultiQueryPlanning)
    assert await service.planning.queries("any question") == []
    assert (
        await service.planning.merge(cast(AsyncSession, None), [], [0.0], [], 5) == []
    )


async def test_with_multi_query_on_the_planning_asks_the_expander() -> None:
    expander = FakeQueryExpander(["another wording"])

    async def embed(text: str) -> list[float]:
        return [0.0]

    planning = MultiQueryPlanning(expander, embed, VectorSearch(), 60)

    queries = await planning.queries("a question")

    assert [text for text, _ in queries] == ["another wording"]
    assert expander.calls == ["a question"]
