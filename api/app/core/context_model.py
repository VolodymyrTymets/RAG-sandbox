"""The call to the local chat model that writes a chunk's context. Task: RAG-6.9 (ADR-146).

It posts to Ollama's `/api/chat` itself and does not use `ChatOllama` (`core/llm.py`), for one reason: a prompt longer than the model's context
is cut at the start without an error, and only the request field `truncate: false` makes Ollama refuse it instead. `ChatOllama` has no such field.
Building the client opens no connection.
"""

import logging
from typing import Protocol, Self

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

# A first call for a file reads the whole window before it answers: up to about two minutes was measured (R0 of RAG-6.9).
_TIMEOUT_SECONDS = 600.0


class ContextModelUnavailable(Exception):
    """Ollama does not answer or refuses the call. The text names the settings and never the URL or the prompt."""


class ContextPromptTooLong(Exception):
    """Ollama refused the prompt (400), which with `truncate: false` is what a prompt over the context does."""


class ContextModelError(RuntimeError):
    """Ollama answered 2xx with something that is not a chat reply. A bug, never "unreachable"."""


class ContextCompleting(Protocol):
    """What the context writer needs of a model: the client below, or a fake in tests."""

    async def complete(self, prompt: str) -> str: ...

    async def unload(self) -> None: ...


class ContextModel:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        num_ctx: int,
        num_predict: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # `transport` replaces the network in tests, the one boundary of this class.
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=_TIMEOUT_SECONDS, transport=transport
        )
        self._model = model
        self._num_ctx = num_ctx
        self._num_predict = num_predict

    @classmethod
    def from_settings(
        cls, settings: Settings, *, num_ctx: int, num_predict: int
    ) -> Self:
        return cls(
            settings.ollama_llm,
            settings.ollama_llm_model,
            num_ctx=num_ctx,
            num_predict=num_predict,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def unload(self) -> None:
        """Ask Ollama to drop the model from memory; the next `complete` loads it again, which takes seconds.

        Its server keeps the state of earlier prompts in RAM, up to 8 GB beside the model, about 1 GB for each file window: on the 16 GB
        machine a build swapped (R0 of RAG-6.9, rule P4). Unloading is the one way the API offers to free it.
        """
        await self._post("/api/generate", {"model": self._model, "keep_alive": 0})

    async def complete(self, prompt: str) -> str:
        """The model's reply to one user message, at temperature 0 and without thinking (as the chat, ADR-117)."""
        body = {
            "model": self._model,
            "stream": False,
            "think": False,
            "truncate": False,
            "options": {
                "temperature": 0,
                "num_ctx": self._num_ctx,
                "num_predict": self._num_predict,
            },
            "messages": [{"role": "user", "content": prompt}],
        }
        reply = await self._post("/api/chat", body)
        try:
            content = reply.json()["message"]["content"]
        except (ValueError, KeyError, TypeError) as error:
            raise ContextModelError("the Ollama reply is not a chat reply") from error
        if not isinstance(content, str):
            raise ContextModelError("the Ollama reply is not a chat reply")
        return content

    async def _post(self, path: str, body: dict[str, object]) -> httpx.Response:
        try:
            reply = await self._client.post(path, json=body)
            reply.raise_for_status()
        except httpx.HTTPStatusError as error:
            # The status only: the body and the request can hold text of the docs (rule D8).
            status = error.response.status_code
            # Only a chat call carries a prompt: a 400 of the unload call is not about its length.
            if status == httpx.codes.BAD_REQUEST and path == "/api/chat":
                raise ContextPromptTooLong(
                    f"Ollama refused the prompt (HTTP 400): it does not fit num_ctx={self._num_ctx}"
                ) from error
            raise ContextModelUnavailable(
                f"cannot get a context from Ollama (OLLAMA_LLM, OLLAMA_LLM_MODEL): HTTP {status}"
            ) from error
        except httpx.TransportError as error:
            raise ContextModelUnavailable(
                f"cannot get a context from Ollama (OLLAMA_LLM, OLLAMA_LLM_MODEL): {type(error).__name__}"
            ) from error
        return reply
