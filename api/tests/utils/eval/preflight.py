"""Asks a model host whether it is up and has its model, before minutes of work depend on it. Tasks: RAG-5.4 (ADR-130), RAG-6.2.a (ADR-136).

`ChatService` logs only the class of a connection error (rule D8), so a dead host would fail an eval run with a message that does not say which host.
This check names it. A failure is an `AssertionError`: a broken setup fails the run, never skips it (ADR-129).
"""

from pathlib import PurePosixPath
from urllib.parse import urlparse

import httpx

# The model the reranker runs are measured with (ADR-135): a run with another file is another measurement (P2).
PINNED_RERANK_MODEL = "bge-reranker-v2-m3-Q8_0.gguf"


class OllamaPreflight:
    @staticmethod
    def has_model(installed: list[str], model: str) -> bool:
        # `ollama list` shows `bge-m3:latest` for a model that is configured as `bge-m3`.
        return model in installed or f"{model}:latest" in installed

    @staticmethod
    async def check(
        host: str, model: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> str:
        """Returns a line for the progress log; raises `AssertionError` naming the host when it is down or lacks the model."""
        where = urlparse(host).netloc
        try:
            async with httpx.AsyncClient(timeout=5, transport=transport) as client:
                response = await client.get(f"{host.rstrip('/')}/api/tags")
                response.raise_for_status()
        except httpx.HTTPError as error:
            raise AssertionError(
                f"Ollama at {where} is not answering ({type(error).__name__}): start it, or fix the address in api/.env"
            ) from error
        installed = [item["name"] for item in response.json()["models"]]
        if not OllamaPreflight.has_model(installed, model):
            raise AssertionError(
                f"Ollama at {where} does not have the model {model}: run `ollama pull {model}`"
            )
        return f"ollama: {model} is available at {where}"


class RerankPreflight:
    @staticmethod
    def file_name(model: str) -> str:
        """The last part of a path of either kind: `scores.json` is public and a path holds a home folder."""
        return PurePosixPath(model.replace("\\", "/")).name

    @staticmethod
    async def check(url: str, transport: httpx.AsyncBaseTransport | None = None) -> str:
        """Returns the file name of the model the reranker server runs; raises `AssertionError` naming the host when it is down or runs another model.

        Read from `GET /v1/models`, which reports a bare file name; the `/rerank` reply and `/props` hold the full path (R0 of RAG-6.2.a).
        It confirms the file the server runs, not that it was started with `--reranking`: a server without the flag fails on its first `/rerank`.
        """
        where = urlparse(url).netloc
        try:
            async with httpx.AsyncClient(timeout=5, transport=transport) as client:
                response = await client.get(f"{url.rstrip('/')}/v1/models")
                response.raise_for_status()
        except httpx.HTTPError as error:
            raise AssertionError(
                f"the reranker at {where} is not answering ({type(error).__name__}): start llama-server (docs/RUNBOOK.md, Reranking), or fix RERANK_URL"
            ) from error
        try:
            reported = response.json()["data"][0]["id"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise AssertionError(
                f"the reranker at {where} did not say which model it runs"
            ) from error
        name = RerankPreflight.file_name(str(reported))
        if name != PINNED_RERANK_MODEL:
            raise AssertionError(
                f"the reranker at {where} runs {name}, not {PINNED_RERANK_MODEL}: a run with another model is another measurement"
            )
        return name
