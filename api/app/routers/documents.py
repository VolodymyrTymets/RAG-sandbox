"""/documents: an admin adds a Markdown file to the searchable docs. Task: RAG-7.1 (ADR-152).

The route stores the bytes and commits, then sends the `document.added` event; the `ingest` service chunks, embeds and stores the file
later, so the answer is 202 and says nothing about chunks. A bus that is down is a 503 after the commit: the bytes are stored and the
same upload sent again repeats the event.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import ErrorResponse
from app.core.security import TokenClaims
from app.dependencies import (
    get_document_publisher,
    get_document_upload_service,
    live_account,
    require_roles,
)
from app.models import AccountRoleType
from app.schemas.embedding.documents import DocumentUploadResponse
from app.services.embedding.document_publisher import DocumentPublisher
from app.services.embedding.document_upload import DocumentUploadService

router = APIRouter(prefix="/documents", tags=["documents"])

# Authenticate, then the role: a client is a 403 and nothing is stored or sent. `live_account` (on the route) also refuses a deleted
# account whose role link is still there: this route writes to the docs every account can search.
Admin = Annotated[TokenClaims, Depends(require_roles(AccountRoleType.ADMIN))]

_ERRORS: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "No valid access token"},
    403: {"model": ErrorResponse, "description": "The caller is not an admin"},
    413: {"model": ErrorResponse, "description": "The file is over the limit"},
    422: {
        "model": ErrorResponse,
        "description": "Not a plain `.md` name, or not UTF-8 text",
    },
    503: {
        "model": ErrorResponse,
        "description": "The file is stored but the event bus is down: upload it again",
    },
}


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DocumentUploadResponse,
    responses=_ERRORS,
    dependencies=[Depends(live_account)],
)
async def upload_document(
    claims: Admin,
    # The form is parsed before this runs, so the memory bound is the body-limit middleware, not a read here.
    file: Annotated[
        UploadFile, File(description="A Markdown file named `<name>.md`, UTF-8 text")
    ],
    document_upload_service: Annotated[
        DocumentUploadService, Depends(get_document_upload_service)
    ],
    document_publisher: Annotated[DocumentPublisher, Depends(get_document_publisher)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DocumentUploadResponse:
    """Store the file as `uploads/<name>` and queue it for ingestion; a name uploaded again replaces the earlier text."""
    # The type the browser declares is not trusted: the name and the UTF-8 decode are checked instead.
    uploaded = await document_upload_service.store(
        claims.account_id, file.filename, await file.read()
    )
    # Committed before the event, so the consumer never reads a row that is not there yet.
    await session.commit()
    await document_publisher.announce(uploaded.event())
    return DocumentUploadResponse(
        source_path=uploaded.source_path,
        content_hash=uploaded.content_hash,
        size=uploaded.size,
    )
