"""The extracted graphs of the chunks, kept on disk so that a fresh Neo4j (the eval's) does not pay for them again. Task: RAG-6.11 (GraphRAG).

As `ContextCache`: one JSON line per chunk, appended as it is written, so a stopped build loses nothing; the key holds everything that decides
the extraction and no database id. A chunk the model could not read twice has a `failed` line (`--skip-failed`): it is known, counted and not
asked again. A later line for the same key wins, so a retry that succeeds replaces the marker.
"""

import hashlib
import json
import logging
from pathlib import Path

from pydantic import ValidationError

from app.schemas.embedding.graph_entities import ChunkGraph

logger = logging.getLogger(__name__)

# api/assets/, git-ignored, beside the corpus and the contexts (ADR-114).
DEFAULT_CACHE_PATH = (
    Path(__file__).resolve().parents[3] / "assets" / "graph" / "entities.jsonl"
)


class EntityCache:
    def __init__(self, path: Path) -> None:
        self._path = path
        # A key with a graph, or with `None` for a failed chunk.
        self._entries: dict[str, ChunkGraph | None] = {}
        # True when the file ends in the middle of a line: the next line must not be glued to it.
        self._torn = False
        if path.exists():
            self._load()

    @staticmethod
    def key(
        *,
        model: str,
        prompt_version: int,
        num_predict: int,
        retry_temperature: float,
        retry_seed: int,
        source_path: str,
        chunk: str,
    ) -> str:
        # The path is in the prompt, so it is in the key; a database id is not.
        parts = [
            model,
            prompt_version,
            num_predict,
            retry_temperature,
            retry_seed,
            source_path,
            chunk,
        ]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def get(self, key: str) -> ChunkGraph | None:
        """The graph of a key, or `None` when it is unknown or failed (`is_failed` tells which)."""
        return self._entries.get(key)

    def is_failed(self, key: str) -> bool:
        return key in self._entries and self._entries[key] is None

    def has(self, key: str) -> bool:
        """True for a graph and for a failed marker: the model is not asked again."""
        return key in self._entries

    def put(self, key: str, graph: ChunkGraph) -> None:
        self._append({"key": key, "graph": graph.model_dump(mode="json")})
        self._entries[key] = graph

    def put_failed(self, key: str) -> None:
        self._append({"key": key, "failed": True})
        self._entries[key] = None

    def _append(self, entry: dict[str, object]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry) + "\n"
        with self._path.open("a", encoding="utf-8") as file:
            file.write("\n" + line if self._torn else line)
        self._torn = False

    def _load(self) -> None:
        text = self._path.read_text(encoding="utf-8", errors="replace")
        self._torn = bool(text) and not text.endswith("\n")
        broken = 0
        for line in text.splitlines():
            try:
                entry = json.loads(line)
                key = entry["key"]
                if not isinstance(key, str):
                    raise TypeError
                if entry.get("failed") is True:
                    self._entries[key] = None
                else:
                    self._entries[key] = ChunkGraph.model_validate(entry["graph"])
            except ValueError, KeyError, TypeError, ValidationError:
                # A build killed while writing leaves half a line; its chunk is extracted again.
                broken += 1
        if broken:
            logger.warning("%d unreadable lines in the entity cache", broken)
