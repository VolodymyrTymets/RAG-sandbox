from collections.abc import Mapping

import pytest
from pydantic import ValidationError

from app.core.validation import StrictModel
from app.schemas.auth.auth import ChangePasswordInput, SignInInput


def failed_fields(model: type[StrictModel], body: Mapping[str, object]) -> set[str]:
    with pytest.raises(ValidationError) as info:
        model.model_validate(body)
    return {str(error["loc"][0]) for error in info.value.errors()}


def test_sign_in_parses_camel_case_and_normalises_the_email() -> None:
    body = SignInInput.model_validate(
        {"email": "Ann@Example.com", "password": "longenough"}
    )

    assert (body.email, body.password) == ("ann@example.com", "longenough")


def test_sign_in_names_every_bad_field_and_the_unknown_key() -> None:
    fields = failed_fields(
        SignInInput, {"email": "nope", "password": "", "admin": True}
    )

    assert fields == {"email", "password", "admin"}


def test_sign_in_accepts_a_short_password() -> None:
    body = SignInInput.model_validate({"email": "a@b.com", "password": "x"})

    assert len(body.password) == 1


def test_change_password_checks_the_new_password_only_for_strength() -> None:
    body = {"currentPassword": "x", "newPassword": "short"}

    assert failed_fields(ChangePasswordInput, body) == {"newPassword"}
