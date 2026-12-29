"""POST /api/v1/documents over HTTP on a real database. Task: RAG-7.1 (ADR-152).

The rules of the name and the body are tested in test_db_document_upload.py; the status codes, the guard and what reaches the fake_event_publisher are
tested here. The fake_event_publisher is a fake the test holds, put in place through `dependency_overrides`.
"""

import hashlib
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.client import running_client
from utils.events import FakeEventPublisher
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings
from app.core.db import create_session_factory
from app.core.security import TokenType, issue_token
from app.dependencies import get_document_publisher
from app.main import create_app
from app.models import Account, AccountRoleType, File
from app.schemas.embedding.document_events import DocumentAdded
from app.services.auth.account_role import AccountRoleService
from app.services.embedding.document_publisher import DocumentPublisher

PATH = "/api/v1/documents"
BODY = b"# Notes\n\nA phrase only the upload holds.\n"
TOPIC = "document.added"


def make_app(
    database_url: str, fake_event_publisher: FakeEventPublisher, max_size: int = 1000
) -> FastAPI:
    app = create_app(
        Settings(
            database_url=database_url,
            jwt_secret=ACCESS_KEY,
            jwt_refresh_token_secret=REFRESH_KEY,
            document_upload_max_size=max_size,
        )
    )
    document_publisher = DocumentPublisher(fake_event_publisher, TOPIC)
    app.dependency_overrides[get_document_publisher] = lambda: document_publisher
    return app


async def new_account(db_engine: AsyncEngine, role: AccountRoleType) -> str:
    """Commit an account holding `role` and return its id."""
    async with create_session_factory(db_engine)() as session, session.begin():
        account = Account(last_login_at=datetime.now(UTC).replace(tzinfo=None))
        session.add(account)
        await session.flush()
        await AccountRoleService(session).add_account_to_role(account.id, role)
        return account.id


def headers_for(account_id: str) -> dict[str, str]:
    settings = Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)
    token = issue_token(settings, account_id, TokenType.ACCESS)
    return {"Authorization": f"Bearer {token}"}


async def account_with(db_engine: AsyncEngine, role: AccountRoleType) -> dict[str, str]:
    """Commit an account holding `role` and return the headers of its access token."""
    return headers_for(await new_account(db_engine, role))


async def upload(
    client: httpx.AsyncClient,
    headers: dict[str, str] | None,
    content: bytes = BODY,
    filename: str = "notes.md",
) -> httpx.Response:
    return await client.post(
        PATH,
        headers=headers,
        files={"file": (filename, content, "application/octet-stream")},
    )


async def upload_rows(db_engine: AsyncEngine, name: str) -> int:
    async with AsyncSession(db_engine) as session:
        return (
            await session.execute(
                select(func.count()).select_from(File).where(File.name == name)
            )
        ).scalar_one()


async def test_an_admin_upload_is_202_stored_and_announced_once(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    # Arrange
    fake_event_publisher = FakeEventPublisher()
    admin = await account_with(db_engine, AccountRoleType.ADMIN)

    # Act
    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await upload(client, admin, filename="announced.md")

    # Assert
    digest = hashlib.sha256(BODY).hexdigest()
    assert response.status_code == 202
    assert response.json() == {
        "sourcePath": "uploads/announced.md",
        "contentHash": digest,
        "size": len(BODY),
    }
    (sent,) = fake_event_publisher.events
    assert (sent.topic, sent.key) == (TOPIC, "uploads/announced.md")
    assert isinstance(sent.event, DocumentAdded)
    assert (sent.event.content_hash, sent.event.file_id is not None) == (digest, True)
    assert await upload_rows(db_engine, "uploads/announced.md") == 1


async def test_a_client_is_403_and_nothing_is_stored_or_sent(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    fake_event_publisher = FakeEventPublisher()
    client_headers = await account_with(db_engine, AccountRoleType.CLIENT)

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await upload(client, client_headers, filename="by-client.md")

    assert (response.status_code, response.json()["error"]["code"]) == (
        403,
        "FORBIDDEN",
    )
    assert fake_event_publisher.events == []
    assert await upload_rows(db_engine, "uploads/by-client.md") == 0


async def test_no_token_is_401(module_database_url: str) -> None:
    fake_event_publisher = FakeEventPublisher()

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await upload(client, None)

    assert response.status_code == 401
    assert fake_event_publisher.events == []


async def test_a_second_upload_of_a_name_keeps_one_row_and_sends_a_second_event(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    fake_event_publisher = FakeEventPublisher()
    admin = await account_with(db_engine, AccountRoleType.ADMIN)

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        await upload(client, admin, filename="twice.md")
        again = await upload(client, admin, b"# Changed\n", filename="twice.md")

    assert again.status_code == 202
    assert await upload_rows(db_engine, "uploads/twice.md") == 1
    first, second = (sent.event for sent in fake_event_publisher.events)
    assert isinstance(first, DocumentAdded) and isinstance(second, DocumentAdded)
    assert first.file_id == second.file_id
    assert first.content_hash != second.content_hash


@pytest.mark.parametrize(
    ("content", "filename", "status", "code"),
    [
        (BODY, "notes.txt", 422, "VALIDATION_FAILED"),
        (BODY, "a b.md", 422, "VALIDATION_FAILED"),
        (b"\xff\xfe", "refused-utf.md", 422, "VALIDATION_FAILED"),
        (b"", "refused-empty.md", 422, "VALIDATION_FAILED"),
        (b"  \n\n", "refused-blank.md", 422, "VALIDATION_FAILED"),
        (b"x" * 1001, "refused-big.md", 413, "VALIDATION_FAILED"),
    ],
    ids=["extension", "space", "not utf-8", "empty", "blank", "over the limit"],
)
async def test_a_bad_upload_is_refused_and_nothing_is_stored_or_sent(
    module_database_url: str,
    db_engine: AsyncEngine,
    content: bytes,
    filename: str,
    status: int,
    code: str,
) -> None:
    fake_event_publisher = FakeEventPublisher()
    admin = await account_with(db_engine, AccountRoleType.ADMIN)

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await upload(client, admin, content, filename)

    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert fake_event_publisher.events == []
    assert await upload_rows(db_engine, f"uploads/{filename}") == 0


async def test_a_request_with_no_file_part_is_422(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    fake_event_publisher = FakeEventPublisher()
    admin = await account_with(db_engine, AccountRoleType.ADMIN)

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await client.post(PATH, headers=admin, data={"name": "x"})

    assert response.status_code == 422
    assert fake_event_publisher.events == []


async def test_a_bus_that_is_down_is_503_with_the_bytes_stored_and_a_retry_works(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    # Arrange
    fake_event_publisher = FakeEventPublisher(unreachable=True)
    admin = await account_with(db_engine, AccountRoleType.ADMIN)

    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        # Act
        down = await upload(client, admin, filename="retry.md")
        fake_event_publisher.recover()
        retried = await upload(client, admin, filename="retry.md")

    # Assert
    assert (down.status_code, down.json()["error"]["code"]) == (
        503,
        "SERVICE_UNAVAILABLE",
    )
    assert retried.status_code == 202
    assert await upload_rows(db_engine, "uploads/retry.md") == 1
    assert len(fake_event_publisher.events) == 1


async def test_a_deleted_admin_is_401_and_nothing_is_stored_or_sent(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    # Arrange: the role link stays live, as `require_roles` alone would let the token through.
    fake_event_publisher = FakeEventPublisher()
    account_id = await new_account(db_engine, AccountRoleType.ADMIN)
    async with AsyncSession(db_engine) as session, session.begin():
        await session.execute(
            update(Account).where(Account.id == account_id).values(deleted=True)
        )

    # Act
    async with running_client(
        make_app(module_database_url, fake_event_publisher)
    ) as client:
        response = await upload(
            client, headers_for(account_id), filename="by-deleted.md"
        )

    # Assert
    assert response.status_code == 401
    assert fake_event_publisher.events == []
    assert await upload_rows(db_engine, "uploads/by-deleted.md") == 0
