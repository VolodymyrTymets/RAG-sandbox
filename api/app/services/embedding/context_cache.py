"""The written contexts, kept on disk so that a fresh database (the eval's) does not pay for them again. Task: RAG-6.9 (ADR-146).

One JSON line per context, appended as it is written, so a stopped build loses nothing. The key holds everything that decides the text and no
database id.
"""

import hashlib
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# api/assets/, git-ignored, beside the corpus (ADR-114).
DEFAULT_CACHE_PATH = (
    Path(__file__).resolve().parents[3] / "assets" / "contexts" / "contexts.jsonl"
)


class ContextCache:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._contexts: dict[str, str] = {}
        # True when the file ends in the middle of a line: the next line must not be glued to it.
        self._torn = False
        if path.exists():
            self._load()

    @staticmethod
    def key(
        *,
        model: str,
        prompt_version: int,
        window_size: int,
        window_start: int,
        num_ctx: int,
        num_predict: int,
        content_hash: str,
        chunk: str,
    ) -> str:
        parts = [
            model,
            prompt_version,
            window_size,
            window_start,
            num_ctx,
            num_predict,
            content_hash,
            chunk,
        ]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def get(self, key: str) -> str | None:
        return self._contexts.get(key)

    def put(self, key: str, context: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"key": key, "context": context}) + "\n"
        with self._path.open("a", encoding="utf-8") as file:
            file.write("\n" + line if self._torn else line)
        self._torn = False
        self._contexts[key] = context

    def _load(self) -> None:
        text = self._path.read_text(encoding="utf-8", errors="replace")
        self._torn = bool(text) and not text.endswith("\n")
        broken = 0
        for line in text.splitlines():
            try:
                entry = json.loads(line)
                key, context = entry["key"], entry["context"]
            except ValueError, KeyError, TypeError:
                # A build killed while writing leaves half a line; its context is written again.
                broken += 1
                continue
            if isinstance(key, str) and isinstance(context, str) and context:
                self._contexts[key] = context
        if broken:
            logger.warning("%d unreadable lines in the context cache", broken)
