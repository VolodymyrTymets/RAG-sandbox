"""The seeded sample users sign in with the development password (RAG-1.1).

The module's database is a copy of the seeded template, so nothing is created here.
"""

from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from utils.client import running_client
from utils.jwt import ACCESS_KEY, REFRESH_KEY

from app.config import Settings
from app.main import create_app
from app.models import AccountRoleType
from app.seeds.items.init_admin import ADMINS, DEV_SEED_PASSWORD
from app.seeds.items.init_customer import CUSTOMERS
from app.services.account_role import AccountRoleService

SIGN_IN_PATH = "/api/v1/auth/sign-in"
ACCOUNT_PATH = "/api/v1/account"

USERS = [(sample["email"], AccountRoleType.ADMIN) for sample in ADMINS] + [
    (sample["email"], AccountRoleType.CUSTOMER) for sample in CUSTOMERS
]


@pytest.fixture
async def http(module_database_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        Settings(
            app_env="test",
            database_url=module_database_url,
            jwt_secret=ACCESS_KEY,
            jwt_refresh_token_secret=REFRESH_KEY,
        )
    )
    async with running_client(app) as client:
        yield client


@pytest.mark.parametrize(("email", "role"), USERS)
async def test_a_seeded_user_signs_in_and_holds_its_role(
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    email: str,
    role: AccountRoleType,
) -> None:
    signed_in = await http.post(
        SIGN_IN_PATH, json={"email": email, "password": DEV_SEED_PASSWORD}
    )
    assert signed_in.status_code == 200, signed_in.text

    account = await http.get(
        ACCOUNT_PATH,
        headers={"Authorization": f"Bearer {signed_in.json()['accessToken']}"},
    )

    assert account.status_code == 200, account.text
    roles = await AccountRoleService(db_session).get_account_roles(account.json()["id"])
    assert (account.json()["profile"]["email"], roles) == (email, [role])


async def test_a_wrong_password_for_a_seeded_user_is_refused(
    http: httpx.AsyncClient,
) -> None:
    response = await http.post(
        SIGN_IN_PATH,
        json={"email": ADMINS[0]["email"], "password": DEV_SEED_PASSWORD + "x"},
    )

    assert (response.status_code, response.json()["error"]["code"]) == (
        401,
        "INVALID_CREDENTIALS",
    )
