"""Stores an admin's Markdown upload in the `File` table. Task: RAG-7.1 (ADR-152).

The bytes stay in Postgres and the event that announces them carries no content (ADR-115). One row per name, updated in
place on a re-upload: an old event then fails its hash in the consumer and cannot bring an old text back (ADR-121). A
service flushes and the route commits (convention 2); the event is sent after the commit by `DocumentPublisher`.
"""

import hashlib
import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ErrorDetail, PayloadTooLargeError, ValidationFailedError
from app.models import File
from app.schemas.embedding.document_events import (
    UPLOAD_MIME_TYPE,
    UPLOAD_PREFIX,
    DocumentAdded,
)

# No path, no space, no leading dot: the name becomes `documents.source_path` and the key of the event.
_UPLOAD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md$")


@dataclass(frozen=True)
class UploadedDocument:
    file_id: str
    source_path: str
    content_hash: str
    size: int

    def event(self) -> DocumentAdded:
        return DocumentAdded(
            source_path=self.source_path,
            content_hash=self.content_hash,
            file_id=self.file_id,
        )


class DocumentUploadService:
    def __init__(self, session: AsyncSession, max_size: int) -> None:
        self._session = session
        self._max_size = max_size

    async def store(
        self, account_id: str, filename: str | None, content: bytes
    ) -> UploadedDocument:
        """Check the upload, then insert or update its `File` row and flush; the caller commits.

        Raises `PayloadTooLargeError` or `ValidationFailedError` before anything is written.
        """
        name = self._checked_name(filename)
        self._check_content(content)
        source_path = f"{UPLOAD_PREFIX}{name}"
        content_hash = hashlib.sha256(content).hexdigest()
        # Held to the end of the transaction: two uploads of one name wait for each other, so one row is updated twice
        # and not two rows inserted (`File.name` has no unique index). Other names do not wait.
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(source_path)))
        )
        row = (
            await self._session.scalars(
                select(File)
                .where(
                    File.name == source_path,
                    File.mime_type == UPLOAD_MIME_TYPE,
                    File.deleted.is_(False),
                )
                .order_by(File.created_at)
                .limit(1)
            )
        ).one_or_none()
        if row is None:
            row = File(
                name=source_path, mime_type=UPLOAD_MIME_TYPE, created_by_id=account_id
            )
            self._session.add(row)
        # The owner stays the first uploader: a second admin replaces the text, not the row's owner.
        row.content = content
        row.size = len(content)
        await self._session.flush()
        return UploadedDocument(row.id, source_path, content_hash, len(content))

    @staticmethod
    def _detail(message: str, error_type: str) -> list[ErrorDetail]:
        # Fixed text only: never the file name or its bytes (rule D8).
        return [{"in": "body", "field": "file", "message": message, "type": error_type}]

    @staticmethod
    def _checked_name(filename: str | None) -> str:
        if filename is None or _UPLOAD_NAME.fullmatch(filename) is None:
            raise ValidationFailedError(
                details=DocumentUploadService._detail(
                    "File name must be a plain name ending in .md",
                    "document_name_not_allowed",
                )
            )
        return filename

    def _check_content(self, content: bytes) -> None:
        if len(content) > self._max_size:
            raise PayloadTooLargeError(
                details=self._detail("File is too large", "file_too_large")
            )
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationFailedError(
                details=self._detail("File is not UTF-8 text", "document_not_utf8")
            ) from None
        # Nothing but white space has no chunk: replacing a live document with it would erase it from the search.
        if not text.strip():
            raise ValidationFailedError(
                details=self._detail("File is empty", "document_empty")
            )
        # Postgres text cannot hold a NUL byte, and the consumer would skip the file anyway.
        if "\x00" in text:
            raise ValidationFailedError(
                details=self._detail("File holds a NUL byte", "document_has_nul")
            )
