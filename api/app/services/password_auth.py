"""PasswordAuthService: check a password for sign-in (`find_credential`, `check`) and change it (`find_credential_for_account`,
`change`). Ports the Node `JwtAuthStrategyService`. Tasks: 7.3, 7.5, RAG-1.1 (ADR-107).

It writes and flushes but never commits (ADR-0021); the route commits after the tokens are issued. The sign-in check is two calls
because the route ends the read transaction between them: Argon2 must not run with a pooled connection held. The password is
stored as an Argon2id hash (ADR-0028) and `AccountIdentity.salt` stays null: the salt is inside the hash string.
"""

from dataclasses import dataclass, field

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidCredentialsError
from app.core.hashing import DUMMY_HASH, hash_secret, verify_secret
from app.models import Account, AccountIdentity, AccountProfile


def _credential_replacement(new_hash: str) -> dict[str, str | None]:
    """The columns a new password sets: the refresh token issued under the old one is cleared in the same UPDATE.

    `salt` stays null because the salt is inside the Argon2 string (ADR-0028).
    """
    return {"hash": new_hash, "salt": None, "refresh_token": None}


@dataclass(frozen=True)
class PasswordCredential:
    """What `find_credential` read: plain values, no ORM object, so it stays valid after the session's transaction ends."""

    account_id: str | None
    # repr=False: the stored hash must not land in logs or tracebacks (rules D8, P4). `None` when no password can be checked.
    password_hash: str | None = field(repr=False)


class PasswordAuthService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_credential(self, email: str) -> PasswordCredential:
        """The password hash of the live account with this email; nothing to check against for every other case.

        An unknown email, a soft-deleted account, profile or identity, and an account with no password (no hash) all read the same.
        """
        row = (
            await self._session.execute(
                select(Account.id, AccountIdentity.hash)
                .join(AccountProfile, AccountProfile.account_id == Account.id)
                .join(AccountIdentity, AccountIdentity.account_id == Account.id)
                .where(
                    AccountProfile.email == email,
                    AccountProfile.deleted.is_(False),
                    Account.deleted.is_(False),
                    AccountIdentity.deleted.is_(False),
                    AccountIdentity.hash.is_not(None),
                )
                .limit(1)
            )
        ).first()
        if row is None:
            return PasswordCredential(None, None)
        return PasswordCredential(row.id, row.hash)

    @staticmethod
    async def check(credential: PasswordCredential, password: str) -> str:
        """The account id when `password` matches the credential's hash; otherwise `InvalidCredentialsError`. Touches no database.

        Every failure is the same error (never `UnauthorizedError`, which makes a client refresh), and every path runs one Argon2 check, against a
        dummy hash when there is nothing to match, so the 401 timing does not reveal which emails are registered.
        """
        matches = await verify_secret(password, credential.password_hash or DUMMY_HASH)
        if (
            credential.account_id is None
            or credential.password_hash is None
            or not matches
        ):
            raise InvalidCredentialsError
        return credential.account_id

    async def find_credential_for_account(self, account_id: str) -> PasswordCredential:
        """The password hash of this live account, for a caller already authenticated by token; nothing to check against otherwise.

        A soft-deleted account or identity and an account with no password (no hash) all read the same (assumption A2, A3 of POC-7.5).
        """
        row = (
            await self._session.execute(
                select(Account.id, AccountIdentity.hash)
                .join(AccountIdentity, AccountIdentity.account_id == Account.id)
                .where(
                    Account.id == account_id,
                    Account.deleted.is_(False),
                    AccountIdentity.deleted.is_(False),
                    AccountIdentity.hash.is_not(None),
                )
            )
        ).first()
        if row is None:
            return PasswordCredential(None, None)
        return PasswordCredential(row.id, row.hash)

    async def change(
        self, credential: PasswordCredential, current_password: str, new_password: str
    ) -> None:
        """Replace the password after checking the current one, and end every session. The caller commits.

        The check is inside, so no caller can change a password without it. Both Argon2 steps run before this transaction's first query, so the
        caller must have ended the read that found `credential` (as `sign_in` does). The write is conditional on the hash that was checked: a change that
        landed in between matches no row, and this one fails like a wrong password instead of overwriting it.
        """
        await self.check(credential, current_password)
        new_hash = await hash_secret(new_password)
        if credential.account_id is None or credential.password_hash is None:
            # `check` has already raised for these; this keeps the types honest and fails closed.
            raise InvalidCredentialsError
        # One UPDATE: the new hash and the revocation of everything issued under the old password (`_credential_replacement`).
        changed = await self._session.scalar(
            update(AccountIdentity)
            .where(
                AccountIdentity.account_id == credential.account_id,
                AccountIdentity.hash == credential.password_hash,
                AccountIdentity.deleted.is_(False),
                exists().where(
                    Account.id == credential.account_id, Account.deleted.is_(False)
                ),
            )
            .values(**_credential_replacement(new_hash))
            .returning(AccountIdentity.id)
        )
        if changed is None:
            raise InvalidCredentialsError
        await self._session.flush()
