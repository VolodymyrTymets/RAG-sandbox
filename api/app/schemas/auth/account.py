"""Models for GET /account. Tasks: 5.3."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.models import AccountRoleType
from app.schemas.auth.account_profile import AccountProfileResponse


class AccountResponse(BaseModel):
    """The signed-in account with its profile. A fixed shape: no field selection (REST, ADR-0003)."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    id: str
    created_at: datetime
    updated_at: datetime | None
    profile: AccountProfileResponse | None
    # The role values (`ADMIN`, `CLIENT`), sorted. A hint for the client to show or hide a link (RAG-7.2, ADR-153): every route
    # that needs a role still checks it itself.
    roles: list[AccountRoleType]
