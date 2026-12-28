"""Applies a memory plan to the store. Task: RAG-6.13 (ADR-151).

The plan is the model's proposal; this is where it is checked again, because the store holds what the user is shown and what the rewrite reads.

- Each `add` gets a key derived from the event (`uuid5` of the chat, the turn's `seq` and the operation's place), and an `add` whose key exists is
  skipped: a turn that is delivered twice and planned the same way adds nothing the second time. The model can still word a fact differently when it is
  asked again; ADR-151 states that limit.
- An `update` re-reads its key just before it writes: `aput` is an upsert, so a memory the user deleted meanwhile would come back. The window between
  that read and the write is small and stated in ADR-151, not closed.
- A text that looks like an email address, a phone number or a secret is refused whatever the model said (`SENSITIVE_PATTERNS`).
- A text is one line of at most `MEMORY_TEXT_LIMIT` characters with no NUL byte (Postgres refuses it); a longer or empty one is refused, not cut, because a
  cut fact can say something else.
- A user holds at most `MEMORY_MAX_PER_USER` memories: an `add` beyond it is dropped.
"""

import logging
import re
import uuid
from dataclasses import dataclass

from langgraph.store.base import BaseStore

from app.core.memory_store import MEMORY_NAMESPACE, MemoryStoreUnavailableError
from app.services.chat.long_term_memory.memory_extractor import MemoryPlan
from app.services.chat.long_term_memory.memory_recall import STORE_ERRORS

logger = logging.getLogger(__name__)

# What the prompt asks the model not to store, caught again here for the kinds a pattern can see: an email address, a phone number, and a token
# or key. A second line behind the model, not a replacement: health and facts about other people have no pattern, and ADR-151 states that residual risk.
SENSITIVE_PATTERNS = (
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d"),
    re.compile(r"\b(?:sk|pk|ghp|gho|xox[abp]|AKIA)[-_A-Za-z0-9]{8,}"),
    re.compile(
        r"\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{24,}\b"
    ),
    re.compile(
        r"\b(?:password|passwd|api[ _-]?key|secret|token)\b\s*(?:is|=|:)", re.IGNORECASE
    ),
)

# The namespace of the derived keys: a constant, so the same turn gives the same keys in every process.
KEY_NAMESPACE = uuid.UUID("6f1a3c52-9d0e-4b7a-8e21-5c4d7a90b3e8")


@dataclass(frozen=True)
class WriteSummary:
    added: int = 0
    updated: int = 0
    deleted: int = 0
    dropped: int = 0

    @property
    def applied(self) -> int:
        return self.added + self.updated + self.deleted


class MemoryWriter:
    def __init__(self, store: BaseStore, max_per_user: int, text_limit: int) -> None:
        self._store = store
        self._max_per_user = max_per_user
        self._text_limit = text_limit

    @staticmethod
    def add_key(session_id: str, seq: int, index: int) -> str:
        """The key of the `index`th operation of the turn `seq` of a chat, the same whenever the same event is handled."""
        return str(uuid.uuid5(KEY_NAMESPACE, f"{session_id}:{seq}:{index}"))

    def _clean(self, text: str | None) -> str | None:
        """The text as one line, or `None` when it is empty, too long, holds a NUL byte or looks like an email address, a phone number or a secret."""
        one_line = " ".join((text or "").split())
        if not one_line or len(one_line) > self._text_limit or "\x00" in one_line:
            return None
        if any(pattern.search(one_line) for pattern in SENSITIVE_PATTERNS):
            return None
        return one_line

    async def apply(
        self, account_id: str, session_id: str, seq: int, plan: MemoryPlan
    ) -> WriteSummary:
        """Apply `plan` for this account; the log names counts, never a text (D8). A store that does not answer is `MemoryStoreUnavailableError`."""
        namespace = (MEMORY_NAMESPACE, account_id)
        added = updated = deleted = dropped = 0
        try:
            count = len(
                await self._store.asearch(namespace, limit=self._max_per_user + 1)
            )
            for index, op in enumerate(plan.ops):
                if op.action == "add":
                    text = self._clean(op.text)
                    key = self.add_key(session_id, seq, index)
                    if text is None or count >= self._max_per_user:
                        dropped += 1
                    elif await self._store.aget(namespace, key) is not None:
                        # The same event again: this operation was applied the first time.
                        continue
                    else:
                        await self._store.aput(namespace, key, {"text": text})
                        added += 1
                        count += 1
                elif op.action == "update":
                    text = self._clean(op.text)
                    if (
                        text is None
                        or op.key is None
                        or await self._store.aget(namespace, op.key) is None
                    ):
                        dropped += 1
                    else:
                        await self._store.aput(namespace, op.key, {"text": text})
                        updated += 1
                else:
                    if (
                        op.key is None
                        or await self._store.aget(namespace, op.key) is None
                    ):
                        dropped += 1
                    else:
                        await self._store.adelete(namespace, op.key)
                        deleted += 1
                        count -= 1
        except STORE_ERRORS as error:
            logger.warning("the memory store does not answer: %s", type(error).__name__)
            raise MemoryStoreUnavailableError(type(error).__name__) from None
        if dropped:
            logger.info("%d memory operations were dropped by the writer", dropped)
        return WriteSummary(added, updated, deleted, dropped)
