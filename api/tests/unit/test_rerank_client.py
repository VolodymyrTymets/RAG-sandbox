"""RerankerClient over `httpx.MockTransport`, the network boundary (RAG-6.2, ADR-135)."""

import json
import logging
from collections.abc import Callable

import httpx
import pytest

from app.config import Settings
from app.core.rerank import (
    RerankerClient,
    RerankError,
    RerankUnavailable,
    create_reranker,
)

QUESTION = "a question that must never reach a log"
CHUNK = "chunk text that must never reach a log"


def client_for(handler: Callable[[httpx.Request], httpx.Response]) -> RerankerClient:
    return RerankerClient(
        "http://reranker.test", 5, transport=httpx.MockTransport(handler)
    )


def reply(
    results: object, status: int = 200
) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json={"results": results})


async def test_scores_follow_the_order_of_the_texts_not_of_the_reply() -> None:
    # The real server sorts its results by score (R0 of RAG-6.2).
    client = client_for(
        reply(
            [
                {"index": 1, "relevance_score": 7.5},
                {"index": 2, "relevance_score": -11.0},
                {"index": 0, "relevance_score": -11.5},
            ]
        )
    )

    scores = await client.score(QUESTION, ["a", "b", "c"])

    assert scores == [-11.5, 7.5, -11.0]


async def test_the_request_holds_the_question_and_the_texts_and_nothing_else() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 0, "relevance_score": 1.0},
                    {"index": 1, "relevance_score": 2.0},
                ]
            },
        )

    await client_for(handler).score("q", ["a", "b"])

    assert (seen[0].method, seen[0].url.path) == ("POST", "/rerank")
    assert json.loads(seen[0].content) == {"query": "q", "documents": ["a", "b"]}


async def test_no_text_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert await client_for(handler).score("q", []) == []


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("closed"),
    ],
    ids=["connect", "timeout", "protocol"],
)
async def test_a_lost_connection_is_unavailable_and_logs_the_class_only(
    error: httpx.TransportError, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with caplog.at_level(logging.ERROR), pytest.raises(RerankUnavailable):
        await client_for(handler).score(QUESTION, [CHUNK])

    assert type(error).__name__ in caplog.text
    assert QUESTION not in caplog.text
    assert CHUNK not in caplog.text


@pytest.mark.parametrize("status", [400, 404, 500, 503])
async def test_an_error_status_is_unavailable_and_logs_the_status_only(
    status: int, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=f"echo {QUESTION} {CHUNK}")

    with caplog.at_level(logging.ERROR), pytest.raises(RerankUnavailable):
        await client_for(handler).score(QUESTION, [CHUNK])

    assert str(status) in caplog.text
    assert QUESTION not in caplog.text
    assert CHUNK not in caplog.text


@pytest.mark.parametrize(
    "results",
    [
        [{"index": 0, "relevance_score": 1.0}],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": 0, "relevance_score": 2.0},
        ],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": 2, "relevance_score": 2.0},
        ],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": -1, "relevance_score": 2.0},
        ],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": True, "relevance_score": 2.0},
        ],
        [{"index": 0, "relevance_score": 1.0}, {"index": 1}],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": 1, "relevance_score": "high"},
        ],
        [
            {"index": 0, "relevance_score": 1.0},
            {"index": 1, "relevance_score": True},
        ],
        [{"index": 0, "relevance_score": 1.0}, "not an object"],
        None,
        "not a list",
    ],
    ids=[
        "too-few",
        "duplicate-index",
        "index-too-large",
        "negative-index",
        "boolean-index",
        "missing-score",
        "string-score",
        "boolean-score",
        "not-an-object",
        "no-results",
        "results-not-a-list",
    ],
)
async def test_a_reply_without_one_score_per_text_is_a_bug_not_unavailable(
    results: object,
) -> None:
    with pytest.raises(RerankError) as caught:
        await client_for(reply(results)).score("q", ["a", "b"])

    assert not isinstance(caught.value, RerankUnavailable)


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
async def test_a_score_that_is_not_finite_is_a_bug(literal: str) -> None:
    body = '{"results": [{"index": 0, "relevance_score": ' + literal + "}]}"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with pytest.raises(RerankError, match="finite"):
        await client_for(handler).score("q", ["a"])


@pytest.mark.parametrize("body", ["not json", "[1, 2]", ""])
async def test_a_reply_that_is_not_a_json_object_with_results_is_a_bug(
    body: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with pytest.raises(RerankError):
        await client_for(handler).score("q", ["a"])


def test_the_two_errors_are_not_caught_by_the_same_handler() -> None:
    # `DEPENDENCY_ERRORS` of health.py holds `ValueError`: a bad reply must not be one (ADR-135).
    assert not issubclass(RerankError, ValueError)
    assert not issubclass(RerankUnavailable, RerankError)
    assert not issubclass(RerankError, RerankUnavailable)


def test_no_client_is_built_while_reranking_is_off() -> None:
    assert create_reranker(Settings()) is None


async def test_a_client_is_built_from_the_settings_when_reranking_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_RERANK", "true")
    monkeypatch.setenv("RERANK_URL", "http://host.docker.internal:8081")

    client = create_reranker(Settings())

    assert isinstance(client, RerankerClient)
    await client.aclose()
