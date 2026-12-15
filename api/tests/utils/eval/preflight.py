"""Asks an Ollama host whether it is up and has a model, before minutes of work depend on it. Task: RAG-5.4 (ADR-130).

`ChatService` logs only the class of a connection error (rule D8), so a dead host would fail an eval run with a message that does not say which host.
This check names it. A failure is an `AssertionError`: a broken setup fails the run, never skips it (ADR-129).
"""

from urllib.parse import urlparse

import httpx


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
