"""The request and the response of `POST /search`. Task: RAG-3.6."""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat.chat import Question

# The same upper bound as the `RETRIEVAL_TOP_K` setting (app/config.py).
MAX_TOP_K = 20


class SearchRequest(BaseModel):
    question: Question
    top_k: int | None = Field(
        default=None,
        ge=1,
        le=MAX_TOP_K,
        description="How many chunks to return; the `RETRIEVAL_TOP_K` setting when left out.",
    )


class SearchResult(BaseModel):
    """One chunk found for the question."""

    model_config = ConfigDict(from_attributes=True)

    chunk_id: str
    source_path: str
    headings: list[str]
    content: str
    distance: float = Field(
        description="Cosine distance to the question: 0 is the same direction, a larger value is a weaker match."
    )


class SearchResponse(BaseModel):
    results: list[SearchResult] = Field(description="Nearest first.")
