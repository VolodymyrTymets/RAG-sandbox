"""The client of the local cross-encoder: a `llama-server --reranking` on the host. Task: RAG-6.2 (ADR-135).

Building the client opens no connection, so the app boots with the reranker down (as for Ollama, ADR-110).
"""

import logging
import math
from collections.abc import Sequence
from typing import Protocol

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class RerankUnavailable(Exception):
    """The reranker does not answer or refuses the call: no connection, a timeout, or a non-2xx status.

    Not a `ValueError`: `DEPENDENCY_ERRORS` holds that class, and a bad reply must never be read as "unreachable".
    """


class RerankError(RuntimeError):
    """The reranker answered 2xx, but not with one finite score per sent text. A bug, never a 503 (rule D5)."""


class Reranker(Protocol):
    """What the search needs of a reranker: the client below, or a fake in tests."""

    async def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class RerankerClient:
    def __init__(
        self,
        base_url: str,
        timeout: float,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # `transport` replaces the network in tests, the one boundary of this class.
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=timeout, transport=transport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def score(self, query: str, texts: Sequence[str]) -> list[float]:
        """One score per text, in the order of `texts`; higher is a better answer to `query`.

        The server returns its results sorted by score and its scores are raw logits (R0 of RAG-6.2), so the position of a
        result means nothing: each is placed by its `index`, and only the order of the scores is used.
        """
        if not texts:
            return []
        try:
            reply = await self._client.post(
                "/rerank", json={"query": query, "documents": list(texts)}
            )
            reply.raise_for_status()
        except httpx.HTTPStatusError as error:
            # The status says what happened; the body could hold the text that was sent (rule D8).
            logger.error(
                "reranker refused the call with status %s", error.response.status_code
            )
            raise RerankUnavailable("the reranker refused the call") from error
        except httpx.TransportError as error:
            # The class of the error, never its text or the request (rule D8).
            logger.error("reranker unreachable: %s", type(error).__name__)
            raise RerankUnavailable("the reranker is unreachable") from error
        return self._scores(reply, len(texts))

    @staticmethod
    def _scores(reply: httpx.Response, count: int) -> list[float]:
        try:
            body = reply.json()
        except ValueError as error:
            raise RerankError("the reranker reply is not JSON") from error
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list) or len(results) != count:
            raise RerankError(f"the reranker did not return {count} results")
        scores: list[float | None] = [None] * count
        for item in results:
            index = item.get("index") if isinstance(item, dict) else None
            value = item.get("relevance_score") if isinstance(item, dict) else None
            # `bool` is an `int`: a `true` is not a score.
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < count
            ):
                raise RerankError("the reranker returned an index out of range")
            if scores[index] is not None:
                raise RerankError("the reranker returned an index twice")
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(value)
            ):
                raise RerankError("the reranker returned a score that is not finite")
            scores[index] = float(value)
        # Every index is set: `count` results, none twice, none out of range.
        return [score for score in scores if score is not None]


def create_reranker(settings: Settings) -> RerankerClient | None:
    """The client the settings ask for, or `None` when reranking is off (the baseline)."""
    if not settings.retrieval_rerank:
        return None
    return RerankerClient(settings.rerank_url, settings.rerank_timeout)
