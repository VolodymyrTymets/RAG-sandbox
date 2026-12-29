"""Fakes of ingestion's two boundaries: the document store (`DocumentStore`, RAG-3.4) and the embedding model."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from langchain_core.embeddings import Embeddings
from ollama import ResponseError

from app.services.embedding.chunking import ChunkDraft
from app.services.embedding.document_store import StoredFile


@dataclass(frozen=True)
class SavedDocument:
    source_path: str
    content_hash: str
    drafts: list[ChunkDraft]
    embeddings: list[list[float]]


class FakeDocumentStore:
    def __init__(
        self,
        stored: dict[str, str] | None = None,
        *,
        read_error: Exception | None = None,
        save_error: Exception | None = None,
        soft_deleted: Collection[str] = (),
        uploads: dict[str, bytes] | None = None,
        upload_error: Exception | None = None,
    ) -> None:
        self._hashes = dict(stored or {})
        self._soft_deleted = frozenset(soft_deleted)
        self._read_error = read_error
        self._save_error = save_error
        self._saved: list[SavedDocument] = []
        self._closed = False
        # `file_id` to the bytes of the upload; the name is not checked here, the real store's test does that.
        self._uploads = dict(uploads or {})
        self._upload_error = upload_error
        self.upload_reads: list[tuple[str, str]] = []

    async def find(self, source_path: str) -> StoredFile | None:
        if self._read_error is not None:
            raise self._read_error
        content_hash = self._hashes.get(source_path)
        if content_hash is None:
            return None
        return StoredFile(content_hash, source_path in self._soft_deleted)

    async def save(
        self,
        source_path: str,
        content_hash: str,
        drafts: Sequence[ChunkDraft],
        embeddings: Sequence[list[float]],
    ) -> None:
        if self._save_error is not None:
            raise self._save_error
        self._hashes[source_path] = content_hash
        self._saved.append(
            SavedDocument(source_path, content_hash, list(drafts), list(embeddings))
        )

    async def read_upload(self, file_id: str, source_path: str) -> bytes | None:
        self.upload_reads.append((file_id, source_path))
        if self._upload_error is not None:
            raise self._upload_error
        return self._uploads.get(file_id)

    async def close(self) -> None:
        self._closed = True

    @property
    def saved(self) -> list[SavedDocument]:
        """Every file saved so far, in order (a copy)."""
        return list(self._saved)

    @property
    def closed(self) -> bool:
        return self._closed


class FakeEmbeddings(Embeddings):
    """A fixed vector for any text, or what Ollama's client would raise. The same shape as the retrieval test's fake."""

    def __init__(
        self,
        vector: list[float],
        error: Exception | None = None,
        *,
        refuses: str | None = None,
        busy_calls: int = 0,
    ) -> None:
        self._vector = vector
        self._error = error
        # Any call with a text holding `refuses` gets an HTTP 500, as does each of the first `busy_calls` calls.
        self._refuses = refuses
        self._busy_calls = busy_calls
        self._batches: list[list[str]] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_query(self, text: str) -> list[float]:
        raise NotImplementedError

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        if self._error is not None:
            raise self._error
        if self._busy_calls > 0:
            self._busy_calls -= 1
            raise ResponseError("server busy", 503)
        if self._refuses is not None and any(self._refuses in text for text in texts):
            raise ResponseError("unsupported value: NaN", 500)
        self._batches.append(list(texts))
        return [list(self._vector) for _ in texts]

    @property
    def batches(self) -> list[list[str]]:
        """The texts of every call, in order (a copy)."""
        return [list(batch) for batch in self._batches]
