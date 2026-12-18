"""The query planning is built only when multi-query is on. Task: RAG-6.4.0 (ADR-138)."""

from types import SimpleNamespace
from typing import cast

from fastapi import Request
from utils.query_expander import FakeQueryExpander

from app.config import Settings
from app.dependencies import get_retrieval_service
from app.services.chat.query_expander import QueryExpanding
from app.services.chat.retrieval.planning import MultiQueryPlanning


def request_with_expander(expander: QueryExpanding | None) -> Request:
    state = SimpleNamespace(
        session_factory=object(),
        embeddings=object(),
        reranker=None,
        query_expander=expander,
    )
    return cast(Request, SimpleNamespace(app=SimpleNamespace(state=state)))


def test_with_multi_query_off_no_planning_is_built() -> None:
    service = get_retrieval_service(request_with_expander(None), Settings())

    assert service.planning is None


def test_with_multi_query_on_the_multi_query_planning_is_built() -> None:
    expander = FakeQueryExpander(["another wording"])

    service = get_retrieval_service(
        request_with_expander(expander), Settings(retrieval_multi_query=True)
    )

    assert isinstance(service.planning, MultiQueryPlanning)
    assert service.expander is expander
    assert expander.calls == []
