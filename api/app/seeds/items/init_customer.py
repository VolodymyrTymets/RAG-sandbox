"""Creates the sample customer accounts. Ports the Node `InitCustomerMigration`. Task: 5.5, RAG-1.1 (ADR-107).

Development environments only (the registry). It runs although the admin account exists and creates only the sample emails that
no profile holds yet. Each customer signs in with its email and the development password of `init_admin`.
"""

from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.hashing import hash_secret
from app.models import AccountProfile
from app.schemas.account_profile import UpdateAccountProfileInput
from app.seeds.items.init_admin import DEV_SEED_PASSWORD
from app.services.account import AccountService
from app.services.account_profile import AccountProfileService
from app.services.file_assert import FileAssertService


class CustomerSample(TypedDict):
    email: str
    first_name: str
    last_name: str
    middle_name: str
    date_of_birth: str


CUSTOMERS: list[CustomerSample] = [
    {
        "email": "customer+d1@example.com",
        "first_name": "John",
        "last_name": "Doe",
        "middle_name": "Smith",
        "date_of_birth": "1990-01-01",
    },
    {
        "email": "customer+d2@example.com",
        "first_name": "Jane",
        "last_name": "Doe",
        "middle_name": "Smith",
        "date_of_birth": "1995-05-05",
    },
    {
        "email": "customer+d3@example.com",
        "first_name": "Alice",
        "last_name": "Smith",
        "middle_name": "Johnson",
        "date_of_birth": "1985-10-10",
    },
]


async def _email_is_held(session: AsyncSession, email: str) -> bool:
    # No `deleted` filter: the unique index spans every row, so a soft-deleted profile still owns its email.
    return (
        await session.scalar(
            select(AccountProfile.id).where(AccountProfile.email == email).limit(1)
        )
        is not None
    )


class InitCustomer:
    # The Node name without the `.migration` suffix, like `init.roles`.
    name = "init.customer"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def needs_to_run(self, session: AsyncSession) -> bool:
        for sample in CUSTOMERS:
            if not await _email_is_held(session, sample["email"]):
                return True
        return False

    async def run(self, session: AsyncSession) -> None:
        accounts = AccountService(session)
        profiles = AccountProfileService(
            session, FileAssertService(session, self._settings)
        )
        for sample in CUSTOMERS:
            if await _email_is_held(session, sample["email"]):
                continue
            account = await accounts.create_password_account(
                sample["email"], await hash_secret(DEV_SEED_PASSWORD)
            )
            await profiles.update(
                account.id,
                account.id,
                # By wire name, as a request body: the field `dataOfBirth` has an explicit alias that a keyword call cannot use.
                UpdateAccountProfileInput.model_validate(
                    {
                        "firstName": sample["first_name"],
                        "lastName": sample["last_name"],
                        "middleName": sample["middle_name"],
                        "dataOfBirth": sample["date_of_birth"],
                    }
                ),
            )
