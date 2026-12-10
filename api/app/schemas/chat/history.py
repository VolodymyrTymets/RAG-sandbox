"""The stored chats as `GET /chat/sessions` and `GET /chat/sessions/{session_id}/messages` return them. Task: RAG-4.4."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import ChatMessageRole
from app.schemas.chat.chat import SourceItem


class ChatSessionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str | None = Field(description="The start of the chat's first question.")
    created_at: datetime = Field(description="UTC.")
    updated_at: datetime | None = Field(
        description="When the last turn was stored, UTC."
    )


class ChatMessageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: ChatMessageRole
    content: str
    created_at: datetime = Field(description="UTC.")
    sources: list[SourceItem] = Field(
        description="What the `sources` event listed; empty for a question and for a 'not found' answer."
    )
