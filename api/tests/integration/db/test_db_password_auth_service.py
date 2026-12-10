"""PasswordAuthService on a real Postgres. Tasks: 7.3 (sign-in), 7.5 (change), ADR-0028."""

import asyncio
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from utils.locks import wait_for_a_lock_waiter

from app.core.db import create_session_factory
from app.core.errors import (
    InvalidCredentialsError,
)
from app.core.hashing import DUMMY_HASH, hash_secret, verify_secret
from app.models import (
    Account,
    AccountIdentity,
    AccountProfile,
)
from app.services.auth.account import AccountService
from app.services.auth.password_auth import PasswordAuthService

PHRASE = "correct-horse-battery"


def unique_email() -> str:
    # Commits persist for the module (the concurrent test), so every test uses an address of its own.
    return f"{uuid.uuid4().hex}@example.com"


def service(session: AsyncSession) -> PasswordAuthService:
    return PasswordAuthService(session)


async def new_account(session: AsyncSession, email: str) -> str:
    """The id of a `CLIENT` account whose password is `PHRASE`."""
    account = await AccountService(session).create_password_account(
        email, await hash_secret(PHRASE)
    )
    return account.id


async def identity_of(session: AsyncSession, account_id: str) -> AccountIdentity:
    result = await session.scalars(
        select(AccountIdentity).where(AccountIdentity.account_id == account_id)
    )
    return result.one()


async def sign_in(password_auth: PasswordAuthService, email: str, phrase: str) -> str:
    """The two steps the route runs, without its rollback between them (the savepoint session of `db_session` must keep the rows)."""
    credential = await password_auth.find_credential(email)
    return await password_auth.check(credential, phrase)


async def test_sign_in_returns_the_account_id_for_the_right_password(
    db_session: AsyncSession,
) -> None:
    email = unique_email()
    account_id = await new_account(db_session, email)

    assert await sign_in(service(db_session), email, PHRASE) == account_id


async def test_sign_in_wrong_password_is_invalid_credentials(
    db_session: AsyncSession,
) -> None:
    email = unique_email()
    await new_account(db_session, email)

    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), email, "not-the-phrase")


async def test_sign_in_unknown_email_is_invalid_credentials(
    db_session: AsyncSession,
) -> None:
    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), unique_email(), PHRASE)


async def test_sign_in_of_an_account_with_no_password_is_invalid_credentials(
    db_session: AsyncSession,
) -> None:
    email = unique_email()
    account_id = await new_account(db_session, email)
    await db_session.execute(
        update(AccountIdentity)
        .where(AccountIdentity.account_id == account_id)
        .values(hash=None)
    )

    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), email, PHRASE)


SOFT_DELETES = {
    "account": lambda account_id: (
        update(Account).where(Account.id == account_id).values(deleted=True)
    ),
    "profile": lambda account_id: (
        update(AccountProfile)
        .where(AccountProfile.account_id == account_id)
        .values(deleted=True)
    ),
    "identity": lambda account_id: (
        update(AccountIdentity)
        .where(AccountIdentity.account_id == account_id)
        .values(deleted=True)
    ),
}


@pytest.mark.parametrize("record", list(SOFT_DELETES))
async def test_sign_in_of_a_soft_deleted_record_is_invalid_credentials(
    db_session: AsyncSession, record: str
) -> None:
    email = unique_email()
    account_id = await new_account(db_session, email)
    await db_session.execute(SOFT_DELETES[record](account_id))

    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), email, PHRASE)


async def test_every_sign_in_failure_runs_one_argon2_check(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = unique_email()
    await new_account(db_session, email)
    calls: list[str] = []
    real = verify_secret

    async def counting(secret: str, hashed: str) -> bool:
        calls.append(hashed)
        return await real(secret, hashed)

    # By name: the service imported the function, so the name in its own module is the one to replace.
    monkeypatch.setattr("app.services.auth.password_auth.verify_secret", counting)

    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), unique_email(), PHRASE)
    with pytest.raises(InvalidCredentialsError):
        await sign_in(service(db_session), email, "not-the-phrase")
    await sign_in(service(db_session), email, PHRASE)

    assert len(calls) == 3
    assert calls[0] == DUMMY_HASH
    assert calls[1] != DUMMY_HASH


NEW_PHRASE = "another-correct-horse"
# A value of the shape the identity column holds; only its being cleared matters.
STORED_REFRESH_HASH = "stored-refresh-hash"


async def change_password(
    password_auth: PasswordAuthService,
    account_id: str,
    current: str,
    new: str,
) -> None:
    """The two steps the route runs, without its rollback between them (the savepoint session of `db_session` must keep the rows)."""
    credential = await password_auth.find_credential_for_account(account_id)
    await password_auth.change(credential, current, new)


async def test_change_stores_a_new_hash_that_verifies_the_new_password_only(
    db_session: AsyncSession,
) -> None:
    account_id = await new_account(db_session, unique_email())

    await change_password(service(db_session), account_id, PHRASE, NEW_PHRASE)

    identity = await identity_of(db_session, account_id)
    assert identity.hash is not None
    assert identity.hash.startswith("$argon2id$")
    assert (
        await verify_secret(NEW_PHRASE, identity.hash),
        await verify_secret(PHRASE, identity.hash),
        identity.salt,
    ) == (True, False, None)


async def test_change_clears_the_refresh_hash(
    db_session: AsyncSession,
) -> None:
    account_id = await new_account(db_session, unique_email())
    await db_session.execute(
        update(AccountIdentity)
        .where(AccountIdentity.account_id == account_id)
        .values(refresh_token=STORED_REFRESH_HASH)
    )

    await change_password(service(db_session), account_id, PHRASE, NEW_PHRASE)

    identity = await identity_of(db_session, account_id)
    assert identity.refresh_token is None


async def test_change_with_a_wrong_current_password_changes_nothing(
    db_session: AsyncSession,
) -> None:
    account_id = await new_account(db_session, unique_email())
    before = (await identity_of(db_session, account_id)).hash

    with pytest.raises(InvalidCredentialsError):
        await change_password(
            service(db_session), account_id, "not-the-phrase", NEW_PHRASE
        )

    assert (await identity_of(db_session, account_id)).hash == before


async def test_change_for_an_account_with_no_password_is_invalid_credentials(
    db_session: AsyncSession,
) -> None:
    account_id = await new_account(db_session, unique_email())
    await db_session.execute(
        update(AccountIdentity)
        .where(AccountIdentity.account_id == account_id)
        .values(hash=None)
    )

    with pytest.raises(InvalidCredentialsError):
        await change_password(service(db_session), account_id, PHRASE, NEW_PHRASE)


@pytest.mark.parametrize("record", ["account", "identity"])
async def test_change_for_a_soft_deleted_account_or_identity_is_invalid_credentials(
    db_session: AsyncSession, record: str
) -> None:
    account_id = await new_account(db_session, unique_email())
    await db_session.execute(SOFT_DELETES[record](account_id))

    with pytest.raises(InvalidCredentialsError):
        await change_password(service(db_session), account_id, PHRASE, NEW_PHRASE)


async def test_two_racing_changes_from_one_stored_hash_apply_exactly_one(
    db_engine: AsyncEngine,
) -> None:
    factory = create_session_factory(db_engine)
    email = unique_email()
    async with factory() as setup:
        account_id = await new_account(setup, email)
        await setup.commit()

    async with factory() as first, factory() as second:
        # Both read the same stored hash. The first change holds its transaction open, so it holds the row lock; the second checks the
        # right current password, then waits on its UPDATE. Only when the test has seen it wait does the first commit, so the second
        # really races a committed change, and its conditional write must find the hash gone.
        first_credential = await service(first).find_credential_for_account(account_id)
        second_credential = await service(second).find_credential_for_account(
            account_id
        )
        await service(first).change(first_credential, PHRASE, NEW_PHRASE)
        loser = asyncio.create_task(
            service(second).change(second_credential, PHRASE, "the-losing-phrase")
        )
        await wait_for_a_lock_waiter(db_engine)
        await first.commit()
        with pytest.raises(InvalidCredentialsError):
            await asyncio.wait_for(loser, timeout=10)
        await second.rollback()

    async with factory() as check:
        stored = await check.scalar(
            select(AccountIdentity.hash).where(AccountIdentity.account_id == account_id)
        )
    assert stored is not None
    assert (
        await verify_secret(NEW_PHRASE, stored),
        await verify_secret("the-losing-phrase", stored),
    ) == (True, False)
