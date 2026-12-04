"""The `client` fixture (task 3.2): the real app over HTTP, with its lifespan run around the test."""

import logging

import httpx
import pytest
from fastapi import FastAPI
from utils.client import running_client

LIFESPAN_LOGGER = "app.main"


async def test_health_answers_through_the_client_fixture(
    client: httpx.AsyncClient,
) -> None:
    # WHY: /health is about the dependencies from RAG-1.5 on; this asks only whether the process is up (RAG-1.5).
    response = await client.get("/api/v1/health/live")

    assert (response.status_code, response.json()) == (200, {"status": "ok"})


async def test_the_lifespan_starts_before_the_call_and_stops_after_the_client_closes(
    asgi_app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=LIFESPAN_LOGGER)

    def lifespan_messages() -> list[str]:
        # Only the app's own logger: other INFO lines (httpx, SQLAlchemy) are not what this test is about.
        return [
            record.getMessage()
            for record in caplog.records
            if record.name == LIFESPAN_LOGGER
        ]

    seen: list[list[str]] = []

    async with running_client(asgi_app) as client:
        # WHY: /health is about the dependencies from RAG-1.5 on; this asks only whether the process is up (RAG-1.5).
        await client.get("/api/v1/health/live")
        seen.append(lifespan_messages())
    after = lifespan_messages()

    assert seen == [["application startup"]]
    assert after == ["application startup", "application shutdown"]
