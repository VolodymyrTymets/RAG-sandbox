"""DocumentUploadService on a real Postgres. Task: RAG-7.1 (ADR-152)."""

import asyncio
import hashlib
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db import create_session_factory, utc_now
from app.core.errors import PayloadTooLargeError, ValidationFailedError
from app.models import Account, File
from app.schemas.embedding.document_events import UPLOAD_MIME_TYPE
from app.services.embedding.document_upload import DocumentUploadService

BODY = b"# Notes\n\nSome text.\n"


def service(session: AsyncSession, max_size: int = 1000) -> DocumentUploadService:
    return DocumentUploadService(session, max_size)


async def make_account(session: AsyncSession) -> str:
    account = Account(last_login_at=utc_now())
    session.add(account)
    await session.flush()
    return account.id


async def file_count(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(File))).scalar_one()


async def test_an_upload_is_stored_with_its_path_hash_and_bytes(
    db_session: AsyncSession,
) -> None:
    # Arrange
    admin = await make_account(db_session)

    # Act
    uploaded = await service(db_session).store(admin, "notes.md", BODY)

    # Assert
    assert uploaded.source_path == "uploads/notes.md"
    assert uploaded.content_hash == hashlib.sha256(BODY).hexdigest()
    assert uploaded.size == len(BODY)
    db_session.expunge_all()
    row = (await db_session.execute(select(File))).scalar_one()
    assert (row.id, row.name, row.mime_type, row.created_by_id) == (
        uploaded.file_id,
        "uploads/notes.md",
        UPLOAD_MIME_TYPE,
        admin,
    )
    assert (row.content, row.size) == (BODY, len(BODY))
    assert uploaded.event().file_id == uploaded.file_id


async def test_the_same_name_updates_the_row_and_keeps_the_first_owner(
    db_session: AsyncSession,
) -> None:
    # Arrange
    first = await make_account(db_session)
    second = await make_account(db_session)
    first_upload = await service(db_session).store(first, "notes.md", BODY)

    # Act
    again = await service(db_session).store(second, "notes.md", b"# New\n")

    # Assert
    assert again.file_id == first_upload.file_id
    assert again.content_hash == hashlib.sha256(b"# New\n").hexdigest()
    assert await file_count(db_session) == 1
    db_session.expunge_all()
    row = (await db_session.execute(select(File))).scalar_one()
    assert (row.content, row.created_by_id) == (b"# New\n", first)


async def test_two_names_are_two_rows(db_session: AsyncSession) -> None:
    admin = await make_account(db_session)

    one = await service(db_session).store(admin, "a.md", BODY)
    two = await service(db_session).store(admin, "b.md", BODY)

    assert one.file_id != two.file_id
    assert await file_count(db_session) == 2


async def test_a_clients_image_of_the_same_name_is_never_touched(
    db_session: AsyncSession,
) -> None:
    # Arrange: `/files` takes any name, so a client can own an image called like an upload.
    client = await make_account(db_session)
    admin = await make_account(db_session)
    image = File(
        name="uploads/notes.md",
        mime_type="image/png",
        size=3,
        created_by_id=client,
        content=b"png",
    )
    db_session.add(image)
    await db_session.flush()
    image_id = image.id

    # Act
    uploaded = await service(db_session).store(admin, "notes.md", BODY)

    # Assert
    assert uploaded.file_id != image_id
    db_session.expunge_all()
    kept = (
        await db_session.execute(select(File).where(File.id == image_id))
    ).scalar_one()
    assert (kept.content, kept.created_by_id) == (b"png", client)


async def test_a_soft_deleted_upload_is_not_reused(db_session: AsyncSession) -> None:
    # Arrange
    admin = await make_account(db_session)
    old = await service(db_session).store(admin, "notes.md", BODY)
    row = (await db_session.execute(select(File))).scalar_one()
    row.deleted = True
    await db_session.flush()

    # Act
    new = await service(db_session).store(admin, "notes.md", BODY)

    # Assert
    assert new.file_id != old.file_id


@pytest.mark.parametrize(
    "filename",
    [
        None,
        "",
        "notes.txt",
        "notes.MD",
        "../notes.md",
        "a/b.md",
        "my notes.md",
        ".md",
        ".hidden.md",
        "a" * 101 + ".md",
    ],
    ids=[
        "none",
        "empty",
        "txt",
        "upper",
        "parent",
        "slash",
        "space",
        "bare",
        "dot",
        "long",
    ],
)
async def test_a_name_that_is_not_a_plain_md_name_is_refused(
    db_session: AsyncSession, filename: str | None
) -> None:
    admin = await make_account(db_session)

    with pytest.raises(ValidationFailedError):
        await service(db_session).store(admin, filename, BODY)

    assert await file_count(db_session) == 0


@pytest.mark.parametrize(
    "content",
    [b"", b"  \n\n\t", b"\xff\xfe text", b"text\x00more"],
    ids=["empty", "blank", "not utf-8", "nul byte"],
)
async def test_a_body_that_cannot_be_ingested_is_refused(
    db_session: AsyncSession, content: bytes
) -> None:
    admin = await make_account(db_session)

    with pytest.raises(ValidationFailedError):
        await service(db_session).store(admin, "notes.md", content)

    assert await file_count(db_session) == 0


async def test_a_body_over_the_limit_is_413_and_one_at_the_limit_is_stored(
    db_session: AsyncSession,
) -> None:
    admin = await make_account(db_session)

    with pytest.raises(PayloadTooLargeError):
        await service(db_session, max_size=10).store(admin, "notes.md", b"x" * 11)
    assert await file_count(db_session) == 0

    await service(db_session, max_size=10).store(admin, "notes.md", b"x" * 10)
    assert await file_count(db_session) == 1


async def test_an_error_never_carries_the_name_or_the_text(
    db_session: AsyncSession,
) -> None:
    admin = await make_account(db_session)

    with pytest.raises(ValidationFailedError) as raised:
        await service(db_session).store(admin, "SECRET name.md", b"SECRET\xff")

    assert "SECRET" not in str(raised.value.body())


async def committed_account(db_engine: AsyncEngine) -> str:
    async with create_session_factory(db_engine)() as session, session.begin():
        return await make_account(session)


async def test_two_uploads_of_one_name_at_once_wait_for_each_other_and_share_a_row(
    db_engine: AsyncEngine,
) -> None:
    # Arrange: the first transaction holds the lock and has not committed.
    admin = await committed_account(db_engine)
    name = f"{uuid.uuid4().hex}.md"
    first = create_session_factory(db_engine)()
    second = create_session_factory(db_engine)()
    try:
        async with first.begin():
            first_upload = await service(first).store(admin, name, BODY)

            # Act: the second upload of the same name starts and cannot finish.
            waiting = asyncio.create_task(
                service(second).store(admin, name, b"# Two\n")
            )
            done, _pending = await asyncio.wait({waiting}, timeout=1.0)

            # Assert, while the lock is held.
            assert done == set()
        # The first transaction has committed: the second one goes on and updates the same row.
        second_upload = await asyncio.wait_for(waiting, timeout=5.0)
        await second.commit()
    finally:
        await first.close()
        await second.close()

    # Assert
    assert second_upload.file_id == first_upload.file_id
    async with AsyncSession(db_engine) as session:
        count = (
            await session.execute(
                select(func.count())
                .select_from(File)
                .where(File.name == f"uploads/{name}")
            )
        ).scalar_one()
    assert count == 1


async def test_an_upload_of_another_name_does_not_wait_for_the_lock(
    db_engine: AsyncEngine,
) -> None:
    admin = await committed_account(db_engine)
    first = create_session_factory(db_engine)()
    second = create_session_factory(db_engine)()
    try:
        async with first.begin():
            await service(first).store(admin, f"{uuid.uuid4().hex}.md", BODY)

            other = await asyncio.wait_for(
                service(second).store(admin, f"{uuid.uuid4().hex}.md", BODY),
                timeout=5.0,
            )
            await second.commit()
    finally:
        await first.close()
        await second.close()

    assert other.size == len(BODY)
