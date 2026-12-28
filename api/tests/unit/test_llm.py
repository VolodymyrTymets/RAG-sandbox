"""The LangChain clients and the guard against cloud tracing (rule P1). Task: RAG-1.5."""

import pytest

from app.config import Settings
from app.core.llm import (
    CloudTracingError,
    create_chat_model,
    create_embeddings,
    forbid_cloud_tracing,
)
from app.main import create_app

# Port 1 has nothing listening: building a client must not connect.
SETTINGS = Settings(
    ollama_llm="http://llm.test:1",
    ollama_emb="http://emb.test:1",
    ollama_llm_model="llm-model",
    ollama_emb_model="emb-model",
)

TRACING_VARIABLES = [
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
]


def test_the_chat_model_takes_its_server_and_model_from_the_settings() -> None:
    chat = create_chat_model(SETTINGS)

    assert (chat.base_url, chat.model) == ("http://llm.test:1", "llm-model")


def test_the_chat_model_has_reasoning_off() -> None:
    # qwen3 would otherwise stream its thinking before the answer (ADR-117).
    assert create_chat_model(SETTINGS).reasoning is False


def test_the_chat_model_leaves_the_temperature_unset_unless_given() -> None:
    # The chat is a frozen baseline setting (P2): only the dataset drafting asks for 0.
    assert create_chat_model(SETTINGS).temperature is None
    assert create_chat_model(SETTINGS, temperature=0).temperature == 0


def test_the_chat_model_is_always_given_the_context_of_the_settings() -> None:
    # One value for every caller, so Ollama never reloads the model between two of them (RAG-6.12, ADR-150).
    assert create_chat_model(SETTINGS).num_ctx == SETTINGS.chat_num_ctx == 4096
    assert create_chat_model(SETTINGS, temperature=0).num_ctx == 4096


def test_the_chat_model_can_be_asked_for_another_model_with_the_same_context() -> None:
    chat = create_chat_model(SETTINGS, model="other-model")

    assert (chat.model, chat.num_ctx) == ("other-model", 4096)


def test_the_embeddings_take_their_server_and_model_from_the_settings() -> None:
    embeddings = create_embeddings(SETTINGS)

    assert (embeddings.base_url, embeddings.model) == ("http://emb.test:1", "emb-model")


@pytest.mark.parametrize("name", TRACING_VARIABLES)
@pytest.mark.parametrize("value", ["true", "True", "1", " yes "])
def test_a_tracing_variable_set_to_true_is_refused_and_named(
    name: str, value: str
) -> None:
    with pytest.raises(CloudTracingError, match=name):
        forbid_cloud_tracing({name: value})


@pytest.mark.parametrize("environ", [{}, {"LANGSMITH_TRACING": "false"}])
def test_unset_or_false_tracing_is_accepted(environ: dict[str, str]) -> None:
    forbid_cloud_tracing(environ)


def test_the_app_refuses_to_start_with_tracing_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")

    with pytest.raises(CloudTracingError, match="LANGSMITH_TRACING"):
        create_app(Settings())
