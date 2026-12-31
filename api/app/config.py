"""Settings read from the environment and validated once at boot. Tasks: 1.5, RAG-1.5."""

import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BeforeValidator,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The web client's dev server. ./set-ports.sh moves it, hence the CORS_ORIGINS override.
DEFAULT_CORS_ORIGINS: tuple[str, ...] = ("http://localhost:3000",)


# Where ./fetch-corpus.sh puts the NestJS docs (ADR-114). Built from this file, as cli.py does for OPENAPI_PATH, because
# every command runs with `uv --directory api`: a path relative to the working directory would point at the wrong place.
DEFAULT_CORPUS_DIR = Path(__file__).resolve().parent.parent / "assets" / "corpus"

# ADR-0004: SQLAlchemy async with the asyncpg driver; any other scheme fails at boot.
DATABASE_URL_SCHEME = "postgresql+asyncpg://"

# RAG-6.12: tokens of the rewrite prompt that the memory settings leave alone: its instructions, the question and the reply (R0: prompts of 88 to 127 tokens).
REWRITE_PROMPT_MARGIN = 512


def parse_cors_origins(raw: str | None) -> list[str]:
    """Split a comma-separated list; an unset, empty or blank value means the defaults."""
    origins = [origin.strip() for origin in (raw or "").split(",") if origin.strip()]
    return origins or list(DEFAULT_CORS_ORIGINS)


DEFAULT_FILE_ALLOWED_MIME_TYPES = ("image/jpeg", "image/png")
# How the retrieval step ranks chunks (RAG-6.1, ADR-134). One definition for the setting and the service.
RetrievalMode = Literal["vector", "hybrid"]

# Rule P1: the reranker is sent the question and chunk text, so it may only be a server on this machine: by its loopback
# names, or from a container through the host (RAG-6.2, ADR-135).
LOCAL_RERANK_HOSTS = frozenset({"localhost", "127.0.0.1", "host.docker.internal"})

# Rule P1: traces hold questions, chunks and answers, so the only Langfuse the app may send them to is one on this
# machine: by its loopback names, from a container through the host, or by the compose service name.
LOCAL_LANGFUSE_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "host.docker.internal", "langfuse-web"}
)

# Rule P1: the graph holds entities taken from chunks and from questions, so the only Neo4j the app may write to or read from is
# one on this machine: by its loopback names, from a container through the host, or by the compose service name (RAG-6.11).
LOCAL_NEO4J_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "host.docker.internal", "neo4j"}
)
NEO4J_SCHEMES = frozenset({"bolt", "neo4j"})


def _normalise_mime_type(item: str) -> str:
    # The same rule FileAssertService applies to an upload: `image/PNG; charset=x` is `image/png`.
    media_type = item.split(";", 1)[0].strip().lower()
    if "/" not in media_type:
        # The message names the shape, never the value.
        raise ValueError("each mime type must look like type/subtype")
    return media_type


def _mime_types_from_env(value: str | list[str] | None) -> list[str]:
    # NoDecode hands the raw string over; a list (from code) is normalised the same way.
    items = value.split(",") if isinstance(value, str) else (value or [])
    return [_normalise_mime_type(item) for item in items if item.strip()]


def _cors_origins_from_env(value: str | list[str] | None) -> list[str]:
    # NoDecode hands the raw string over; a list (from code) is already parsed.
    if isinstance(value, list):
        return value
    return parse_cors_origins(value)


# ADR-0010: the token lifetimes keep the Node base's `15m` / `55min` / `7d` notation.
_DURATION_UNITS = {
    "s": timedelta(seconds=1),
    "m": timedelta(minutes=1),
    "min": timedelta(minutes=1),
    "h": timedelta(hours=1),
    "d": timedelta(days=1),
}
_DURATION_PATTERN = re.compile(r"(\d+)(s|min|m|h|d)")

# Below this a HS256 key is guessable; only enforced outside local and test (task 4.4).
MIN_JWT_SECRET_LENGTH = 32
_STRICT_ENVS = {"development", "production"}


def parse_duration(raw: str) -> timedelta:
    """Read `30s`, `15m`, `55min`, `2h` or `7d`; anything else, and zero, is an error."""
    match = _DURATION_PATTERN.fullmatch(raw.strip())
    if match is None:
        raise ValueError("duration must look like 30s, 15m, 55min, 2h or 7d")
    duration = int(match.group(1)) * _DURATION_UNITS[match.group(2)]
    if duration <= timedelta(0):
        raise ValueError("duration must be greater than zero")
    return duration


def _duration_from_env(value: str | timedelta) -> timedelta:
    # A timedelta (from code) is already parsed.
    return parse_duration(value) if isinstance(value, str) else value


def _blank_to_none(value: str | None) -> str | None:
    # A blank line in .env, such as `DATABASE_URL=`, means "off", the same as unset.
    return value.strip() or None if isinstance(value, str) else value


class Settings(BaseSettings):
    # extra="ignore": the env templates list variables that later tasks start reading.
    # hide_input_in_errors: DATABASE_URL carries a password, and a boot error goes to stderr
    # before logging is configured, so no rejected value may be echoed back.
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    app_env: Literal["local", "development", "test", "production"] = "local"
    # Loopback by default; the container image sets 0.0.0.0, because a server bound to
    # 127.0.0.1 inside a container cannot be reached from outside it (task 11.1).
    host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=3001, ge=1, le=65535)
    # 12 MiB: above FILE_MAX_SIZE (10 MB) plus multipart overhead; FileAssertService
    # (task 8.1) enforces the real upload limit.
    max_request_body_bytes: int = Field(default=12_582_912, gt=0)
    # How long SIGTERM lets in-flight requests finish before uvicorn cancels them.
    shutdown_timeout_seconds: int = Field(default=10, ge=1)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # None means "no database": the app still boots, only a route that needs a session fails.
    database_url: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    # Tasks 4.4 and 7.x. Unset is allowed in local and test (the app boots, only issuing or
    # checking a token fails); development and production refuse to boot, see below.
    jwt_secret: Annotated[SecretStr | None, BeforeValidator(_blank_to_none)] = None
    jwt_refresh_token_secret: Annotated[
        SecretStr | None, BeforeValidator(_blank_to_none)
    ] = None
    jwt_access_token_expires_in: Annotated[
        timedelta, BeforeValidator(_duration_from_env)
    ] = timedelta(minutes=15)
    jwt_refresh_token_expires_in: Annotated[
        timedelta, BeforeValidator(_duration_from_env)
    ] = timedelta(days=7)
    cors_origins: Annotated[
        list[str], NoDecode, BeforeValidator(_cors_origins_from_env)
    ] = Field(default_factory=lambda: list(DEFAULT_CORS_ORIGINS))
    # Task 8.1: the upload limits `FileAssertService` enforces. Bytes; the body limit above stays larger.
    file_max_size: int = Field(default=10_485_760, gt=0)
    # RAG-7.1 (ADR-152): the most bytes one admin upload of a Markdown file may have. The largest corpus file is 249,820 bytes.
    # Under `max_request_body_bytes`, so this route's own 413 answers first.
    document_upload_max_size: int = Field(default=1_048_576, gt=0)
    # An unset variable means the defaults; one that is set but holds no type is refused, because an
    # empty allow-list would reject every upload without saying why.
    file_allowed_mime_types: Annotated[
        list[str], NoDecode, BeforeValidator(_mime_types_from_env), Field(min_length=1)
    ] = Field(default_factory=lambda: list(DEFAULT_FILE_ALLOWED_MIME_TYPES))

    # Task 6.1: where the arq queue lives. Only a connection is opened with these, and only on the first
    # enqueue or in the worker process, so the API boots with no Redis. The database index is a setting
    # because the tests run on index 15 and never touch a developer's own queue.
    redis_host: str = Field(default="localhost", min_length=1)
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_database: int = Field(default=0, ge=0, le=15)
    redis_password: Annotated[SecretStr | None, BeforeValidator(_blank_to_none)] = None

    # RAG-1.5. Base URLs of the Ollama server for the LLM and for the embeddings (ADR-108), and the models on it.
    ollama_llm: str = "http://localhost:11434"
    ollama_emb: str = "http://localhost:11434"
    ollama_llm_model: str = Field(default="qwen3:8b", min_length=1)
    ollama_emb_model: str = Field(default="bge-m3", min_length=1)
    # The length of one embedding of `ollama_emb_model`; the vector columns (2.2) take their size from it.
    vector_dimension: int = Field(default=1024, gt=0)
    # RAG-3.2. The folder with the Markdown files to ingest.
    corpus_dir: Path = DEFAULT_CORPUS_DIR
    # RAG-4.2 (ADR-117). How many chunks the chat reads per question: a frozen baseline setting (P2), recall@5 in 5.3.
    retrieval_top_k: int = Field(default=5, ge=1, le=20)
    # RAG-4.5 (ADR-123). When even the nearest chunk is farther than this cosine distance (0 to 2), the chat answers
    # "not found in the docs" without asking the model. A frozen baseline setting too (P2); 2 turns the limit off.
    retrieval_max_distance: float = Field(default=0.55, ge=0, le=2, allow_inf_nan=False)
    # RAG-6.1 (ADR-134). `vector` is the baseline search (run 0); `hybrid` merges it with a keyword search by reciprocal
    # rank fusion. Not in the frozen list of run 0, so the default must stay `vector` until a measured run says otherwise (P2).
    retrieval_mode: RetrievalMode = "vector"
    # The constant of the fusion, `1 / (retrieval_rrf_k + rank)` per list; 60 is the value the technique is usually given.
    retrieval_rrf_k: int = Field(default=60, ge=1)
    # How many chunks each of the two searches hands to the fusion; `max(k, this)` is used, so a large `k` is never short.
    retrieval_candidates: int = Field(default=20, ge=1, le=200)
    # RAG-6.2 (ADR-135). Off is the baseline: no request goes to the reranker. On, the search takes a pool of
    # `max(k, retrieval_rerank_candidates)` chunks from the mode above, has a cross-encoder rerank it, and keeps the best `k`.
    # Not in the frozen list of run 0, so the default must stay off until a measured run says otherwise (P2).
    retrieval_rerank: bool = False
    retrieval_rerank_candidates: int = Field(default=20, ge=1, le=100)
    # The host `llama-server --reranking` (ADR-135). From a container, `http://host.docker.internal:8081`, as for Ollama.
    rerank_url: str = "http://localhost:8081"
    # Seconds for one rerank call; 20 chunks took under 2 s on the development machine (R0 of RAG-6.2).
    rerank_timeout: float = Field(default=30, gt=0, le=300, allow_inf_nan=False)
    # RAG-6.8 (ADR-145). Off is the baseline. On, the vector ranking matches the child chunks and returns the chunks they were cut from; needs
    # `--build-child-chunks` first, else every search is a 503. Not in run 0's frozen list; stays off until measured.
    retrieval_small_to_big: bool = False
    # RAG-6.9 (ADR-146). Off is the baseline. On, both rankings read each chunk's text with its written context in front; needs
    # `--build-contextual-chunks` first, else every search is a 503. Not together with `retrieval_small_to_big`: both replace the vector
    # ranking (P2). Not in run 0's frozen list; stays off until measured.
    retrieval_contextual: bool = False
    # RAG-6.7 (ADR-144). Off is the baseline. On, the search takes a pool of `max(k, retrieval_mmr_candidates)` chunks and maximal marginal
    # relevance picks `k` of them: `retrieval_mmr_lambda` weighs the place in the pool against the likeness to a chunk already picked
    # (1 is the pool order, 0 is diversity only). Not together with `retrieval_rerank`: both reorder the pool (P2). Not in run 0's frozen
    # list; stays off until measured.
    retrieval_mmr: bool = False
    retrieval_mmr_lambda: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    retrieval_mmr_candidates: int = Field(default=20, ge=1, le=100)
    # RAG-6.3 (ADR-137). Off is the baseline: the question is embedded once and no variant is asked of the chat model. On, the local
    # chat model writes `retrieval_multi_query_variants` rewordings, each is searched like the question (with the mode above) and the
    # rankings are fused. Not in the frozen list of run 0, so the default must stay off until a measured run says otherwise (P2).
    retrieval_multi_query: bool = False
    retrieval_multi_query_variants: int = Field(default=3, ge=1, le=5)
    # RAG-6.5 (ADR-142). Off is the baseline. On, the local chat model writes a hypothetical passage that answers the question, the passage is
    # searched like the question (with the mode above) and the two rankings are fused. Not together with `retrieval_multi_query`: both plan extra
    # queries, and a run measures one change (P2). Not in run 0's frozen list; stays off until measured.
    retrieval_hyde: bool = False
    # RAG-6.6 (ADR-143). Off is the baseline. On, the local chat model picks at most one docs section (a top folder of the corpus) for the
    # question, the question is searched in that section too and the two rankings are fused. Not together with the two planning settings
    # above (one change per run, P2). Not in run 0's frozen list; stays off until measured.
    retrieval_self_query: bool = False
    # RAG-6.11. Off is the baseline. On, the local chat model names the entities of the question, the graph in Neo4j gives the chunks that
    # mention them or their neighbours, and that ranking is fused with the question's. Needs `--build-graph` first. Not together with the
    # three planning settings above (one change per run, P2). Not in run 0's frozen list; stays off until measured.
    retrieval_graph: bool = False
    # RAG-6.11. The Neo4j of the optional `graph` compose profile. `bolt://neo4j:7687` from a container, `bolt://localhost:<port>` from the
    # host. Checked as local whenever it is set, because `--build-graph` writes corpus entities to it even with the search setting off (P1).
    neo4j_uri: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    neo4j_user: str = "neo4j"
    neo4j_password: Annotated[SecretStr | None, BeforeValidator(_blank_to_none)] = None
    # RAG-6.4 (ADR-139). Off is the baseline: the chat searches the question as asked. On, a follow-up in a chat with earlier turns is first
    # rewritten by the local chat model into a standalone question from the last `chat_rewrite_history_turns` turns; the rewrite is only searched,
    # never stored or put in the prompt. A chat setting, not a search one: `/search` has no history. Not in run 0's frozen list; stays off until measured (P2).
    chat_query_rewrite: bool = False
    chat_rewrite_history_turns: int = Field(default=3, ge=1, le=5)
    # RAG-6.10 (ADR-148). The chat turn always runs as a LangGraph graph; this switches only its corrective part. Off is the baseline: the grader
    # and the reformulator have no model, accept every search and retry nothing, so a turn is retrieve then answer as before. On, the local chat
    # model grades each search and, when the chunks do not answer the question, reformulates it and searches again at most
    # `chat_corrective_max_retries` times before the fixed "not found in the docs" answer (P3). Not in run 0's frozen list; stays off until measured (P2).
    chat_corrective: bool = False
    chat_corrective_max_retries: int = Field(default=2, ge=1, le=3)
    # RAG-6.12 (ADR-150), short-term memory. `chat_num_ctx` is sent to every `qwen3:8b` caller: 4096 is what Ollama gave them by default, which is
    # run 0's value, so the eval is unchanged (P2); the eval records it, so a run at another value starts a new series. The memory feeds the query
    # rewrite only, never the answering prompt (P3): `chat_history_budget` caps the tokens of earlier turns in the rewrite prompt,
    # `chat_answer_reserve` is kept free for the answer, and a summary of older turns (`chat_summary_max_tokens` long, written once the older turns
    # hold `chat_summary_above` tokens) is written only while the rewrite is on. Not in run 0's frozen list.
    chat_num_ctx: int = Field(default=4096, ge=2048, le=32768)
    chat_answer_reserve: int = Field(default=1000, ge=100)
    chat_history_budget: int = Field(default=1500, ge=100)
    # Blank is the chat model itself: a second model would evict `qwen3:8b` from memory on the 16 GB machine (P4, R0 of RAG-6.12).
    chat_summary_model: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    chat_summary_max_tokens: int = Field(default=300, ge=50)
    chat_summary_above: int = Field(default=600, ge=100)

    # RAG-6.13 (ADR-151), long-term memory: facts about a user kept across chats, always on, never measured against run 0 (P2: they feed the query
    # rewrite only, and the eval has no account). `memory_recall_limit` memories are read per turn; a user holds at most `memory_max_per_user`, each
    # at most `memory_text_limit` characters. The extractor shows the model the `memory_extract_context` existing memories nearest to the turn.
    # Blank `memory_extract_model` is the chat model: a second model would evict it from memory (P4).
    memory_recall_limit: int = Field(default=5, ge=1, le=20)
    memory_max_per_user: int = Field(default=100, ge=1, le=1000)
    memory_extract_context: int = Field(default=10, ge=0, le=50)
    memory_text_limit: int = Field(default=300, ge=20, le=1000)
    memory_extract_model: Annotated[str | None, BeforeValidator(_blank_to_none)] = None

    # Kafka. Every value the app gives to its Kafka clients is here (ADR-115, ADR-118); the broker's own settings are in
    # docker-compose.yml, and the health probe uses the timeout all probes share (app/core/health.py).
    kafka_bootstrap_servers: str = Field(
        default="localhost:9092",
        min_length=1,
        description="Brokers to connect to, as a comma-separated host:port list. Containers use kafka:19092, a run on "
        "the host the published port.",
    )
    kafka_document_added_topic: str = Field(
        default="document.added",
        min_length=1,
        description="Topic that carries one event per file to ingest.",
    )
    kafka_turn_completed_topic: str = Field(
        default="chat.turn.completed",
        min_length=1,
        description="Topic that carries one event per finished chat turn, read by the memory extractor (RAG-6.13).",
    )
    kafka_memory_group_id: str = Field(
        default="memory-extraction",
        min_length=1,
        description="Consumer group of the memory extractor. Its committed offsets are kept under this name, so a new "
        "name reads the topic again.",
    )
    kafka_ingest_group_id: str = Field(
        default="document-ingestion",
        min_length=1,
        description="Consumer group of the ingestion consumer. Its committed offsets are kept under this name, so a new "
        "name reads the topic again.",
    )
    kafka_request_timeout_seconds: float = Field(
        default=5.0,
        gt=0,
        description="How long one Kafka call has to be answered before the broker counts as unreachable.",
    )
    kafka_acks: Literal["0", "1", "all"] = Field(
        default="all",
        description="How many acknowledgements a sent event needs: 0 none, 1 the partition leader, all every in-sync "
        "replica.",
    )
    kafka_enable_idempotence: bool = Field(
        default=True,
        description="Whether the producer's own retries are kept from writing an event twice. Needs kafka_acks=all.",
    )
    kafka_topic_partitions: int = Field(
        default=1,
        ge=1,
        description="Partitions of a topic the publisher creates. An existing topic is not changed.",
    )
    kafka_topic_replication_factor: int = Field(
        default=1,
        ge=1,
        description="Copies of each partition of a topic the publisher creates. The development stack has one broker, "
        "so 1.",
    )
    kafka_auto_offset_reset: Literal["earliest", "latest"] = Field(
        default="earliest",
        description="Where a consumer group with no committed offset starts: at the oldest event the topic still holds, "
        "or only at new ones.",
    )
    kafka_poll_seconds: float = Field(
        default=1.0,
        gt=0,
        description="How long one read waits for an event. An idle consumer notices a stop request within this time.",
    )
    kafka_idle_check_seconds: float = Field(
        default=10.0,
        gt=0,
        description="How long a consumer reads nothing before it asks the broker whether it is still there.",
    )

    # RAG-8.2 (ADR-156), Phase 8. Which provider each part runs on. Local is the default and the baseline of run 0 (P1, P2); a cloud one is
    # chosen on purpose and needs its settings below, else the boot stops. Nothing reads these yet: `llm_provider` (chat and embeddings)
    # is read from 8.3 and 8.4, `events_backend` from 8.6, `corpus_store` from 8.7, so a cloud choice still runs local until then.
    llm_provider: Literal["ollama", "bedrock"] = "ollama"
    events_backend: Literal["kafka", "sqs"] = "kafka"
    corpus_store: Literal["local", "s3"] = "local"
    # None means "not set", and a blank line in .env is the same. No defaults for the model IDs: a default would let the boot pass with a
    # model nobody chose. None of these is a secret; the AWS credentials are the SDK's own chain, not settings.
    aws_region: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    aws_s3_bucket: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    aws_sqs_queue_url: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    bedrock_llm_model_id: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    bedrock_embedding_model_id: Annotated[
        str | None, BeforeValidator(_blank_to_none)
    ] = None

    # RAG-3.3. Chunk length and overlap in characters. Every later technique is compared with the baseline made with
    # these values (P2), so they are settings and not a library default. Overlap 0 is allowed: "no overlap" is a run too.
    chunk_size: int = Field(default=1000, gt=0)
    chunk_overlap: int = Field(default=200, ge=0)
    # RAG-6.8 (ADR-145). The length and overlap in characters of the child chunks `--build-child-chunks` cuts from each chunk. Read when they
    # are built: another value needs `chunk_children` emptied by hand. Not in run 0's frozen list.
    child_chunk_size: int = Field(default=300, gt=0)
    child_chunk_overlap: int = Field(default=50, ge=0)
    # RAG-3.4. How many chunks go to Ollama in one embedding call. It changes speed and memory, not the vectors.
    embedding_batch_size: int = Field(default=32, ge=1)

    # RAG-5.5. Tracing of the chat to a local Langfuse. All three unset means tracing is off.
    langfuse_base_url: Annotated[str | None, BeforeValidator(_blank_to_none)] = None
    langfuse_public_key: Annotated[
        SecretStr | None, BeforeValidator(_blank_to_none)
    ] = None
    langfuse_secret_key: Annotated[
        SecretStr | None, BeforeValidator(_blank_to_none)
    ] = None

    @field_validator("langfuse_base_url")
    @classmethod
    def _require_local_langfuse(cls, value: str | None) -> str | None:
        # The message never echoes the value: a URL can carry credentials.
        if value is None:
            return value
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or "@" in parts.netloc
            or parts.hostname not in LOCAL_LANGFUSE_HOSTS
        ):
            allowed = ", ".join(sorted(LOCAL_LANGFUSE_HOSTS))
            raise ValueError(
                f"must be an http:// or https:// URL of a local Langfuse ({allowed})"
            )
        return value

    @model_validator(mode="after")
    def _require_all_langfuse_settings_or_none(self) -> Self:
        values = {
            "langfuse_base_url": self.langfuse_base_url,
            "langfuse_public_key": self.langfuse_public_key,
            "langfuse_secret_key": self.langfuse_secret_key,
        }
        missing = [name for name, value in values.items() if value is None]
        if missing and len(missing) != len(values):
            raise ValueError(
                "tracing needs all three Langfuse settings or none; missing: "
                + ", ".join(missing)
            )
        return self

    @model_validator(mode="after")
    def _require_overlap_below_size(self) -> Self:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be smaller than chunk_size")
        if self.child_chunk_overlap >= self.child_chunk_size:
            raise ValueError(
                "child_chunk_overlap must be smaller than child_chunk_size"
            )
        return self

    @model_validator(mode="after")
    def _require_memory_to_fit_the_context(self) -> Self:
        # The rewrite prompt holds the summary, the earlier turns, its instructions, the question and the reply: those last three need room too.
        if (
            self.chat_history_budget
            + self.chat_summary_max_tokens
            + REWRITE_PROMPT_MARGIN
            > self.chat_num_ctx
        ):
            raise ValueError(
                "chat_history_budget and chat_summary_max_tokens must leave "
                f"{REWRITE_PROMPT_MARGIN} tokens of chat_num_ctx for the rest of the rewrite prompt"
            )
        if self.chat_answer_reserve > self.chat_num_ctx // 2:
            raise ValueError("chat_answer_reserve must be at most half of chat_num_ctx")
        return self

    @model_validator(mode="after")
    def _require_recalled_memories_to_fit_the_context(self) -> Self:
        # At 4 characters a token. The turns of the rewrite prompt are trimmed to what the memories leave (`PromptBudget.history_allowance`), so only
        # the memories themselves must fit, with the margin for the instructions, the question and the reply.
        if (
            self.memory_recall_limit * self.memory_text_limit // 4
            + REWRITE_PROMPT_MARGIN
            > self.chat_num_ctx
        ):
            raise ValueError(
                "memory_recall_limit and memory_text_limit must leave "
                f"{REWRITE_PROMPT_MARGIN} tokens of chat_num_ctx for the rest of the rewrite prompt"
            )
        return self

    @model_validator(mode="after")
    def _require_recall_within_the_cap(self) -> Self:
        if self.memory_recall_limit > self.memory_max_per_user:
            raise ValueError("memory_recall_limit must be at most memory_max_per_user")
        return self

    @model_validator(mode="after")
    def _require_one_reordering(self) -> Self:
        if self.retrieval_mmr and self.retrieval_rerank:
            raise ValueError(
                "retrieval_mmr and retrieval_rerank cannot both be on: switch one off"
            )
        return self

    @model_validator(mode="after")
    def _require_one_vector_ranking(self) -> Self:
        if self.retrieval_contextual and self.retrieval_small_to_big:
            raise ValueError(
                "retrieval_contextual and retrieval_small_to_big cannot both be on: switch one off"
            )
        return self

    @model_validator(mode="after")
    def _require_one_query_planning(self) -> Self:
        planning = {
            "retrieval_hyde": self.retrieval_hyde,
            "retrieval_multi_query": self.retrieval_multi_query,
            "retrieval_self_query": self.retrieval_self_query,
            "retrieval_graph": self.retrieval_graph,
        }
        on = [name for name, value in planning.items() if value]
        if len(on) > 1:
            raise ValueError(f"{' and '.join(on)} cannot both be on: switch one off")
        return self

    @field_validator("neo4j_uri")
    @classmethod
    def _require_local_neo4j_uri(cls, value: str | None) -> str | None:
        # The message never echoes the value: a URI can carry credentials.
        if value is None:
            return value
        parts = urlsplit(value)
        if (
            parts.scheme not in NEO4J_SCHEMES
            or "@" in parts.netloc
            or parts.hostname not in LOCAL_NEO4J_HOSTS
        ):
            allowed = ", ".join(sorted(LOCAL_NEO4J_HOSTS))
            raise ValueError(
                f"must be a bolt:// or neo4j:// URI of a Neo4j on this machine ({allowed})"
            )
        return value

    @model_validator(mode="after")
    def _require_neo4j_settings_when_graph_is_on(self) -> Self:
        if self.retrieval_graph and (
            self.neo4j_uri is None or self.neo4j_password is None
        ):
            raise ValueError("retrieval_graph needs neo4j_uri and neo4j_password")
        return self

    @model_validator(mode="after")
    def _require_the_settings_of_each_cloud_provider(self) -> Self:
        needs: dict[str, tuple[str, ...]] = {
            "llm_provider=bedrock": (
                "aws_region",
                "bedrock_llm_model_id",
                "bedrock_embedding_model_id",
            ),
            "events_backend=sqs": ("aws_region", "aws_sqs_queue_url"),
            "corpus_store=s3": ("aws_region", "aws_s3_bucket"),
        }
        chosen = {
            "llm_provider=bedrock": self.llm_provider == "bedrock",
            "events_backend=sqs": self.events_backend == "sqs",
            "corpus_store=s3": self.corpus_store == "s3",
        }
        cloud = [choice for choice, on in chosen.items() if on]
        # Each name once, in field order, however many providers need it.
        wanted = {name for choice in cloud for name in needs[choice]}
        missing = [
            name
            for name in type(self).model_fields
            if name in wanted and getattr(self, name) is None
        ]
        if missing:
            # Names only: a queue URL carries an account id.
            verb = "needs" if len(cloud) == 1 else "need"
            raise ValueError(f"{', '.join(cloud)} {verb}: {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _require_all_acks_for_idempotence(self) -> Self:
        # aiokafka refuses the pair only when the producer is made, which is at the first event and not at boot.
        if self.kafka_enable_idempotence and self.kafka_acks != "all":
            raise ValueError("kafka_enable_idempotence needs kafka_acks=all")
        return self

    @field_validator("ollama_llm", "ollama_emb")
    @classmethod
    def _require_http_url(cls, value: str) -> str:
        # The message never echoes the value: a URL can carry credentials.
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must be an http:// or https:// URL with a host")
        return value

    @field_validator("rerank_url")
    @classmethod
    def _require_local_rerank_url(cls, value: str) -> str:
        # The message never echoes the value: a URL can carry credentials.
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or "@" in parts.netloc
            or parts.hostname not in LOCAL_RERANK_HOSTS
        ):
            allowed = ", ".join(sorted(LOCAL_RERANK_HOSTS))
            raise ValueError(
                f"must be an http:// or https:// URL of a reranker on this machine ({allowed})"
            )
        return value

    @field_validator("database_url")
    @classmethod
    def _require_asyncpg_scheme(cls, value: str | None) -> str | None:
        # The message names the field and the scheme, never the value (it holds a password).
        if value is not None and not value.startswith(DATABASE_URL_SCHEME):
            raise ValueError(f"database_url must start with {DATABASE_URL_SCHEME}")
        return value

    @model_validator(mode="after")
    def _require_strong_jwt_secrets(self) -> Self:
        if self.app_env not in _STRICT_ENVS:
            return self
        # Messages name the fields, never the values (they are secrets).
        problems: list[str] = []
        for name in ("jwt_secret", "jwt_refresh_token_secret"):
            secret: SecretStr | None = getattr(self, name)
            if secret is None:
                problems.append(f"{name} must be set")
            elif len(secret.get_secret_value()) < MIN_JWT_SECRET_LENGTH:
                problems.append(
                    f"{name} must be at least {MIN_JWT_SECRET_LENGTH} characters"
                )
        if (
            self.jwt_secret is not None
            and self.jwt_refresh_token_secret is not None
            and self.jwt_secret.get_secret_value()
            == self.jwt_refresh_token_secret.get_secret_value()
        ):
            problems.append("jwt_secret and jwt_refresh_token_secret must differ")
        if problems:
            raise ValueError(f"{self.app_env}: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    """Build the settings once; a bad value stops the boot here, not on first use."""
    return Settings()
