"""Query planning: nothing is planned or called when its techniques are off, and only one of them runs. Tasks: RAG-6.4.0 (ADR-138), RAG-6.5."""

from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession
from utils.hypothetical_passage import FakePassageGenerator
from utils.query_expander import FakeQueryExpander

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.dependencies import get_retrieval_service
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.hyde.passage import PassageUnavailable
from app.services.retrievals.hyde.planning import HydePlanning
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.planning import PlanningFactory


def request_with_expander(expander: QueryExpanding | None) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=None,
        query_expander=expander,
        hypothetical_passage=None,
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


async def fixed_embed(text: str) -> list[float]:
    return [0.5]


async def test_hyde_plans_the_passage_as_its_one_query() -> None:
    generator = FakePassageGenerator("a passage that answers")
    planning = HydePlanning(generator, fixed_embed, VectorSearch(), 60)

    queries = await planning.queries("a question")

    assert queries == [("a passage that answers", [0.5])]
    assert generator.calls == ["a question"]


async def test_a_passage_that_cannot_be_written_is_a_503() -> None:
    generator = FakePassageGenerator(error=PassageUnavailable())
    planning = HydePlanning(generator, fixed_embed, VectorSearch(), 60)

    with pytest.raises(ServiceUnavailableError):
        await planning.queries("a question")


def test_the_factory_builds_hyde_when_it_has_a_generator() -> None:
    planning = PlanningFactory.create(
        None, FakePassageGenerator("p"), fixed_embed, VectorSearch(), 60
    )

    assert isinstance(planning, HydePlanning)


async def test_the_factory_with_neither_technique_plans_nothing() -> None:
    planning = PlanningFactory.create(None, None, fixed_embed, VectorSearch(), 60)

    assert await planning.queries("a question") == []


def test_the_factory_refuses_to_drop_one_of_two_techniques() -> None:
    with pytest.raises(ValueError, match="cannot both be given"):
        PlanningFactory.create(
            FakeQueryExpander(["w"]),
            FakePassageGenerator("p"),
            fixed_embed,
            VectorSearch(),
            60,
        )
