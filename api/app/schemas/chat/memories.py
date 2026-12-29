"""The user's long-term memories as `GET /memories` returns them. Task: RAG-6.13 (ADR-151)."""

from datetime import datetime

from pydantic import BaseModel, Field


class MemoryItem(BaseModel):
    key: str = Field(description="The memory's id, for `DELETE /memories/{key}`.")
    text: str = Field(
        description="One short fact about the user, as the extractor wrote it."
    )
    updated_at: datetime = Field(description="When it was last written, UTC.")
