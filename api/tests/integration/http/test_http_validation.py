import pytest
from utils.client import running_client

from app.config import Settings
from app.main import create_app
from app.schemas.auth.auth import SignInInput

# A fake value; repeated, it is over the 72-byte maximum of a password.
SUBMITTED_VALUE = "Zq7Xk9w"


async def test_a_bad_sign_in_body_names_every_bad_field(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = create_app(Settings())

    @app.post("/test-only/sign-in")
    async def sign_in(body: SignInInput) -> dict[str, str]:
        return {"email": body.email}

    async with running_client(app) as client:
        response = await client.post(
            "/test-only/sign-in",
            json={"email": "nope", "password": SUBMITTED_VALUE * 11, "admin": True},
        )

    error = response.json()["error"]
    assert (
        response.status_code,
        error["code"],
        {d["field"] for d in error["details"]},
    ) == (422, "VALIDATION_FAILED", {"email", "password", "admin"})
    assert SUBMITTED_VALUE not in response.text
    assert SUBMITTED_VALUE not in caplog.text


async def test_a_valid_sign_in_body_reaches_the_handler_with_a_lowercased_email() -> (
    None
):
    app = create_app(Settings())

    @app.post("/test-only/sign-in")
    async def sign_in(body: SignInInput) -> dict[str, str]:
        return {"email": body.email}

    async with running_client(app) as client:
        response = await client.post(
            "/test-only/sign-in",
            json={"email": "Ann@Example.com", "password": "longenough"},
        )

    assert (response.status_code, response.json()) == (
        200,
        {"email": "ann@example.com"},
    )
