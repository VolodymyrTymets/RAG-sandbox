"""The event sent for each finished chat turn. Task: RAG-6.13 (ADR-151).

It is a contract with the memory extractor (`--consume-turns`). It carries ids only, never the question or the answer: the consumer reads the turn from
the chat tables, which is where a soft-deleted account or chat stops being read, and the topic keeps no copy of what the user typed.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# `chat_messages.seq` is a bigint: a larger number names no message, and asking Postgres for it would fail the read of the event and loop the consumer.
MAX_SEQ = 2**63 - 1


class ChatTurnCompleted(BaseModel):
    """`chat.turn.completed`: a turn was stored. `seq` is the `seq` of its answer message, which names the turn inside the chat."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    account_id: Annotated[str, Field(min_length=1)]
    session_id: Annotated[str, Field(min_length=1)]
    seq: Annotated[int, Field(ge=1, le=MAX_SEQ)]
