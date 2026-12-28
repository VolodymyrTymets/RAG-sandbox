from datetime import timedelta
from pathlib import Path
from typing import Literal

import pytest
from pydantic import SecretStr, ValidationError

from app.config import DEFAULT_CORS_ORIGINS, Settings, get_settings, parse_duration

# Two different secrets of at least 32 characters.
GOOD_A = "a" * 32 + "-access"
GOOD_B = "b" * 32 + "-refresh"


def test_defaults_without_any_environment() -> None:
    settings = Settings()

    assert (settings.app_env, settings.port) == ("local", 3001)
    assert settings.cors_origins == list(DEFAULT_CORS_ORIGINS)


def test_host_defaults_to_loopback() -> None:
    # Arrange / Act
    settings = Settings()

    # Assert
    assert settings.host == "127.0.0.1"


def test_host_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setenv("HOST", "10.0.0.5")

    # Act
    settings = Settings()

    # Assert
    assert settings.host == "10.0.0.5"


def test_a_blank_host_is_rejected_and_names_the_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("HOST", "")

    # Act / Assert
    with pytest.raises(ValidationError, match="host"):
        Settings()


def test_reads_values_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PORT", "4000")
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")

    settings = Settings()

    assert settings.app_env == "test"
    assert settings.port == 4000
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_a_blank_cors_origins_variable_means_the_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", " , ")

    assert Settings().cors_origins == list(DEFAULT_CORS_ORIGINS)


def test_rejects_a_port_that_is_not_a_number(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PORT", "abc")

    with pytest.raises(ValidationError, match="port"):
        Settings()


def test_rejects_an_unknown_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "nope")

    with pytest.raises(ValidationError, match="app_env"):
        Settings()


def test_get_settings_builds_the_settings_once() -> None:
    assert get_settings() is get_settings()


def test_rejects_an_unknown_log_level(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "nope")

    with pytest.raises(ValidationError, match="log_level"):
        Settings()


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("MAX_REQUEST_BODY_BYTES", "max_request_body_bytes"),
        ("SHUTDOWN_TIMEOUT_SECONDS", "shutdown_timeout_seconds"),
    ],
)
@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_rejects_a_limit_that_is_not_positive(
    monkeypatch: pytest.MonkeyPatch, name: str, field: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=field):
        Settings()


@pytest.mark.parametrize("value", [None, "", "  "], ids=["unset", "empty", "blank"])
def test_database_url_is_off_when_unset_or_blank(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is not None:
        monkeypatch.setenv("DATABASE_URL", value)

    assert Settings().database_url is None


def test_accepts_an_asyncpg_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql+asyncpg://u:p@localhost:5432/poc"
    monkeypatch.setenv("DATABASE_URL", url)

    assert Settings().database_url == url


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://u:secret@localhost/db",
        "mysql://u:secret@localhost/db",
        "secret",
    ],
    ids=["no-driver", "other-database", "not-a-url"],
)
def test_rejects_a_database_url_without_the_asyncpg_scheme_and_hides_it(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", url)

    with pytest.raises(ValidationError, match="database_url") as error:
        Settings()

    assert "secret" not in str(error.value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("30s", timedelta(seconds=30)),
        ("15m", timedelta(minutes=15)),
        ("55min", timedelta(minutes=55)),
        ("2h", timedelta(hours=2)),
        ("7d", timedelta(days=7)),
        (" 7d ", timedelta(days=7)),
    ],
)
def test_parse_duration_reads_the_supported_units(
    raw: str, expected: timedelta
) -> None:
    assert parse_duration(raw) == expected


@pytest.mark.parametrize(
    "raw", ["15", "1w", "-5m", "0m", "", "m", "1.5h", "15 m", "15M"]
)
def test_parse_duration_rejects_everything_else(raw: str) -> None:
    with pytest.raises(ValueError, match="duration"):
        parse_duration(raw)


def test_jwt_defaults() -> None:
    settings = Settings()

    assert settings.jwt_access_token_expires_in == timedelta(minutes=15)
    assert settings.jwt_refresh_token_expires_in == timedelta(days=7)
    assert settings.jwt_secret is None
    assert settings.jwt_refresh_token_secret is None


def test_jwt_settings_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JWT_SECRET", "a")
    monkeypatch.setenv("JWT_REFRESH_TOKEN_SECRET", "b")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRES_IN", "55min")
    monkeypatch.setenv("JWT_REFRESH_TOKEN_EXPIRES_IN", "1d")

    settings = Settings()

    assert settings.jwt_secret is not None
    assert settings.jwt_secret.get_secret_value() == "a"
    assert settings.jwt_access_token_expires_in == timedelta(minutes=55)
    assert settings.jwt_refresh_token_expires_in == timedelta(days=1)


def test_a_blank_secret_means_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "  ")

    assert Settings().jwt_secret is None


@pytest.mark.parametrize(
    "name", ["JWT_ACCESS_TOKEN_EXPIRES_IN", "JWT_REFRESH_TOKEN_EXPIRES_IN"]
)
def test_a_bad_duration_stops_the_boot_and_names_the_field(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "soon")

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_secrets_are_not_shown_in_repr() -> None:
    settings = Settings(
        jwt_secret=SecretStr(GOOD_A), jwt_refresh_token_secret=SecretStr(GOOD_B)
    )

    assert GOOD_A not in repr(settings)
    assert GOOD_B not in repr(settings)


@pytest.mark.parametrize("app_env", ["local", "test"])
def test_local_and_test_boot_without_secrets(app_env: Literal["local", "test"]) -> None:
    assert Settings(app_env=app_env).jwt_secret is None


@pytest.mark.parametrize("app_env", ["development", "production"])
def test_strict_environments_accept_two_long_different_secrets(
    app_env: Literal["development", "production"],
) -> None:
    Settings(
        app_env=app_env,
        jwt_secret=SecretStr(GOOD_A),
        jwt_refresh_token_secret=SecretStr(GOOD_B),
    )


@pytest.mark.parametrize("app_env", ["development", "production"])
@pytest.mark.parametrize(
    ("access", "refresh", "message"),
    [
        (None, GOOD_B, "jwt_secret must be set"),
        (GOOD_A, None, "jwt_refresh_token_secret must be set"),
        ("short", GOOD_B, "jwt_secret must be at least 32"),
        (GOOD_A, "short", "jwt_refresh_token_secret must be at least 32"),
        (GOOD_A, GOOD_A, "must differ"),
    ],
    ids=["no-access", "no-refresh", "short-access", "short-refresh", "equal"],
)
def test_strict_environments_refuse_weak_or_missing_secrets(
    app_env: Literal["development", "production"],
    access: str | None,
    refresh: str | None,
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message) as error:
        Settings(
            app_env=app_env,
            jwt_secret=None if access is None else SecretStr(access),
            jwt_refresh_token_secret=None if refresh is None else SecretStr(refresh),
        )

    # The message names fields, never a secret value.
    assert GOOD_A not in str(error.value)
    assert "short" not in str(error.value)


def test_file_limits_default_to_ten_megabytes_of_jpeg_and_png() -> None:
    settings = Settings()

    assert settings.file_max_size == 10_485_760
    assert settings.file_allowed_mime_types == ["image/jpeg", "image/png"]


def test_file_limits_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILE_MAX_SIZE", "2048")
    monkeypatch.setenv("FILE_ALLOWED_MIME_TYPES", " Image/PNG, ,image/webp ")

    settings = Settings()

    assert settings.file_max_size == 2048
    assert settings.file_allowed_mime_types == ["image/png", "image/webp"]


def test_an_empty_mime_type_list_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILE_ALLOWED_MIME_TYPES", " , ")

    with pytest.raises(ValidationError, match="file_allowed_mime_types"):
        Settings()


@pytest.mark.parametrize("value", ["0", "-1"])
def test_a_file_size_limit_must_be_above_zero(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("FILE_MAX_SIZE", value)

    with pytest.raises(ValidationError, match="file_max_size"):
        Settings()


def test_a_bad_file_limit_error_does_not_echo_the_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FILE_MAX_SIZE", "not-a-number-7731")

    with pytest.raises(ValidationError) as caught:
        Settings()

    assert "file_max_size" in str(caught.value)
    assert "7731" not in str(caught.value)


def test_a_mime_type_entry_is_normalised_like_an_upload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FILE_ALLOWED_MIME_TYPES", "Image/PNG; charset=binary")

    assert Settings().file_allowed_mime_types == ["image/png"]


def test_a_mime_type_without_a_slash_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FILE_ALLOWED_MIME_TYPES", "png-7731")

    with pytest.raises(ValidationError) as caught:
        Settings()

    assert "file_allowed_mime_types" in str(caught.value)
    assert "7731" not in str(caught.value)


def test_redis_defaults_point_at_a_local_server() -> None:
    settings = Settings()

    assert (settings.redis_host, settings.redis_port, settings.redis_database) == (
        "localhost",
        6379,
        0,
    )
    assert settings.redis_password is None


def test_redis_values_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_HOST", "redis")
    monkeypatch.setenv("REDIS_PORT", "6380")
    monkeypatch.setenv("REDIS_DATABASE", "15")
    monkeypatch.setenv("REDIS_PASSWORD", "s3cret-value")

    settings = Settings()

    assert (settings.redis_host, settings.redis_port, settings.redis_database) == (
        "redis",
        6380,
        15,
    )
    assert settings.redis_password == SecretStr("s3cret-value")


def test_a_blank_redis_password_means_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_PASSWORD", "  ")

    assert Settings().redis_password is None


def test_a_bad_redis_port_names_the_field_and_hides_the_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_PORT", "abc")
    monkeypatch.setenv("REDIS_PASSWORD", "s3cret-value")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "redis_port" in str(error.value)
    assert "s3cret-value" not in str(error.value)


def test_the_rag_settings_default_to_the_local_services() -> None:
    # Arrange / Act
    settings = Settings()

    # Assert
    assert (
        settings.ollama_llm,
        settings.ollama_emb,
        settings.ollama_llm_model,
        settings.ollama_emb_model,
        settings.vector_dimension,
        settings.kafka_bootstrap_servers,
    ) == (
        "http://localhost:11434",
        "http://localhost:11434",
        "qwen3:8b",
        "bge-m3",
        1024,
        "localhost:9092",
    )


def test_the_rag_settings_are_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("OLLAMA_LLM", "http://llm.test:1")
    monkeypatch.setenv("OLLAMA_EMB", "https://emb.test:2")
    monkeypatch.setenv("OLLAMA_LLM_MODEL", "llm-model")
    monkeypatch.setenv("OLLAMA_EMB_MODEL", "emb-model")
    monkeypatch.setenv("VECTOR_DIMENSION", "8")
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092")

    # Act
    settings = Settings()

    # Assert
    assert (
        settings.ollama_llm,
        settings.ollama_emb,
        settings.ollama_llm_model,
        settings.ollama_emb_model,
        settings.vector_dimension,
        settings.kafka_bootstrap_servers,
    ) == (
        "http://llm.test:1",
        "https://emb.test:2",
        "llm-model",
        "emb-model",
        8,
        "kafka:19092",
    )


def test_the_ingestion_settings_default_to_the_document_added_topic_and_the_api_assets_folder() -> (
    None
):
    # Arrange / Act
    settings = Settings()

    # Assert
    api_folder = Path(__file__).resolve().parent.parent.parent
    assert settings.kafka_document_added_topic == "document.added"
    assert settings.corpus_dir == api_folder / "assets" / "corpus"
    assert settings.corpus_dir.is_absolute()


def test_the_ingestion_settings_can_be_set_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    monkeypatch.setenv("KAFKA_DOCUMENT_ADDED_TOPIC", "other.topic")
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path))

    # Act
    settings = Settings()

    # Assert
    assert (settings.kafka_document_added_topic, settings.corpus_dir) == (
        "other.topic",
        tmp_path,
    )


def test_a_blank_document_added_topic_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KAFKA_DOCUMENT_ADDED_TOPIC", "")

    with pytest.raises(ValidationError, match="kafka_document_added_topic"):
        Settings()


def test_the_chunking_settings_default_to_one_thousand_characters_with_two_hundred_of_overlap() -> (
    None
):
    # Arrange / Act
    settings = Settings()

    # Assert
    assert (
        settings.chunk_size,
        settings.chunk_overlap,
        settings.kafka_ingest_group_id,
    ) == (1000, 200, "document-ingestion")


def test_the_chunking_settings_can_be_set_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("CHUNK_SIZE", "500")
    monkeypatch.setenv("CHUNK_OVERLAP", "0")
    monkeypatch.setenv("KAFKA_INGEST_GROUP_ID", "other-group")

    # Act
    settings = Settings()

    # Assert
    assert (
        settings.chunk_size,
        settings.chunk_overlap,
        settings.kafka_ingest_group_id,
    ) == (500, 0, "other-group")


@pytest.mark.parametrize(
    ("size", "overlap"),
    [("200", "200"), ("200", "300")],
    ids=["overlap equal to size", "overlap above size"],
)
def test_an_overlap_that_is_not_below_the_size_is_refused_and_names_both_settings(
    monkeypatch: pytest.MonkeyPatch, size: str, overlap: str
) -> None:
    # Arrange
    monkeypatch.setenv("CHUNK_SIZE", size)
    monkeypatch.setenv("CHUNK_OVERLAP", overlap)

    # Act / Assert
    with pytest.raises(ValidationError, match="chunk_overlap.*chunk_size"):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHUNK_SIZE", "0"),
        ("CHUNK_SIZE", "-5"),
        ("CHUNK_OVERLAP", "-1"),
        ("KAFKA_INGEST_GROUP_ID", ""),
    ],
)
def test_a_bad_ingestion_setting_is_refused_and_names_the_field(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    # Arrange
    monkeypatch.setenv(name, value)

    # Act / Assert
    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("OLLAMA_LLM", "localhost:11434"),
        ("OLLAMA_EMB", ""),
        ("OLLAMA_EMB", "http://"),
        ("OLLAMA_LLM_MODEL", ""),
        ("OLLAMA_EMB_MODEL", ""),
        ("VECTOR_DIMENSION", "0"),
        ("KAFKA_BOOTSTRAP_SERVERS", ""),
    ],
)
def test_a_bad_rag_setting_is_refused_and_names_the_field(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    # Arrange
    monkeypatch.setenv(name, value)

    # Act / Assert
    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def kafka_values(settings: Settings) -> tuple[object, ...]:
    return (
        settings.kafka_request_timeout_seconds,
        settings.kafka_acks,
        settings.kafka_enable_idempotence,
        settings.kafka_topic_partitions,
        settings.kafka_topic_replication_factor,
        settings.kafka_auto_offset_reset,
        settings.kafka_poll_seconds,
        settings.kafka_idle_check_seconds,
    )


def test_the_kafka_client_settings_default_to_a_safe_single_broker_setup() -> None:
    # Arrange / Act
    settings = Settings()

    # Assert
    assert kafka_values(settings) == (5.0, "all", True, 1, 1, "earliest", 1.0, 10.0)


def test_the_kafka_client_settings_can_be_set_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("KAFKA_REQUEST_TIMEOUT_SECONDS", "2.5")
    monkeypatch.setenv("KAFKA_ACKS", "1")
    monkeypatch.setenv("KAFKA_ENABLE_IDEMPOTENCE", "false")
    monkeypatch.setenv("KAFKA_TOPIC_PARTITIONS", "3")
    monkeypatch.setenv("KAFKA_TOPIC_REPLICATION_FACTOR", "2")
    monkeypatch.setenv("KAFKA_AUTO_OFFSET_RESET", "latest")
    monkeypatch.setenv("KAFKA_POLL_SECONDS", "0.5")
    monkeypatch.setenv("KAFKA_IDLE_CHECK_SECONDS", "30")

    # Act
    settings = Settings()

    # Assert
    assert kafka_values(settings) == (2.5, "1", False, 3, 2, "latest", 0.5, 30.0)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("KAFKA_REQUEST_TIMEOUT_SECONDS", "0"),
        ("KAFKA_ACKS", "2"),
        ("KAFKA_TOPIC_PARTITIONS", "0"),
        ("KAFKA_TOPIC_REPLICATION_FACTOR", "0"),
        ("KAFKA_AUTO_OFFSET_RESET", "none"),
        ("KAFKA_POLL_SECONDS", "0"),
        ("KAFKA_IDLE_CHECK_SECONDS", "0"),
    ],
)
def test_a_bad_kafka_setting_is_refused_and_names_the_field(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    # Arrange
    monkeypatch.setenv(name, value)

    # Act / Assert
    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_idempotence_with_fewer_acks_than_all_is_refused_at_boot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange: aiokafka refuses the pair only when the first event is sent.
    monkeypatch.setenv("KAFKA_ACKS", "1")

    # Act / Assert
    with pytest.raises(ValidationError, match="kafka_enable_idempotence.*kafka_acks"):
        Settings()


def test_every_kafka_setting_says_what_it_is_for() -> None:
    # Arrange / Act
    undescribed = [
        name
        for name, field in Settings.model_fields.items()
        if name.startswith("kafka_") and not field.description
    ]

    # Assert
    assert undescribed == []


def test_retrieval_top_k_defaults_to_the_frozen_baseline() -> None:
    assert Settings().retrieval_top_k == 5


@pytest.mark.parametrize("value", ["0", "21", "many"])
def test_retrieval_top_k_outside_one_to_twenty_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_TOP_K", value)

    with pytest.raises(ValidationError, match="retrieval_top_k"):
        Settings()


def test_retrieval_max_distance_defaults_to_the_frozen_baseline() -> None:
    assert Settings().retrieval_max_distance == 0.55


@pytest.mark.parametrize("value", ["0", "2"])
def test_retrieval_max_distance_takes_both_ends_of_the_cosine_range(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_MAX_DISTANCE", value)

    assert Settings().retrieval_max_distance == float(value)


@pytest.mark.parametrize("value", ["-0.1", "2.1", "nan", "near"])
def test_retrieval_max_distance_outside_zero_to_two_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_MAX_DISTANCE", value)

    with pytest.raises(ValidationError, match="retrieval_max_distance"):
        Settings()


def test_retrieval_mode_defaults_to_the_baseline_search() -> None:
    # P2: run 0 was measured with vector search, so the default must not become `hybrid` without a new measured baseline.
    assert Settings.model_fields["retrieval_mode"].default == "vector"
    assert Settings().retrieval_mode == "vector"


def test_retrieval_mode_takes_hybrid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")

    assert Settings().retrieval_mode == "hybrid"


def test_retrieval_mode_outside_vector_and_hybrid_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_MODE", "bm25")

    with pytest.raises(ValidationError, match="retrieval_mode"):
        Settings()


def test_the_fusion_settings_default_to_sixty_and_twenty() -> None:
    assert (Settings().retrieval_rrf_k, Settings().retrieval_candidates) == (60, 20)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RETRIEVAL_RRF_K", "0"),
        ("RETRIEVAL_CANDIDATES", "0"),
        ("RETRIEVAL_CANDIDATES", "201"),
    ],
)
def test_the_fusion_settings_outside_their_range_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_reranking_is_off_by_default_so_the_baseline_search_is_unchanged() -> None:
    settings = Settings()

    assert (
        settings.retrieval_rerank,
        settings.retrieval_rerank_candidates,
        settings.rerank_url,
        settings.rerank_timeout,
    ) == (False, 20, "http://localhost:8081", 30)


def test_reranking_is_switched_on_by_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_RERANK", "true")

    assert Settings().retrieval_rerank is True


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RETRIEVAL_RERANK_CANDIDATES", "0"),
        ("RETRIEVAL_RERANK_CANDIDATES", "101"),
        ("RERANK_TIMEOUT", "0"),
        ("RERANK_TIMEOUT", "301"),
        ("RERANK_TIMEOUT", "nan"),
    ],
)
def test_the_rerank_settings_outside_their_range_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "http://host.docker.internal:8081",
        "https://localhost:8081",
    ],
)
def test_a_rerank_url_on_this_machine_is_accepted(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("RERANK_URL", url)

    assert Settings().rerank_url == url


@pytest.mark.parametrize(
    "url",
    [
        "http://reranker.example.com:8081",
        "http://192.168.1.20:8081",
        "ftp://localhost:8081",
        "localhost:8081",
        "http://user:secret@localhost:8081",
    ],
)
def test_a_rerank_url_off_this_machine_is_rejected_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("RERANK_URL", url)

    with pytest.raises(ValidationError, match="rerank_url") as caught:
        Settings()

    assert "secret" not in str(caught.value)
    assert "example.com" not in str(caught.value)


def test_the_embedding_batch_size_defaults_to_thirty_two() -> None:
    assert Settings().embedding_batch_size == 32


def test_an_embedding_batch_size_of_zero_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setenv("EMBEDDING_BATCH_SIZE", "0")

    # Act / Assert
    with pytest.raises(ValidationError, match="embedding_batch_size"):
        Settings()


def test_tracing_is_off_by_default() -> None:
    settings = Settings()

    assert settings.langfuse_base_url is None
    assert settings.langfuse_public_key is None
    assert settings.langfuse_secret_key is None


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:3030",
        "http://127.0.0.1:3030",
        "http://host.docker.internal:3030",
        "http://langfuse-web:3000",
    ],
)
def test_a_local_langfuse_is_accepted(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("LANGFUSE_BASE_URL", url)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")

    assert Settings().langfuse_base_url == url


@pytest.mark.parametrize(
    "url",
    [
        "https://cloud.langfuse.com",
        "http://localhost.example.com:3030",
        "http://user:hunter2@localhost:3030",
        "localhost:3030",
    ],
)
def test_any_other_langfuse_address_is_refused_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("LANGFUSE_BASE_URL", url)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")

    with pytest.raises(ValidationError, match="langfuse_base_url") as caught:
        Settings()

    assert url not in str(caught.value)


def test_some_of_the_langfuse_settings_are_refused_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-hunter2")

    with pytest.raises(ValidationError) as caught:
        Settings()

    message = str(caught.value)
    assert "missing: langfuse_base_url, langfuse_secret_key" in message
    assert "hunter2" not in message


def test_multi_query_is_off_by_default_so_the_baseline_search_is_unchanged() -> None:
    settings = Settings()

    assert (
        settings.retrieval_multi_query,
        settings.retrieval_multi_query_variants,
    ) == (False, 3)


def test_multi_query_is_switched_on_by_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY", "true")
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY_VARIANTS", "5")

    settings = Settings()

    assert (
        settings.retrieval_multi_query,
        settings.retrieval_multi_query_variants,
    ) == (
        True,
        5,
    )


@pytest.mark.parametrize("value", ["0", "6", "-1"])
def test_the_multi_query_variant_count_outside_one_to_five_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY_VARIANTS", value)

    with pytest.raises(ValidationError, match="retrieval_multi_query_variants"):
        Settings()


def test_hyde_is_off_by_default_so_the_baseline_search_is_unchanged() -> None:
    assert Settings().retrieval_hyde is False


def test_hyde_is_switched_on_by_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_HYDE", "true")

    assert Settings().retrieval_hyde is True


def test_hyde_with_multi_query_is_refused_and_both_settings_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_HYDE", "true")
    monkeypatch.setenv("RETRIEVAL_MULTI_QUERY", "true")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "retrieval_hyde" in str(error.value)
    assert "retrieval_multi_query" in str(error.value)


def test_query_rewriting_is_off_by_default_so_the_baseline_chat_is_unchanged() -> None:
    settings = Settings()

    assert (settings.chat_query_rewrite, settings.chat_rewrite_history_turns) == (
        False,
        3,
    )


def test_query_rewriting_is_switched_on_by_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_QUERY_REWRITE", "true")
    monkeypatch.setenv("CHAT_REWRITE_HISTORY_TURNS", "5")

    settings = Settings()

    assert (settings.chat_query_rewrite, settings.chat_rewrite_history_turns) == (
        True,
        5,
    )


@pytest.mark.parametrize("value", ["0", "6", "-1"])
def test_the_rewrite_history_length_outside_one_to_five_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("CHAT_REWRITE_HISTORY_TURNS", value)

    with pytest.raises(ValidationError, match="chat_rewrite_history_turns"):
        Settings()


def test_the_corrective_loop_is_off_by_default_so_the_baseline_chat_is_unchanged() -> (
    None
):
    settings = Settings()

    assert (settings.chat_corrective, settings.chat_corrective_max_retries) == (
        False,
        2,
    )


def test_the_corrective_loop_is_switched_on_by_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_CORRECTIVE", "true")
    monkeypatch.setenv("CHAT_CORRECTIVE_MAX_RETRIES", "3")

    settings = Settings()

    assert (settings.chat_corrective, settings.chat_corrective_max_retries) == (
        True,
        3,
    )


@pytest.mark.parametrize("value", ["0", "4", "-1"])
def test_the_corrective_retry_limit_outside_one_to_three_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("CHAT_CORRECTIVE_MAX_RETRIES", value)

    with pytest.raises(ValidationError, match="chat_corrective_max_retries"):
        Settings()


def test_the_chat_context_defaults_to_run_0s_4096_and_the_memory_fits_it() -> None:
    # 4096 is what Ollama gave every qwen3:8b caller before RAG-6.12, run 0's value (P2, ADR-150): a new default is a new baseline.
    settings = Settings()

    assert (
        settings.chat_num_ctx,
        settings.chat_answer_reserve,
        settings.chat_history_budget,
        settings.chat_summary_model,
        settings.chat_summary_max_tokens,
        settings.chat_summary_above,
    ) == (4096, 1000, 1500, None, 300, 600)


def test_the_memory_settings_are_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_NUM_CTX", "8192")
    monkeypatch.setenv("CHAT_HISTORY_BUDGET", "3000")
    monkeypatch.setenv("CHAT_SUMMARY_MODEL", "other-model")

    settings = Settings()

    assert (
        settings.chat_num_ctx,
        settings.chat_history_budget,
        settings.chat_summary_model,
    ) == (8192, 3000, "other-model")


def test_a_blank_summary_model_means_the_chat_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_SUMMARY_MODEL", "  ")

    assert Settings().chat_summary_model is None


@pytest.mark.parametrize("value", ["2047", "32769", "0"])
def test_the_chat_context_outside_2048_to_32768_is_rejected(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("CHAT_NUM_CTX", value)

    with pytest.raises(ValidationError, match="chat_num_ctx"):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("CHAT_ANSWER_RESERVE", "99"),
        ("CHAT_HISTORY_BUDGET", "99"),
        ("CHAT_SUMMARY_MAX_TOKENS", "49"),
        ("CHAT_SUMMARY_ABOVE", "99"),
    ],
)
def test_a_memory_size_below_its_minimum_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_a_history_budget_that_leaves_no_room_in_the_context_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 3300 + the 300 of the summary + 512 for the rest of the prompt is 4112, more than 4096.
    monkeypatch.setenv("CHAT_HISTORY_BUDGET", "3300")

    with pytest.raises(ValidationError, match="chat_history_budget"):
        Settings()


def test_the_largest_history_budget_that_fits_the_default_context_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 3284 + 300 + 512 is exactly 4096.
    monkeypatch.setenv("CHAT_HISTORY_BUDGET", "3284")

    assert Settings().chat_history_budget == 3284


def test_an_answer_reserve_above_half_the_context_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHAT_ANSWER_RESERVE", "2049")

    with pytest.raises(ValidationError, match="chat_answer_reserve"):
        Settings()


def test_self_query_is_off_by_default_so_the_baseline_search_is_unchanged() -> None:
    assert Settings().retrieval_self_query is False


@pytest.mark.parametrize("other", ["retrieval_hyde", "retrieval_multi_query"])
def test_self_query_with_another_planning_is_refused_and_both_are_named(
    monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_SELF_QUERY", "true")
    monkeypatch.setenv(other.upper(), "true")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "retrieval_self_query" in str(error.value)
    assert other in str(error.value)


def test_mmr_is_off_by_default_so_the_baseline_search_is_unchanged() -> None:
    settings = Settings()

    assert (settings.retrieval_mmr, settings.retrieval_mmr_lambda) == (False, 0.5)
    assert settings.retrieval_mmr_candidates == 20


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RETRIEVAL_MMR_LAMBDA", "-0.1"),
        ("RETRIEVAL_MMR_LAMBDA", "1.1"),
        ("RETRIEVAL_MMR_LAMBDA", "nan"),
        ("RETRIEVAL_MMR_CANDIDATES", "0"),
        ("RETRIEVAL_MMR_CANDIDATES", "101"),
    ],
)
def test_an_mmr_setting_outside_its_range_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings()


def test_mmr_with_reranking_is_refused_and_both_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_MMR", "true")
    monkeypatch.setenv("RETRIEVAL_RERANK", "true")

    with pytest.raises(ValidationError) as error:
        Settings()

    assert "retrieval_mmr" in str(error.value)
    assert "retrieval_rerank" in str(error.value)


def test_the_child_chunk_settings_default_to_300_with_50_of_overlap() -> None:
    settings = Settings()

    assert (settings.child_chunk_size, settings.child_chunk_overlap) == (300, 50)


def test_a_child_overlap_that_is_not_below_the_size_names_both_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHILD_CHUNK_SIZE", "50")

    with pytest.raises(ValidationError, match="child_chunk_overlap.*child_chunk_size"):
        Settings()


def test_contextual_retrieval_is_off_by_default() -> None:
    assert Settings().retrieval_contextual is False


def test_contextual_retrieval_and_small_to_big_cannot_both_be_on() -> None:
    with pytest.raises(ValidationError, match="retrieval_small_to_big"):
        Settings(retrieval_contextual=True, retrieval_small_to_big=True)


def test_recalled_memories_that_leave_no_room_for_the_rest_of_the_rewrite_prompt_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 20 memories of 1000 characters are about 5000 tokens: more than the context.
    monkeypatch.setenv("MEMORY_RECALL_LIMIT", "20")
    monkeypatch.setenv("MEMORY_TEXT_LIMIT", "1000")

    with pytest.raises(ValidationError, match="memory_recall_limit"):
        Settings()


def test_the_default_memory_settings_fit_the_default_context() -> None:
    settings = Settings()

    assert (
        settings.memory_recall_limit,
        settings.memory_max_per_user,
        settings.memory_text_limit,
    ) == (5, 100, 300)
