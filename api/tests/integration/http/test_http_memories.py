"""GET /api/v1/memories and DELETE /api/v1/memories/{key} on a real Postgres and a real store. Task: RAG-6.13 (ADR-151).

The auth, the account tables and the store (`AsyncPostgresStore` on the test database, with offline word embeddings) are the real ones; the memories are
written straight to the store, as the `memory` service does.
"""

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.auth import register_and_sign_in
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings
from app.core.memory_store import MEMORY_NAMESPACE
from app.main import create_app
from app.models import Account, AccountProfile

PATH = "/api/v1/memories"
PHRASE = "a long enough password"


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


def email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


async def account_id_of(engine: AsyncEngine, address: str) -> str:
    async with AsyncSession(engine) as session:
        found = await session.scalar(
            select(AccountProfile.account_id).where(AccountProfile.email == address)
        )
    assert found is not None
    return found


async def remember(app: FastAPI, account_id: str, key: str, text: str) -> None:
    await app.state.memory_store.aput(
        (MEMORY_NAMESPACE, account_id), key, {"text": text}
    )


async def holds(app: FastAPI, account_id: str, key: str) -> bool:
    item = await app.state.memory_store.aget((MEMORY_NAMESPACE, account_id), key)
    return item is not None


async def sign_in_new(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> tuple[dict[str, str], str]:
    address = email()
    headers = (await register_and_sign_in(client, engine, address, PHRASE)).headers
    return headers, await account_id_of(engine, address)


async def test_the_list_holds_the_callers_memories_newest_first(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, me = await sign_in_new(client, db_engine)
    await remember(asgi_app, me, "old", "The user uses Prisma.")
    await remember(asgi_app, me, "new", "The user prefers short answers.")

    response = await client.get(PATH, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [(item["key"], item["text"]) for item in body["items"]] == [
        ("new", "The user prefers short answers."),
        ("old", "The user uses Prisma."),
    ]
    assert set(body["items"][0]) == {"key", "text", "updated_at"}


async def test_the_list_never_shows_another_accounts_memories(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    mine, me = await sign_in_new(client, db_engine)
    _theirs, other = await sign_in_new(client, db_engine)
    await remember(asgi_app, me, "mine", "The user uses Prisma.")
    await remember(asgi_app, other, "theirs", "The user uses Redis.")

    response = await client.get(PATH, headers=mine)

    assert [item["key"] for item in response.json()["items"]] == ["mine"]


async def test_the_list_pages_and_sorts_by_updated_at(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, me = await sign_in_new(client, db_engine)
    for key in ("a", "b", "c"):
        await remember(asgi_app, me, key, f"The user uses tool {key}.")

    newest = await client.get(PATH, params={"limit": 2, "offset": 0}, headers=headers)
    rest = await client.get(PATH, params={"limit": 2, "offset": 2}, headers=headers)
    oldest = await client.get(PATH, params={"sort": "updated_at:asc"}, headers=headers)

    assert [item["key"] for item in newest.json()["items"]] == ["c", "b"]
    assert [item["key"] for item in rest.json()["items"]] == ["a"]
    assert (newest.json()["total"], rest.json()["total"]) == (3, 3)
    assert [item["key"] for item in oldest.json()["items"]] == ["a", "b", "c"]


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"sort": "text"}, id="a field that is not sortable"),
        pytest.param({"sort": "updated_at:sideways"}, id="a bad direction"),
        pytest.param({"search": "prisma"}, id="a search"),
    ],
)
async def test_a_sort_or_search_the_route_does_not_support_is_a_422(
    client: httpx.AsyncClient, db_engine: AsyncEngine, params: dict[str, str]
) -> None:
    headers, _me = await sign_in_new(client, db_engine)

    response = await client.get(PATH, params=params, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"


async def test_a_delete_removes_the_memory_for_good(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, me = await sign_in_new(client, db_engine)
    await remember(asgi_app, me, "gone", "The user uses Prisma.")
    await remember(asgi_app, me, "kept", "The user uses Jest.")

    response = await client.delete(f"{PATH}/gone", headers=headers)

    assert (response.status_code, response.content) == (204, b"")
    assert (await holds(asgi_app, me, "gone"), await holds(asgi_app, me, "kept")) == (
        False,
        True,
    )
    again = await client.delete(f"{PATH}/gone", headers=headers)
    assert again.status_code == 404


async def test_a_key_of_another_account_is_a_404_and_the_memory_stays(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    mine, _me = await sign_in_new(client, db_engine)
    _theirs, other = await sign_in_new(client, db_engine)
    await remember(asgi_app, other, "theirs", "The user uses Redis.")

    response = await client.delete(f"{PATH}/theirs", headers=mine)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"
    assert await holds(asgi_app, other, "theirs")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("GET", PATH, id="list"),
        pytest.param("DELETE", f"{PATH}/any", id="delete"),
    ],
)
async def test_a_request_without_a_token_is_a_401(
    client: httpx.AsyncClient, method: str, path: str
) -> None:
    response = await client.request(method, path)

    assert response.status_code == 401


async def test_a_deleted_account_with_a_valid_token_is_a_401(
    asgi_app: FastAPI, client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, me = await sign_in_new(client, db_engine)
    await remember(asgi_app, me, "k", "The user uses Prisma.")
    async with AsyncSession(db_engine) as session, session.begin():
        await session.execute(
            update(Account).where(Account.id == me).values(deleted=True)
        )

    listed = await client.get(PATH, headers=headers)
    removed = await client.delete(f"{PATH}/k", headers=headers)

    assert (listed.status_code, removed.status_code) == (401, 401)
    assert await holds(asgi_app, me, "k")


async def test_a_key_longer_than_the_limit_is_a_422(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, _me = await sign_in_new(client, db_engine)

    response = await client.delete(f"{PATH}/{'k' * 101}", headers=headers)

    assert response.status_code == 422


async def test_a_key_with_a_nul_byte_is_a_422_and_not_a_store_error(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    headers, _me = await sign_in_new(client, db_engine)

    response = await client.delete(f"{PATH}/a%00b", headers=headers)

    assert response.status_code == 422
