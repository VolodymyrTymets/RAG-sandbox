"""FilesService: create, rename, replace and read a file's metadata. Ports the Node `FilesService`. Tasks: 8.2, 8.3 (the size, type and owner checks are services/files/file_assert.py, task 8.1).

The shape of a service (class over a session, flush but never commit) is ADR-0021. Differences from Node, on purpose
(ENDPOINTS decision 10): a file is created with its bytes, and its size and mime type come from the upload, never from the client.
"""

from dataclasses import dataclass

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.validation import FileName
from app.models import File
from app.services.files.file_assert import FileAssertService, media_type

_FILE_NAME = TypeAdapter(FileName)


@dataclass(frozen=True)
class FileContent:
    """What the content route sends: plain data, so the route needs no ORM object (`project-structure.md` rule 6)."""

    content: bytes
    mime_type: str | None


def _name_or_filename(name: str | None, filename: str | None) -> str | None:
    """The name sent by the client; without one, the upload's filename if it passes the `FileName` limits, else `None`.

    A filename comes from the client's disk and is not checked by the route, so a long one or one with control characters
    is dropped rather than stored (a `name` with the same text would have been refused).
    """
    if name:
        return name
    if not filename:
        return None
    try:
        return _FILE_NAME.validate_python(filename)
    except ValidationError:
        return None


class FilesService:
    def __init__(self, session: AsyncSession, file_assert: FileAssertService) -> None:
        self._session = session
        self._file_assert = file_assert

    async def create(
        self,
        account_id: str,
        content: bytes,
        mime_type: str | None,
        filename: str | None,
        name: str | None,
    ) -> File:
        """Store an upload for `account_id` and flush; the caller commits (ADR-0021).

        Raises `PayloadTooLargeError` or `ValidationFailedError` (8.1) before anything is written.
        """
        self._file_assert.assert_upload(len(content), mime_type)
        file = File(
            name=_name_or_filename(name, filename),
            mime_type=media_type(mime_type or ""),
            size=len(content),
            created_by_id=account_id,
            content=content,
        )
        self._session.add(file)
        await self._session.flush()
        return file

    async def update(
        self,
        file_id: str,
        account_id: str,
        *,
        name: str | None = None,
        content: bytes | None = None,
        mime_type: str | None = None,
    ) -> File:
        """Rename the caller's file and/or replace its bytes, size and mime type together, and flush; the caller commits.

        `ForbiddenError` for an unknown, foreign or soft-deleted file (checked first, so a stranger learns nothing about
        the limits); a new `content` is checked against the limits again before anything is changed. A `name` of `None`
        means "not sent": a name cannot be cleared.
        """
        file = await self._file_assert.get_owned_file(file_id, account_id)
        if content is not None:
            self._file_assert.assert_upload(len(content), mime_type)
            file.content = content
            file.size = len(content)
            file.mime_type = media_type(mime_type or "")
        if name:
            file.name = name
        await self._session.flush()
        return file

    async def get(self, file_id: str, account_id: str) -> File:
        """The caller's file with its metadata and without its bytes (`ForbiddenError` as in `update`)."""
        return await self._file_assert.get_owned_file(file_id, account_id)

    async def get_content(self, file_id: str, account_id: str) -> FileContent:
        """The stored bytes and mime type of the caller's file. Reads only: nothing is flushed or changed.

        The owner check comes first, so an unknown, foreign or soft-deleted file is the same `ForbiddenError` as for the
        metadata. A row with no stored bytes (only Node's two-step upload could make one, ENDPOINTS decision 19) is
        `NotFoundError`. The bytes are selected here because `get_owned_file` leaves `content` unloaded on purpose (task 8.1).
        """
        file = await self._file_assert.get_owned_file(file_id, account_id)
        content = await self._session.scalar(
            select(File.content).where(File.id == file.id)
        )
        if content is None:
            raise NotFoundError
        return FileContent(content=content, mime_type=file.mime_type)
