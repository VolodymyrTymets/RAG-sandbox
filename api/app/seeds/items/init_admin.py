"""Creates the sample admin account. Ports the Node `InitAdminMigration`. Task: 5.5, RAG-1.1 (ADR-107).

Development environments only (the registry): production gets no admin from this base. The check is by role type through the
join, not `roleId == 'ADMIN'` (issue I.4). The account signs in with the email and the development password below.
"""

from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.db import utc_now
from app.core.hashing import hash_secret
from app.models import (
    Account,
    AccountIdentity,
    AccountOnRole,
    AccountProfile,
    AccountRole,
    AccountRoleType,
)
from app.schemas.auth.account_profile import UpdateAccountProfileInput
from app.services.auth.account_profile import AccountProfileService
from app.services.auth.account_role import AccountRoleService
from app.services.files.file_assert import FileAssertService

# The password of every sample user. It is in a public repo on purpose: these accounts exist only in local, development and
# test databases (the registry), and the stack publishes its ports on loopback.
DEV_SEED_PASSWORD = "rag-sandbox-dev-password"  # noqa: S105  # WHY: public development-only password, approved in RAG-1.1


class AdminSample(TypedDict):
    email: str
    first_name: str
    last_name: str


ADMINS: list[AdminSample] = [
    {
        "email": "admin+d1@example.com",
        "first_name": "Admin",
        "last_name": "User",
    },
]


class InitAdmin:
    # The Node name without the `.migration` suffix, like `init.roles`.
    name = "init.admin"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def needs_to_run(self, session: AsyncSession) -> bool:
        # By role type: Node compared the role id with the string 'ADMIN', which never matches a uuid (issue I.4).
        holder = await session.scalar(
            select(Account.id)
            .join(AccountOnRole, AccountOnRole.account_id == Account.id)
            .join(AccountRole, AccountRole.id == AccountOnRole.role_id)
            .where(
                AccountRole.type == AccountRoleType.ADMIN,
                AccountRole.deleted.is_(False),
                AccountOnRole.deleted.is_(False),
                Account.deleted.is_(False),
            )
            .limit(1)
        )
        return holder is None

    async def run(self, session: AsyncSession) -> None:
        profiles = AccountProfileService(
            session, FileAssertService(session, self._settings)
        )
        for sample in ADMINS:
            # WHY: AccountService.create_password_account always grants CLIENT, and an admin must not hold it; this follows
            # that method (task 5.3): the role is added after the flush. A change to it must revisit this.
            account = Account(last_login_at=utc_now())
            account.profile = AccountProfile()
            account.identity = AccountIdentity(
                hash=await hash_secret(DEV_SEED_PASSWORD)
            )
            session.add(account)
            await session.flush()
            await AccountRoleService(session).add_account_to_role(
                account.id, AccountRoleType.ADMIN
            )
            # An email another profile holds raises EmailAlreadyRegisteredError, which fails the item (rule D5).
            await profiles.update(
                account.id,
                account.id,
                UpdateAccountProfileInput(
                    first_name=sample["first_name"],
                    last_name=sample["last_name"],
                    email=sample["email"],
                ),
            )
