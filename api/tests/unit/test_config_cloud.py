"""The provider switches of Phase 8 (RAG-8.2): local by default, a cloud choice needs its settings and names the missing ones."""

import pytest
from pydantic import ValidationError

from app.config import Settings

CLOUD_VALUES = {
    "AWS_REGION": "eu-central-1",
    "AWS_S3_BUCKET": "a-bucket-name",
    "AWS_SQS_QUEUE_URL": "https://sqs.eu-central-1.amazonaws.com/123456789012/document-added",
    "BEDROCK_LLM_MODEL_ID": "a-chat-model-id",
    "BEDROCK_EMBEDDING_MODEL_ID": "an-embedding-model-id",
}

# The provider each cloud choice is made with, and the settings it needs.
CHOICES = {
    "LLM_PROVIDER": (
        "bedrock",
        ("AWS_REGION", "BEDROCK_LLM_MODEL_ID", "BEDROCK_EMBEDDING_MODEL_ID"),
    ),
    "EVENTS_BACKEND": ("sqs", ("AWS_REGION", "AWS_SQS_QUEUE_URL")),
    "CORPUS_STORE": ("s3", ("AWS_REGION", "AWS_S3_BUCKET")),
}


def _set_all_cloud_values(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in CLOUD_VALUES.items():
        monkeypatch.setenv(name, value)


def test_every_provider_is_local_and_every_cloud_value_unset_by_default() -> None:
    settings = Settings()

    assert (settings.llm_provider, settings.events_backend, settings.corpus_store) == (
        "ollama",
        "kafka",
        "local",
    )
    assert (
        settings.aws_region,
        settings.aws_s3_bucket,
        settings.aws_sqs_queue_url,
        settings.bedrock_llm_model_id,
        settings.bedrock_embedding_model_id,
    ) == (None, None, None, None, None)


@pytest.mark.parametrize("choice", CHOICES)
def test_a_cloud_provider_with_its_settings_is_accepted(
    monkeypatch: pytest.MonkeyPatch, choice: str
) -> None:
    value, needed = CHOICES[choice]
    monkeypatch.setenv(choice, value)
    for name in needed:
        monkeypatch.setenv(name, CLOUD_VALUES[name])

    assert Settings().model_dump()[choice.lower()] == value


@pytest.mark.parametrize("blank", [False, True])
@pytest.mark.parametrize(
    ("choice", "missing"),
    [
        (choice, missing)
        for choice, (_, needed) in CHOICES.items()
        for missing in needed
    ],
)
def test_a_missing_or_blank_cloud_setting_stops_the_boot_and_is_named(
    monkeypatch: pytest.MonkeyPatch, choice: str, missing: str, blank: bool
) -> None:
    value, needed = CHOICES[choice]
    monkeypatch.setenv(choice, value)
    for name in needed:
        monkeypatch.setenv(name, CLOUD_VALUES[name])
    if blank:
        monkeypatch.setenv(missing, "  ")
    else:
        monkeypatch.delenv(missing)

    with pytest.raises(ValidationError) as raised:
        Settings()

    message = str(raised.value)
    assert missing.lower() in message
    assert f"{choice.lower()}={value}" in message
    # The values that were set are never echoed.
    assert not any(CLOUD_VALUES[name] in message for name in needed if name != missing)


def test_all_three_cloud_providers_with_nothing_set_name_each_missing_setting_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for choice, (value, _) in CHOICES.items():
        monkeypatch.setenv(choice, value)

    with pytest.raises(ValidationError) as raised:
        Settings()

    message = str(raised.value)
    assert "llm_provider=bedrock, events_backend=sqs, corpus_store=s3 need:" in message
    for name in CLOUD_VALUES:
        assert message.count(name.lower()) == 1


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LLM_PROVIDER", "openai"),
        ("LLM_PROVIDER", "Bedrock"),
        ("EVENTS_BACKEND", "rabbitmq"),
        ("CORPUS_STORE", "gcs"),
    ],
)
def test_an_unknown_provider_is_refused_and_the_field_is_named(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_cloud_values_with_local_providers_change_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_all_cloud_values(monkeypatch)

    settings = Settings()

    assert (settings.llm_provider, settings.events_backend, settings.corpus_store) == (
        "ollama",
        "kafka",
        "local",
    )
    assert settings.aws_region == "eu-central-1"
