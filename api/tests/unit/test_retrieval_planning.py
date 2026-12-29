"""Query planning: nothing is planned or called when its techniques are off, and only one of them runs. Tasks: RAG-6.4.0 (ADR-138), RAG-6.5."""

from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from utils.hypothetical_passage import FakePassageGenerator
from utils.query_expander import FakeQueryExpander
from utils.section_extractor import FakeSectionExtractor

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.dependencies import get_retrieval_service
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.hyde.passage import PassageUnavailable
from app.services.retrievals.hyde.planning import HydePlanning
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.multi_query.query_expander import QueryExpanding
from app.services.retrievals.planning import PlanningFactory
from app.services.retrievals.self_query.extractor import SectionExtractionUnavailable
from app.services.retrievals.self_query.planning import SelfQueryPlanning
from app.services.retrievals.self_query.sections_extractor import (
    SectionsExtractor,
)
from app.services.retrievals.strategies import QueryVector


def request_with_expander(expander: QueryExpanding | None) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=None,
        query_expander=expander,
        hypothetical_passage=None,
        section_extractor=None,
        graph_rag=None,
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

    assert [query.text for query in queries] == ["another wording"]
    assert expander.calls == ["a question"]


async def fixed_embed(text: str) -> list[float]:
    return [0.5]


async def test_hyde_plans_the_passage_as_its_one_query() -> None:
    generator = FakePassageGenerator("a passage that answers")
    planning = HydePlanning(generator, fixed_embed, VectorSearch(), 60)

    queries = await planning.queries("a question")

    assert queries == [QueryVector("a passage that answers", [0.5])]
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
    with pytest.raises(ValueError, match="only one of"):
        PlanningFactory.create(
            FakeQueryExpander(["w"]),
            FakePassageGenerator("p"),
            fixed_embed,
            VectorSearch(),
            60,
        )


# RAG-6.6 (ADR-143): self-query.


SECTIONS = {"websockets": ["pipes"], "": ["guards"]}


class FakeSectionsExtractor:
    async def extract(self) -> dict[str, list[str]]:
        return SECTIONS


async def test_self_query_plans_the_question_within_the_picked_section() -> None:
    extractor = FakeSectionExtractor("websockets")
    planning = SelfQueryPlanning(extractor, FakeSectionsExtractor(), VectorSearch(), 60)

    queries = await planning.queries("a question")

    assert queries == [QueryVector("a question", None, "websockets")]
    assert extractor.calls == [("a question", SECTIONS)]


async def test_with_no_section_picked_self_query_plans_nothing() -> None:
    planning = SelfQueryPlanning(
        FakeSectionExtractor(None), FakeSectionsExtractor(), VectorSearch(), 60
    )

    assert await planning.queries("a question") == []


async def test_a_section_that_cannot_be_picked_is_a_503() -> None:
    extractor = FakeSectionExtractor(error=SectionExtractionUnavailable())
    planning = SelfQueryPlanning(extractor, FakeSectionsExtractor(), VectorSearch(), 60)

    with pytest.raises(ServiceUnavailableError):
        await planning.queries("a question")


def test_pages_are_grouped_by_top_folder_and_top_level_files_have_no_section() -> None:
    paths = ["cli/usages.md", "guards.md", "openapi/a/b.md"]

    assert SectionsExtractor.group_pages(paths) == {
        "cli": ["usages"],
        "": ["guards"],
        "openapi": ["a/b"],
    }


def test_the_factory_builds_self_query_when_it_has_an_extractor() -> None:
    planning = PlanningFactory.create(
        None,
        None,
        fixed_embed,
        VectorSearch(),
        60,
        section_extractor=FakeSectionExtractor(),
        sections_reader=FakeSectionsExtractor(),
    )

    assert isinstance(planning, SelfQueryPlanning)


@pytest.mark.parametrize(
    ("expander", "hyde"),
    [(FakeQueryExpander(["w"]), None), (None, FakePassageGenerator("p"))],
)
def test_the_factory_refuses_self_query_next_to_another_planning(
    expander: FakeQueryExpander | None, hyde: FakePassageGenerator | None
) -> None:
    with pytest.raises(ValueError, match="only one of"):
        PlanningFactory.create(
            expander,
            hyde,
            fixed_embed,
            VectorSearch(),
            60,
            section_extractor=FakeSectionExtractor(),
            sections_reader=FakeSectionsExtractor(),
        )


async def test_sections_that_cannot_be_read_are_a_503() -> None:
    def refused() -> AsyncSession:
        raise ConnectionRefusedError

    extractor = SectionsExtractor(cast("async_sessionmaker[AsyncSession]", refused))

    with pytest.raises(ServiceUnavailableError):
        await extractor.extract()
