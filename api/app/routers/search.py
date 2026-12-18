"""POST /search: the chunks of the docs nearest to a question, without asking the model. Task: RAG-3.6.

It is the retrieval step of the chat on its own (ADR-117), so what a question finds can be looked at. POST keeps the
question out of URLs and access logs (rule D8).
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.config import Settings
from app.core.errors import ErrorResponse
from app.core.security import TokenClaims
from app.dependencies import app_settings, current_account, get_retrieval_service
from app.schemas.chat.search import SearchRequest, SearchResponse, SearchResult
from app.services.chat.retrieval.service import RetrievalService

router = APIRouter(prefix="/search", tags=["search"])


@router.post(
    "",
    response_model=SearchResponse,
    responses={
        401: {"model": ErrorResponse, "description": "No valid access token"},
        503: {"model": ErrorResponse, "description": "Ollama or Postgres is down"},
    },
)
async def search(
    body: SearchRequest,
    # Listed before the service so that a bad token is a 401 even with no database.
    _claims: Annotated[TokenClaims, Depends(current_account)],
    service: Annotated[RetrievalService, Depends(get_retrieval_service)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> SearchResponse:
    """The nearest chunks, nearest first. An empty list means nothing is ingested; there is no relevance threshold."""
    chunks = await service.search(body.question, body.top_k or settings.retrieval_top_k)
    return SearchResponse(
        results=[SearchResult.model_validate(chunk) for chunk in chunks]
    )
