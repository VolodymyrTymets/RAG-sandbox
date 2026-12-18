"""POST /api/v1/search over HTTP with a fake retriever. Task: RAG-3.6.

The database and Ollama are the boundaries here, so the retriever is faked; the route, the auth, the validation, the
error handlers and the middleware are the real ones. The query itself is tested on a real Postgres in
`tests/integration/db/test_db_retrieval_service.py`.
"""

import httpx
import pytest
from fastapi import FastAPI
from utils.chat import CHUNK, FakeRetriever
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.security import TokenType, issue_token
from app.dependencies import get_retrieval_service
from app.main import create_app
from app.services.chat.retrieval.chunks import RetrievedChunk

PATH = "/api/v1/search"
QUESTION = {"question": "What is a guard?"}
# Tokens carry a UUID subject; the route reads no account, so none has to exist.
ACCOUNT_ID = "33333333-3333-4333-8333-333333333333"


# Built inside a function, not at import: the autouse fixture isolates the environment only for the test itself,
# and an import-time `Settings()` would read the developer's own DATABASE_URL.
def make_settings(top_k: int = 5) -> Settings:
    return Settings(
        jwt_secret=ACCESS_KEY,
        jwt_refresh_token_secret=REFRESH_KEY,
        retrieval_top_k=top_k,
    )


def auth_header() -> dict[str, str]:
    token = issue_token(make_settings(), ACCOUNT_ID, TokenType.ACCESS)
    return {"Authorization": f"Bearer {token}"}


def make_app(retriever: FakeRetriever, top_k: int = 5) -> FastAPI:
    app = create_app(make_settings(top_k))
    app.dependency_overrides[get_retrieval_service] = lambda: retriever
    return app


async def post(
    app: FastAPI, json: dict[str, object], headers: dict[str, str] | None = None
) -> httpx.Response:
    async with running_client(app) as client:
        return await client.post(PATH, json=json, headers=headers)


async def test_the_chunks_are_returned_in_the_order_the_search_gave_them() -> None:
    far = RetrievedChunk("c2", "pipes.md", (), "Pipes transform input.", 0.5)
    app = make_app(FakeRetriever([CHUNK, far]))

    response = await post(app, json=dict(QUESTION), headers=auth_header())

    assert response.status_code == 200
    assert response.json() == {
        "results": [
            {
                "chunk_id": "c1",
                "source_path": "guards.md",
                "headings": ["Guards"],
                "content": "Guards decide access.",
                "distance": 0.25,
            },
            {
                "chunk_id": "c2",
                "source_path": "pipes.md",
                "headings": [],
                "content": "Pipes transform input.",
                "distance": 0.5,
            },
        ]
    }


async def test_without_top_k_the_search_takes_the_retrieval_top_k_setting() -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever, top_k=3)

    await post(app, json=dict(QUESTION), headers=auth_header())

    assert retriever.calls == [("What is a guard?", 3)]


@pytest.mark.parametrize("top_k", [1, 20])
async def test_a_given_top_k_replaces_the_setting(top_k: int) -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever)

    response = await post(app, json={**QUESTION, "top_k": top_k}, headers=auth_header())

    assert response.status_code == 200
    assert retriever.calls == [("What is a guard?", top_k)]


async def test_the_question_is_trimmed_before_it_is_used() -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever)

    await post(app, json={"question": "  What is a guard?  "}, headers=auth_header())

    assert retriever.calls == [("What is a guard?", 5)]


async def test_an_empty_corpus_is_a_200_with_no_results() -> None:
    app = make_app(FakeRetriever([]))

    response = await post(app, json=dict(QUESTION), headers=auth_header())

    assert (response.status_code, response.json()) == (200, {"results": []})


async def test_a_dependency_that_is_down_is_a_503_in_the_standard_shape() -> None:
    app = make_app(FakeRetriever([], error=ServiceUnavailableError()))

    response = await post(app, json=dict(QUESTION), headers=auth_header())

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(dict(QUESTION), id="a valid body"),
        pytest.param({"question": ""}, id="a bad body"),
    ],
)
async def test_a_request_without_a_token_is_a_401_and_nothing_is_searched(
    body: dict[str, object],
) -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever)

    response = await post(app, json=body)

    assert (response.status_code, retriever.calls) == (401, [])


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"question": ""}, id="empty"),
        pytest.param({"question": "   \n "}, id="only whitespace"),
        pytest.param({"question": "x" * 2001}, id="too long"),
        pytest.param({**QUESTION, "top_k": 0}, id="top_k 0"),
        pytest.param({**QUESTION, "top_k": 21}, id="top_k 21"),
    ],
)
async def test_a_bad_body_is_a_422_in_the_standard_shape_and_nothing_is_searched(
    body: dict[str, object],
) -> None:
    retriever = FakeRetriever([CHUNK])
    app = make_app(retriever)

    response = await post(app, json=body, headers=auth_header())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert retriever.calls == []
