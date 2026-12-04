"""The routes removed in RAG-1.1 (ADR-107) answer 404. No database: the lifespan is not run."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/otp/request",
        "/api/v1/auth/otp/verify",
        "/api/v1/auth/sign-up",
        "/api/v1/auth/password/restore",
        "/api/v1/auth/password/reset",
    ],
)
def test_a_removed_route_answers_404(path: str) -> None:
    client = TestClient(create_app(Settings()))

    response = client.post(path, json={})

    assert (response.status_code, response.json()["error"]["code"]) == (
        404,
        "NOT_FOUND",
    )
