"""Stored chats over HTTP: ask, then read back. Task: RAG-4.4 (ADR-123).

Postgres, the auth and the history service are the real ones; the retriever (embeddings) and the model are faked, as at
every test of the chat. The retrieved chunk is a real row, because a stored source points at it.
"""

import json
import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.auth import register_and_sign_in
from utils.chat import FakeModel, FakeRetriever
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings, get_settings
from app.dependencies import get_chat_service
from app.main import create_app
from app.models import Account, AccountProfile, Chunk, Document
from app.services.chat.chat import ChatService
from app.services.chat.retrieval import RetrievedChunk

STREAM = "/api/v1/chat/stream"
SESSIONS = "/api/v1/chat/sessions"
PASSWORD = "a long enough password"  # noqa: S105  # WHY: a throwaway account of a test database (RAG-4.4)
SOURCE = {"source_path": "guards.md", "headings": ["Guards"]}


@pytest.fixture
def asgi_app(module_database_url: str) -> FastAPI:
    """The shared fixture with the token keys that signing in needs."""
    return create_app(
        Settings(
            database_url=module_database_url,
            jwt_secret=ACCESS_KEY,
            jwt_refresh_token_secret=REFRESH_KEY,
        )
    )


def messages_path(session_id: str) -> str:
    return f"{SESSIONS}/{session_id}/messages"


def email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


async def add_chunk(engine: AsyncEngine) -> RetrievedChunk:
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        document = Document(
            source_path=f"{uuid.uuid4().hex}.md", title="t", content_hash="0" * 64
        )
        session.add(document)
        await session.flush()
        chunk = Chunk(
            document_id=document.id,
            chunk_index=0,
            content="Guards decide access.",
            embedding=[1.0] * get_settings().vector_dimension,
            chunk_metadata={"headings": ["Guards"]},
        )
        session.add(chunk)
        await session.flush()
        return RetrievedChunk(
            chunk.id, document.source_path, ("Guards",), chunk.content, 0.25
        )


async def use_chat(app: FastAPI, engine: AsyncEngine) -> dict[str, object]:
    """Put a chat service with a fake model on `app`; returns the source entry its answers list."""
    chunk = await add_chunk(engine)
    service = ChatService(
        FakeRetriever([chunk]), FakeModel(["A guard", " decides"]), top_k=5
    )
    app.dependency_overrides[get_chat_service] = lambda: service
    return {**SOURCE, "source_path": chunk.source_path}


async def ask(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    question: str,
    session_id: str | None = None,
) -> str:
    """Ask and return the chat's id from the `done` event."""
    body = {"question": question}
    if session_id is not None:
        body["session_id"] = session_id
    response = await client.post(STREAM, json=body, headers=headers)
    assert response.status_code == 200, response.text
    done = response.text.strip().split("\n\n")[-1].splitlines()
    assert done[0] == "event: done", response.text
    stored_in: str = json.loads(done[1].removeprefix("data: "))["session_id"]
    return stored_in


async def test_a_reloaded_chat_shows_the_earlier_messages_with_their_sources(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    source = await use_chat(asgi_app, db_engine)
    headers = (await register_and_sign_in(client, db_engine, email(), PASSWORD)).headers

    session_id = await ask(client, headers, "What is a guard?")
    again = await ask(client, headers, "And a pipe?", session_id)

    assert again == session_id
    response = await client.get(messages_path(session_id), headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 4
    assert [(m["role"], m["content"], m["sources"]) for m in body["items"]] == [
        ("user", "What is a guard?", []),
        ("assistant", "A guard decides", [source]),
        ("user", "And a pipe?", []),
        ("assistant", "A guard decides", [source]),
    ]
    second_page = await client.get(
        messages_path(session_id), params={"limit": 1, "offset": 1}, headers=headers
    )
    assert [m["id"] for m in second_page.json()["items"]] == [body["items"][1]["id"]]


async def test_the_list_holds_the_caller_s_chats_most_recently_used_first(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    await use_chat(asgi_app, db_engine)
    headers = (await register_and_sign_in(client, db_engine, email(), PASSWORD)).headers

    first = await ask(client, headers, "first question")
    second = await ask(client, headers, "second question")
    await ask(client, headers, "back to the first", first)
    response = await client.get(SESSIONS, headers=headers)

    body = response.json()
    assert (response.status_code, body["total"]) == (200, 2)
    assert [(chat["id"], chat["title"]) for chat in body["items"]] == [
        (first, "first question"),
        (second, "second question"),
    ]


async def test_another_account_sees_nothing_of_a_chat(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    await use_chat(asgi_app, db_engine)
    owner = (await register_and_sign_in(client, db_engine, email(), PASSWORD)).headers
    other = (await register_and_sign_in(client, db_engine, email(), PASSWORD)).headers
    session_id = await ask(client, owner, "What is a guard?")

    read = await client.get(messages_path(session_id), headers=other)
    write = await client.post(
        STREAM, json={"question": "q", "session_id": session_id}, headers=other
    )
    listed = await client.get(SESSIONS, headers=other)

    assert (read.status_code, read.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert (write.status_code, write.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert listed.json() == {"items": [], "total": 0}
    unchanged = await client.get(messages_path(session_id), headers=owner)
    assert unchanged.json()["total"] == 2


async def test_a_deleted_account_with_a_valid_token_is_a_401_on_the_chat_routes(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    await use_chat(asgi_app, db_engine)
    address = email()
    headers = (await register_and_sign_in(client, db_engine, address, PASSWORD)).headers
    session_id = await ask(client, headers, "What is a guard?")
    async with AsyncSession(db_engine) as session, session.begin():
        owner_id = await session.scalar(
            select(AccountProfile.account_id).where(AccountProfile.email == address)
        )
        await session.execute(
            update(Account).where(Account.id == owner_id).values(deleted=True)
        )

    responses = [
        await client.get(SESSIONS, headers=headers),
        await client.get(messages_path(session_id), headers=headers),
        await client.post(STREAM, json={"question": "q"}, headers=headers),
    ]

    assert [r.status_code for r in responses] == [401, 401, 401]


@pytest.mark.parametrize(
    "path",
    [
        pytest.param(SESSIONS, id="sessions"),
        pytest.param(messages_path("any"), id="messages"),
    ],
)
async def test_the_read_routes_need_a_token(
    client: httpx.AsyncClient, path: str
) -> None:
    response = await client.get(path)

    assert response.status_code == 401
