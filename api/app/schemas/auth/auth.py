"""Request models of the /auth routes (task 4.3) and the token response of sign-in and refresh."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.core.validation import CurrentPassword, Email, NewPassword, StrictModel


class TokenResponse(BaseModel):
    """`{accessToken, refreshToken}`, the answer of every successful sign-in and refresh."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    access_token: str
    refresh_token: str


class SignInInput(StrictModel):
    email: Email
    password: CurrentPassword


class ChangePasswordInput(StrictModel):
    current_password: CurrentPassword
    new_password: NewPassword
