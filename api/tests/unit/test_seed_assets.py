"""The sample data of the seed items is valid input for the API it will be used with. No database. Task: 5.5."""

from pydantic import TypeAdapter

from app.core.validation import NewPassword, ProfileEmail
from app.schemas.account_profile import UpdateAccountProfileInput
from app.seeds.items.init_admin import ADMINS, DEV_SEED_PASSWORD
from app.seeds.items.init_customer import CUSTOMERS

EMAILS = [sample["email"] for sample in [*ADMINS, *CUSTOMERS]]


def test_the_development_password_meets_the_new_password_rules() -> None:
    assert TypeAdapter(NewPassword).validate_python(DEV_SEED_PASSWORD)


def test_every_sample_email_is_a_valid_profile_email_already_normalised() -> None:
    adapter = TypeAdapter(ProfileEmail)

    assert [adapter.validate_python(email) for email in EMAILS] == EMAILS


def test_sample_emails_are_distinct() -> None:
    assert len(set(EMAILS)) == len(EMAILS)


def test_every_customer_profile_is_accepted_by_the_update_model() -> None:
    for sample in CUSTOMERS:
        UpdateAccountProfileInput.model_validate(
            {
                "firstName": sample["first_name"],
                "lastName": sample["last_name"],
                "middleName": sample["middle_name"],
                "email": sample["email"],
                "dataOfBirth": sample["date_of_birth"],
            }
        )


def test_no_sample_carries_an_ssn_or_a_password() -> None:
    keys = {key for sample in [*ADMINS, *CUSTOMERS] for key in sample}

    assert not keys & {"ssn", "SSN", "password", "is_18_year_old"}
