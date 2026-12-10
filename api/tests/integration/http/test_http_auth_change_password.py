"""POST /api/v1/auth/password/change over HTTP on a real database. Task: 7.5 (ports `change-password.e2e-spec.ts`).

The request has its own session, so rows are read and changed through `db_engine`; they stay for the module, so each test uses an address of its own.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine
from time_machine import TimeMachineFixture
from utils.auth import AuthTokens, register_and_sign_in
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings
from app.core.hashing import hash_secret, verify_secret
from app.core.logging import JsonFormatter
from app.main import create_app
from app.models import Account, AccountIdentity, AccountProfile

CHANGE_PATH = "/api/v1/auth/password/change"
SIGN_IN_PATH = "/api/v1/auth/sign-in"
REFRESH_PATH = "/api/v1/auth/refresh"
ACCOUNT_PATH = "/api/v1/account"
PHRASE = "correct-horse-battery"
NEW_PHRASE = "another-correct-horse"
INVALID_CREDENTIALS = {
    "error": {
        "code": "INVALID_CREDENTIALS",
        "message": "Invalid credentials",
        "details": [],
    }
}
UNAUTHORIZED = {
    "error": {
        "code": "UNAUTHORIZED",
        "message": "Authentication required",
        "details": [],
    }
}


def make_app(database_url: str) -> FastAPI:
    return create_app(
        Settings(
            app_env="test",
            database_url=database_url,
            jwt_secret=ACCESS_KEY,
            jwt_refresh_token_secret=REFRESH_KEY,
        )
    )


def unique_email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def change_body(current: str = PHRASE, new: str = NEW_PHRASE) -> dict[str, str]:
    return {"currentPassword": current, "newPassword": new}


async def identity_row(engine: AsyncEngine, email: str) -> Any:
    async with engine.connect() as connection:
        return (
            await connection.execute(
                select(
                    AccountIdentity.hash,
                    AccountIdentity.salt,
                    AccountIdentity.refresh_token.label("refresh_token"),
                )
                .join(
                    AccountProfile,
                    AccountProfile.account_id == AccountIdentity.account_id,
                )
                .where(AccountProfile.email == email)
            )
        ).one()


async def test_change_answers_204_stores_the_new_hash_and_clears_the_refresh_token_of_the_old_one(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)

        response = await client.post(
            CHANGE_PATH, headers=tokens.headers, json=change_body()
        )

    row = await identity_row(db_engine, email)
    assert (response.status_code, response.content) == (204, b"")
    assert (
        await verify_secret(NEW_PHRASE, row.hash),
        await verify_secret(PHRASE, row.hash),
        row.salt,
    ) == (True, False, None)
    assert row.refresh_token is None


async def test_after_a_change_the_old_password_fails_the_new_one_signs_in_and_the_old_refresh_token_is_rejected(
    module_database_url: str,
    db_engine: AsyncEngine,
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)
        await client.post(CHANGE_PATH, headers=tokens.headers, json=change_body())

        old = await client.post(SIGN_IN_PATH, json={"email": email, "password": PHRASE})
        new = await client.post(
            SIGN_IN_PATH, json={"email": email, "password": NEW_PHRASE}
        )
        refresh = await client.post(REFRESH_PATH, headers=tokens.refresh_headers)

    assert (old.status_code, old.json(), new.status_code) == (
        401,
        INVALID_CREDENTIALS,
        200,
    )
    assert (refresh.status_code, refresh.json()) == (401, UNAUTHORIZED)


async def test_the_access_token_used_for_the_change_still_opens_the_account(
    module_database_url: str,
    db_engine: AsyncEngine,
) -> None:
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, unique_email(), PHRASE)
        await client.post(CHANGE_PATH, headers=tokens.headers, json=change_body())

        account = await client.get(ACCOUNT_PATH, headers=tokens.headers)

    assert account.status_code == 200


async def test_a_wrong_current_password_is_invalid_credentials_and_changes_nothing(
    module_database_url: str,
    db_engine: AsyncEngine,
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)

        response = await client.post(
            CHANGE_PATH,
            headers=tokens.headers,
            json=change_body(current="not-the-phrase"),
        )
        # The refresh first: a successful sign-in replaces the stored refresh hash, so it would make this token stale for an unrelated reason.
        still_refreshes = await client.post(
            REFRESH_PATH, headers=tokens.refresh_headers
        )
        still_signs_in = await client.post(
            SIGN_IN_PATH, json={"email": email, "password": PHRASE}
        )

    assert (response.status_code, response.json()) == (401, INVALID_CREDENTIALS)
    assert (still_signs_in.status_code, still_refreshes.status_code) == (200, 200)


async def test_an_account_with_no_password_cannot_change_one(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)
        async with db_engine.begin() as connection:
            await connection.execute(
                update(AccountIdentity)
                .where(
                    AccountIdentity.account_id.in_(
                        select(AccountProfile.account_id).where(
                            AccountProfile.email == email
                        )
                    )
                )
                .values(hash=None)
            )

        response = await client.post(
            CHANGE_PATH, headers=tokens.headers, json=change_body()
        )

    assert (response.status_code, response.json()) == (401, INVALID_CREDENTIALS)


async def test_a_soft_deleted_account_cannot_change_its_password(
    module_database_url: str, db_engine: AsyncEngine
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)
        async with db_engine.begin() as connection:
            await connection.execute(
                update(Account)
                .where(
                    Account.id.in_(
                        select(AccountProfile.account_id).where(
                            AccountProfile.email == email
                        )
                    )
                )
                .values(deleted=True)
            )

        response = await client.post(
            CHANGE_PATH, headers=tokens.headers, json=change_body()
        )

    assert (response.status_code, response.json()) == (401, INVALID_CREDENTIALS)


INVALID_BODY = {"currentPassword": "", "newPassword": "x"}


@pytest.mark.parametrize(
    "headers_for",
    [
        pytest.param(lambda tokens: {}, id="missing"),
        pytest.param(lambda tokens: bearer("garbage"), id="garbage"),
        pytest.param(lambda tokens: bearer(tokens.refresh_token), id="refresh-token"),
    ],
)
async def test_a_bad_bearer_token_is_401_unauthorized_even_with_an_invalid_body(
    module_database_url: str,
    headers_for: Callable[[AuthTokens], dict[str, str]],
    db_engine: AsyncEngine,
) -> None:
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, unique_email(), PHRASE)

        response = await client.post(
            CHANGE_PATH, headers=headers_for(tokens), json=INVALID_BODY
        )

    assert (response.status_code, response.json()) == (401, UNAUTHORIZED)


async def test_an_expired_access_token_is_401_unauthorized_even_with_an_invalid_body(
    module_database_url: str,
    frozen_clock: TimeMachineFixture,
    db_engine: AsyncEngine,
) -> None:
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, unique_email(), PHRASE)
        # The default access lifetime is 15 minutes.
        frozen_clock.shift(timedelta(minutes=16))

        response = await client.post(
            CHANGE_PATH, headers=tokens.headers, json=INVALID_BODY
        )

    assert (response.status_code, response.json()) == (401, UNAUTHORIZED)


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"currentPassword": PHRASE, "newPassword": "short"}, "newPassword"),
        ({"currentPassword": PHRASE, "newPassword": "x" * 73}, "newPassword"),
        ({"currentPassword": PHRASE, "newPassword": "ab\x00cdefgh"}, "newPassword"),
        ({"currentPassword": "", "newPassword": NEW_PHRASE}, "currentPassword"),
        ({"currentPassword": PHRASE, "newPassword": NEW_PHRASE, "role": "x"}, "role"),
    ],
    ids=[
        "new-under-8-bytes",
        "new-over-72-bytes",
        "control-character",
        "empty-current",
        "unknown-key",
    ],
)
async def test_a_bad_body_is_422_naming_the_field(
    module_database_url: str,
    body: dict[str, str],
    field: str,
    db_engine: AsyncEngine,
) -> None:
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, unique_email(), PHRASE)

        response = await client.post(CHANGE_PATH, headers=tokens.headers, json=body)

    error = response.json()["error"]
    assert (response.status_code, error["code"]) == (422, "VALIDATION_FAILED")
    assert field in str(error["details"])
    assert (PHRASE not in response.text, NEW_PHRASE not in response.text) == (
        True,
        True,
    )


async def test_change_logs_no_password_hash_or_token(
    module_database_url: str,
    caplog: pytest.LogCaptureFixture,
    db_engine: AsyncEngine,
) -> None:
    email = unique_email()
    async with running_client(make_app(module_database_url)) as client:
        tokens = await register_and_sign_in(client, db_engine, email, PHRASE)
        caplog.set_level(logging.DEBUG)
        await client.post(
            CHANGE_PATH, headers=tokens.headers, json=change_body(current="wrong-one-1")
        )
        await client.post(CHANGE_PATH, headers=tokens.headers, json=change_body())
        await client.post(
            CHANGE_PATH,
            headers=tokens.headers,
            json={"currentPassword": PHRASE, "newPassword": "short"},
        )

    formatter = JsonFormatter()
    output = "\n".join(formatter.format(record) for record in caplog.records)
    leaked = [
        secret
        for secret in (
            PHRASE,
            NEW_PHRASE,
            "wrong-one-1",
            "$argon2",
            tokens.access_token,
            tokens.refresh_token,
        )
        if secret in output
    ]
    assert leaked == []


async def test_no_pooled_connection_is_held_while_either_password_step_runs(
    module_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    db_engine: AsyncEngine,
) -> None:
    # A caller with a valid token must not be able to fill the pool through the two Argon2 steps (verify the current, hash the new).
    app = make_app(module_database_url)
    steps: list[tuple[str, int]] = []

    async def watching_verify_secret(secret: str, hashed: str) -> bool:
        steps.append(("verify", app.state.engine.pool.checkedout()))
        return await verify_secret(secret, hashed)

    async def watching_hash_secret(secret: str) -> str:
        steps.append(("hash", app.state.engine.pool.checkedout()))
        return await hash_secret(secret)

    async with running_client(app) as client:
        tokens = await register_and_sign_in(client, db_engine, unique_email(), PHRASE)
        monkeypatch.setattr(
            "app.services.auth.password_auth.verify_secret", watching_verify_secret
        )
        monkeypatch.setattr(
            "app.services.auth.password_auth.hash_secret", watching_hash_secret
        )

        await client.post(CHANGE_PATH, headers=tokens.headers, json=change_body())

    assert steps == [("verify", 0), ("hash", 0)]
