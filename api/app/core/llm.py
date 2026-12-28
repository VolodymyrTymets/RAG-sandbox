"""The LangChain clients for the Ollama models, and the guard that keeps tracing local. Task: RAG-1.5 (ADR-110).

Building a client opens no connection, so the app boots with Ollama down.
"""

from collections.abc import Mapping

from langchain_ollama import ChatOllama, OllamaEmbeddings

from app.config import Settings

# `langchain-core` brings LangSmith, which sends every prompt and document to its cloud service once one of these is on.
_TRACING_VARIABLES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)
_OFF_VALUES = frozenset({"", "0", "false", "no", "off"})


class CloudTracingError(RuntimeError):
    """A cloud tracing variable is on, which rule P1 (everything runs locally) does not allow."""


def forbid_cloud_tracing(environ: Mapping[str, str]) -> None:
    """Refuse to go on when `environ` turns LangSmith tracing on; the message names the variables, never a value."""
    enabled = [
        name
        for name in _TRACING_VARIABLES
        if environ.get(name, "").strip().lower() not in _OFF_VALUES
    ]
    if enabled:
        raise CloudTracingError(
            f"unset {', '.join(enabled)}: cloud tracing is not allowed"
        )


def create_chat_model(
    settings: Settings,
    *,
    temperature: float | None = None,
    seed: int | None = None,
    num_predict: int | None = None,
    model: str | None = None,
) -> ChatOllama:
    # `num_ctx` is always sent, from the settings (RAG-6.12, ADR-150): every caller of the chat model asks for the same context, so Ollama never
    # reloads the model between two of them. 4096 is what it gave them by default, run 0's value. `model` is for a caller that names its own
    # (the summary); unset it is the chat model.
    # reasoning=False: qwen3 would stream its thinking first, which delays the first visible token (ADR-117).
    # `temperature` is left to the model's default unless given: the chat is a frozen baseline (P2), and only the dataset
    # drafting (RAG-5.1) and the query expander (RAG-6.3) pass 0 so that their wording varies as little as possible. `seed` and `num_predict` are
    # unset for the chat; the graph extraction (RAG-6.11) caps its reply and, on a retry, fixes a seed.
    return ChatOllama(
        model=model or settings.ollama_llm_model,
        base_url=settings.ollama_llm,
        reasoning=False,
        temperature=temperature,
        seed=seed,
        num_predict=num_predict,
        num_ctx=settings.chat_num_ctx,
    )


def create_embeddings(settings: Settings) -> OllamaEmbeddings:
    return OllamaEmbeddings(
        model=settings.ollama_emb_model, base_url=settings.ollama_emb
    )
