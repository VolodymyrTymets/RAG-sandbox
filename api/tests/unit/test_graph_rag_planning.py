"""GraphRAG's planning, reader tiers and question extractor without a database or Neo4j (RAG-6.11, AC1, AC6, AC8, AC12)."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import async_sessionmaker
from utils.documents import FakeEmbeddings

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.graph_db import GraphUnavailableError
from app.services.retrievals.graph_rag.planning import GraphRag, GraphRagPlanning
from app.services.retrievals.graph_rag.question_entities import (
    QuestionEntitiesUnavailable,
    QuestionEntityExtractor,
)
from app.services.retrievals.graph_rag.reader import GraphReader
from app.services.retrievals.hybrid_search.vector import VectorSearch
from app.services.retrievals.multi_query.planning import MultiQueryPlanning
from app.services.retrievals.planning import PlanningFactory
from app.services.retrievals.service import RetrievalService
from app.services.retrievals.strategies import QueryVector, RankedId

QUESTION = "how do I protect a route, hidden-question-text"
GRAPH_LOGIN = "test-graph-login"


@dataclass
class Entities:
    names: list[str] | Exception

    async def extract(self, question: str) -> list[str]:
        if isinstance(self.names, Exception):
            raise self.names
        return self.names


@dataclass
class Reader:
    hits: list[RankedId] | Exception
    seen: list[Sequence[str]]

    async def read(self, entities: Sequence[str]) -> list[RankedId]:
        self.seen.append(entities)
        if isinstance(self.hits, Exception):
            raise self.hits
        return self.hits


def planning(entities: Entities, reader: Reader) -> GraphRagPlanning:
    return GraphRagPlanning(GraphRag(entities, reader), VectorSearch(), 60)


async def test_the_entities_of_the_question_lead_to_one_query_that_carries_the_ranked_chunks() -> (
    None
):
    hits = [RankedId("a", 0), RankedId("b", 1, "a")]
    reader = Reader(hits, [])

    queries = await planning(Entities(["guard"]), reader).queries(QUESTION)

    assert queries == [QueryVector(QUESTION, None, None, tuple(hits))]
    assert reader.seen == [["guard"]]


@pytest.mark.parametrize(
    ("names", "hits"),
    [([], [RankedId("a", 0)]), (["guard"], [])],
    ids=["no entity in the question", "no entity in the graph"],
)
async def test_nothing_is_planned_without_an_entity_or_a_hit(
    names: list[str], hits: list[RankedId]
) -> None:
    reader = Reader(hits, [])

    assert await planning(Entities(names), reader).queries(QUESTION) == []
    # With no entity the graph is not even asked.
    assert reader.seen == ([["guard"]] if names else [])


@pytest.mark.parametrize(
    "failure",
    [
        QuestionEntitiesUnavailable(),
        GraphUnavailableError("ServiceUnavailable"),
    ],
    ids=["the model", "the graph"],
)
async def test_a_dependency_that_does_not_answer_is_a_503_with_no_fallback(
    failure: Exception,
) -> None:
    broken = (
        planning(Entities(failure), Reader([], []))
        if isinstance(failure, QuestionEntitiesUnavailable)
        else planning(Entities(["guard"]), Reader(failure, []))
    )

    with pytest.raises(ServiceUnavailableError):
        await broken.queries(QUESTION)


def test_a_chunk_is_never_ranked_by_its_random_id() -> None:
    first = GraphRagPlanning.fuse(["q1", "q2"], ["g1", "g2", "g3"], 10, 60)
    # The same rankings under another assignment of ids: only the names change.
    second = GraphRagPlanning.fuse(["z9", "z1"], ["a3", "a2", "a1"], 10, 60)

    assert [first.index(name) for name in ("q1", "q2", "g1", "g2", "g3")] == [
        second.index(name) for name in ("z9", "z1", "a3", "a2", "a1")
    ]


def test_equal_scores_go_to_the_question_s_ranking_first_then_to_the_graph_s() -> None:
    # q1 and g1 both score 1/61; q2 and g2 both 1/62. Disjoint rankings: ties are routine.
    assert GraphRagPlanning.fuse(["q1", "q2"], ["g1", "g2"], 4, 60) == [
        "q1",
        "g1",
        "q2",
        "g2",
    ]


def test_a_chunk_both_rankings_hold_beats_one_a_single_ranking_puts_first() -> None:
    assert GraphRagPlanning.fuse(["a", "both"], ["both", "b"], 3, 60)[0] == "both"


def test_fusion_is_cut_to_the_pool() -> None:
    assert GraphRagPlanning.fuse(["a", "b"], ["c", "d"], 3, 60) == ["a", "c", "b"]


PLACED = {
    "near": (0.1, "b.md", 0),
    "far": (0.4, "a.md", 0),
    "tie-late": (0.2, "z.md", 1),
    "tie-early": (0.2, "z.md", 0),
    "tie-path": (0.2, "a.md", 7),
    "src": (0.9, "s.md", 0),
}


def test_chunks_are_ordered_by_tier_then_distance_then_file_then_index() -> None:
    hits = [
        RankedId("far", 0),
        RankedId("near", 1),
        RankedId("tie-late", 1),
        RankedId("tie-early", 1),
        RankedId("tie-path", 1),
    ]

    # `far` has the best tier; the rest tie on tier, so distance, then file, then index decide.
    assert GraphRagPlanning.order(hits, PLACED) == [
        "far",
        "near",
        "tie-path",
        "tie-early",
        "tie-late",
    ]


def test_a_chunk_that_is_not_live_is_dropped() -> None:
    assert GraphRagPlanning.order(
        [RankedId("gone", 0), RankedId("near", 1)], PLACED
    ) == ["near"]


def test_a_neighbour_counts_only_through_a_live_source_chunk() -> None:
    hits = [RankedId("near", 1, "gone"), RankedId("far", 1, "src")]

    assert GraphRagPlanning.order(hits, PLACED) == ["far"]


def test_a_chunk_reached_two_ways_keeps_its_best_tier() -> None:
    hits = [RankedId("far", 1, "src"), RankedId("far", 0), RankedId("near", 1)]

    assert GraphRagPlanning.order(hits, PLACED) == ["far", "near"]


def test_tiers_put_direct_before_neighbour_and_more_matched_entities_first() -> None:
    ranked = GraphReader.tiers(
        direct=[("one", 1), ("two", 2)], neighbours=[("n2", "src", 2), ("n1", "src", 1)]
    )

    assert {hit.chunk_id: hit.tier for hit in ranked} == {
        "two": 0,
        "one": 1,
        "n2": 2,
        "n1": 3,
    }
    assert [hit.via for hit in ranked] == [None, None, "src", "src"]


def test_equal_keys_share_a_tier() -> None:
    ranked = GraphReader.tiers(direct=[("a", 1), ("b", 1)], neighbours=[])

    assert [hit.tier for hit in ranked] == [0, 0]


class Structured:
    def __init__(self, reply: object) -> None:
        self._reply = reply
        self.prompt = ""

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompt = prompt
        if isinstance(self._reply, Exception):
            raise self._reply
        return self._reply


async def test_the_names_of_the_question_are_normalised_like_the_chunks() -> None:
    model = Structured({"entities": ["  Exception   Filter ", "guard", "GUARD", " "]})

    names = await QuestionEntityExtractor(model).extract(QUESTION)

    assert names == ["exception filter", "guard"]
    assert QUESTION in model.prompt


async def test_the_names_are_cut_to_the_cap() -> None:
    model = Structured({"entities": [f"entity {number}" for number in range(12)]})

    assert len(await QuestionEntityExtractor(model).extract(QUESTION)) == 8


@pytest.mark.parametrize(
    "reply",
    [
        OutputParserException("hidden-question-text"),
        httpx.ConnectError("refused"),
        {"entities": "reply-body-text"},
        {"entities": [1, 2]},
        {},
        None,
    ],
    ids=["parser", "down", "a string", "not names", "missing", "blank"],
)
async def test_a_reply_that_cannot_be_used_is_unavailable_and_nothing_is_logged_of_it(
    reply: object, caplog: pytest.LogCaptureFixture
) -> None:
    extractor = QuestionEntityExtractor(Structured(reply))

    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(QuestionEntitiesUnavailable) as caught,
    ):
        await extractor.extract(QUESTION)

    assert "hidden-question-text" not in caplog.text
    assert "reply-body-text" not in caplog.text
    assert "hidden-question-text" not in repr(caught.value.__cause__)


def test_the_extractor_exists_only_while_the_setting_is_on() -> None:
    assert QuestionEntityExtractor.from_settings(Settings()) is None


def test_a_graph_exists_only_while_the_setting_is_on() -> None:
    assert GraphRag.from_settings(Settings(), None) is None


def test_the_graph_needs_a_driver_when_the_setting_is_on() -> None:
    settings = Settings(
        retrieval_graph=True,
        neo4j_uri="bolt://localhost:7687",
        neo4j_password=SecretStr(GRAPH_LOGIN),
    )

    with pytest.raises(RuntimeError, match="no Neo4j driver"):
        GraphRag.from_settings(settings, None)


def graph() -> GraphRag:
    return GraphRag(Entities([]), Reader([], []))


async def test_the_factory_builds_the_graph_planning() -> None:
    made = PlanningFactory.create(
        None,
        None,
        FakeEmbeddings([0.0]).aembed_query,
        VectorSearch(),
        60,
        graph_rag=graph(),
    )

    assert isinstance(made, GraphRagPlanning)


async def test_the_factory_without_a_graph_is_unchanged() -> None:
    made = PlanningFactory.create(
        None, None, FakeEmbeddings([0.0]).aembed_query, VectorSearch(), 60
    )

    assert isinstance(made, MultiQueryPlanning)


async def test_a_graph_with_another_planning_is_refused() -> None:
    class Expander:
        variants = 3

        async def expand(self, question: str) -> list[str]:
            return []

    with pytest.raises(ValueError, match="only one"):
        PlanningFactory.create(
            Expander(),
            None,
            FakeEmbeddings([0.0]).aembed_query,
            VectorSearch(),
            60,
            graph_rag=graph(),
        )


def test_the_service_and_the_setting_must_agree() -> None:
    with pytest.raises(RuntimeError, match="disagree"):
        RetrievalService.from_settings(
            Settings(),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
            graph_rag=graph(),
        )
    with pytest.raises(RuntimeError, match="disagree"):
        RetrievalService.from_settings(
            Settings(
                retrieval_graph=True,
                neo4j_uri="bolt://localhost:7687",
                neo4j_password=SecretStr(GRAPH_LOGIN),
            ),
            async_sessionmaker(),
            FakeEmbeddings([0.0]),
            None,
        )
