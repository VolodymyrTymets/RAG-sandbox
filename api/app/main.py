"""The FastAPI application: create_app() with lifespan and CORS, and include_router for every module in routers/. Tasks: 1.5, 4.1. The OpenAPI export command is in app/cli.py."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings, get_settings
from app.core.body_limit import BodyLimitMiddleware
from app.core.checkpointer import create_checkpoint_pool, open_checkpointer
from app.core.db import create_engine, create_session_factory
from app.core.errors import ErrorResponse, register_error_handlers
from app.core.events import KafkaEventPublisher
from app.core.graph_db import create_graph_driver
from app.core.llm import create_chat_model, create_embeddings, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.core.memory_store import open_memory_store
from app.core.queue import ArqQueueClient
from app.core.request_id import RequestIdMiddleware
from app.core.rerank import RerankerClient, create_reranker
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.tracing import ChatTracer, create_tracer
from app.graph.graph import GraphBuilder
from app.graph.memory.summarize.summarizer import ThreadSummarizer
from app.graph.memory.summarize.utils.summary_tasks import SummaryTasks
from app.graph.memory.summarize.utils.thread_locks import ThreadLocks
from app.routers import (
    account,
    account_profile,
    account_role,
    auth,
    chat,
    documents,
    files,
    health,
    memories,
    search,
)
from app.services.chat.turn_publisher import TurnPublisher
from app.services.embedding.document_publisher import DocumentPublisher
from app.services.retrievals.corrective.chunk_grader import ChunkGrader
from app.services.retrievals.corrective.query_reformulator import QueryReformulator
from app.services.retrievals.graph_rag.planning import GraphRag
from app.services.retrievals.hyde.passage import HypotheticalPassage
from app.services.retrievals.multi_query.query_expander import QueryExpander
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter
from app.services.retrievals.self_query.extractor import SectionExtractor

API_PREFIX = "/api/v1"
# How long a finished turn's event may still be on its way when the app stops (RAG-6.13): a send cut short loses that turn's memories.
TURN_EVENT_GRACE_SECONDS = 2.0

# The one list of feature routers: the include loop in create_app and the layout test read it.
ROUTERS = (
    account,
    account_profile,
    account_role,
    auth,
    chat,
    documents,
    files,
    health,
    memories,
    search,
)

# One tag per feature router, in the order of the docs. Declared here so /docs lists
# every module even while its router has no route yet.
TAGS = [
    {"name": "account", "description": "The signed-in account."},
    {"name": "account_profile", "description": "Profile of an account."},
    {"name": "account_role", "description": "Roles of an account."},
    {"name": "auth", "description": "Sign-in, tokens and passwords."},
    {"name": "chat", "description": "Ask a question, get the answer streamed."},
    {
        "name": "documents",
        "description": "Admin upload of Markdown files into the searchable docs.",
    },
    {"name": "files", "description": "File upload and download."},
    {"name": "health", "description": "State of the service and its dependencies."},
    {
        "name": "memories",
        "description": "What the chat remembers about the caller: list and delete.",
    },
    {
        "name": "search",
        "description": "Find the chunks of the docs nearest to a question.",
    },
]

# Declared on the app so every route, including one added straight to `app`, documents the
# contract body for 422 and 500 and FastAPI's own HTTPValidationError is not advertised.
# WHY: `Any` is the value type of FastAPI's own `responses` parameter; the dict is passed through unchanged (POC-4.2).
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorResponse, "description": "Validation failed"},
    500: {"model": ErrorResponse, "description": "Unexpected error"},
}

logger = logging.getLogger(__name__)

# The environments that serve /docs, /redoc and /openapi.json (task 11.6): the two a developer runs by hand.
CONTRACT_PAGE_ENVS = frozenset({"local", "development"})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The cache (9.x) is started before the yield and closed after it. The engine and the queue client are built in
    # create_app (neither opens a connection) and closed here.
    engine: AsyncEngine | None = app.state.engine
    queue: ArqQueueClient = app.state.queue
    tracer: ChatTracer = app.state.tracer
    reranker: RerankerClient | None = app.state.reranker
    graph_driver: AsyncDriver | None = app.state.graph_driver
    # RAG-6.12: the saver needs the running loop, so the pool opens here and not in create_app; it opens without waiting for Postgres.
    checkpoint_pool = app.state.checkpoint_pool
    app.state.checkpointer = await open_checkpointer(checkpoint_pool)
    # RAG-6.13: the memory store shares that pool, so it is built after the pool opens and closes with it.
    app.state.memory_store = open_memory_store(checkpoint_pool, app.state.settings)
    # The chat turn is always this graph. It holds no collaborator, so one is compiled here and each request brings its own.
    app.state.turn_graph = GraphBuilder.build(app.state.checkpointer)
    # None while CHAT_QUERY_REWRITE is off: nothing reads a summary then, so none is written.
    app.state.summarizer = ThreadSummarizer.from_settings(
        app.state.settings, app.state.turn_graph, app.state.thread_locks
    )
    summary_tasks: SummaryTasks = app.state.summary_tasks
    turn_tasks: SummaryTasks = app.state.turn_tasks
    turn_sender: TurnPublisher = app.state.turn_publisher
    document_publisher: DocumentPublisher = app.state.document_publisher
    logger.info("application startup")
    try:
        yield
    finally:
        # Before the pool: a summary task writes through the saver.
        await summary_tasks.close()
        # RAG-6.13: before the bus closes; a send that is blocked on a dead broker is cut here and not waited for.
        await turn_tasks.close()
        await turn_sender.close()
        await document_publisher.close()
        if checkpoint_pool is not None:
            await checkpoint_pool.close()
        await queue.close()
        if engine is not None:
            await engine.dispose()
        await tracer.close()
        if reranker is not None:
            await reranker.aclose()
        if graph_driver is not None:
            await graph_driver.close()
        logger.info("application shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    # Rule P1: LangSmith reads the process environment, not our Settings, so that is what is checked.
    forbid_cloud_tracing(os.environ)
    # The Swagger UI, ReDoc and /openapi.json are served for local work only. `app.openapi()` does not need the served
    # route, so `python -m app.cli --export-openapi` works in every environment (POC-11.6, ADR-0033).
    serves_contract = settings.app_env in CONTRACT_PAGE_ENVS
    app = FastAPI(
        title="poc-base-fast-api",
        lifespan=lifespan,
        openapi_tags=TAGS,
        responses=ERROR_RESPONSES,
        docs_url="/docs" if serves_contract else None,
        redoc_url="/redoc" if serves_contract else None,
        openapi_url="/openapi.json" if serves_contract else None,
    )
    # Read by the auth dependencies (app/dependencies.py), so they see what the app booted with.
    app.state.settings = settings
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine) if engine else None
    # RAG-6.12: a closed pool of the checkpointer's own (psycopg); building it opens no connection.
    app.state.checkpoint_pool = create_checkpoint_pool(settings)
    # RAG-4.2: building a client opens no connection, so the app boots with Ollama down (ADR-110).
    app.state.chat_model = create_chat_model(settings)
    app.state.embeddings = create_embeddings(settings)
    # Task 6.1: the Redis pool opens on the first enqueue, so the app boots with no Redis.
    app.state.queue = ArqQueueClient(settings)
    # RAG-5.5: off unless the three LANGFUSE_* settings are set; building it opens no connection either.
    app.state.tracer = create_tracer(settings)
    # RAG-6.2: None unless RETRIEVAL_RERANK is on (the baseline); building it opens no connection, so the app boots with the
    # reranker down and a search then answers 503 (ADR-135).
    app.state.reranker = create_reranker(settings)
    # RAG-6.3: None unless RETRIEVAL_MULTI_QUERY is on (the baseline); a client of the chat model opens no connection either (ADR-137).
    app.state.query_expander = QueryExpander.from_settings(settings)
    # RAG-6.5: None unless RETRIEVAL_HYDE is on (the baseline); a client of the chat model too (ADR-142).
    app.state.hypothetical_passage = HypotheticalPassage.from_settings(settings)
    # RAG-6.6: None unless RETRIEVAL_SELF_QUERY is on (the baseline); a client of the chat model too (ADR-143).
    app.state.section_extractor = SectionExtractor.from_settings(settings)
    # RAG-6.11: no driver and no extractor unless RETRIEVAL_GRAPH is on (the baseline); the driver opens no connection, so the app boots with Neo4j down (ADR-149).
    app.state.graph_driver = (
        create_graph_driver(settings) if settings.retrieval_graph else None
    )
    app.state.graph_rag = GraphRag.from_settings(settings, app.state.graph_driver)
    app.state.query_rewriter = QueryRewriter.from_settings(settings)
    # RAG-6.10: no model while CHAT_CORRECTIVE is off, so the grader accepts every search and the reformulator is never asked (ADR-148).
    app.state.chunk_grader = ChunkGrader.from_settings(settings)
    app.state.query_reformulator = QueryReformulator.from_settings(settings)
    # RAG-6.12: one lock per chat session, so two turns of a chat never run at once. The conversation graph is compiled in the lifespan, with the saver.
    app.state.thread_locks = ThreadLocks()
    app.state.summary_tasks = SummaryTasks()
    # RAG-6.13: building the producer opens no connection, so the app boots with Kafka down.
    app.state.turn_tasks = SummaryTasks("turn event", TURN_EVENT_GRACE_SECONDS)
    app.state.turn_publisher = TurnPublisher(
        KafkaEventPublisher(settings), settings.kafka_turn_completed_topic
    )
    # RAG-7.1: the same, for the events of admin uploads.
    app.state.document_publisher = DocumentPublisher(
        KafkaEventPublisher(settings), settings.kafka_document_added_topic
    )
    # Added before CORS on purpose: the last middleware added is the outermost, and a 413
    # must still carry the CORS headers or a browser reports a CORS error instead.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    # The methods are the ones the Node base's enableCors allowed; "*" headers are echoed
    # on a preflight, which is how Authorization and x-refresh-token (ADR-0008) get through.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "HEAD", "PUT", "PATCH", "POST", "DELETE"],
        allow_headers=["*"],
    )
    # Outside CORS and the body limit, so the 413 and a CORS preflight carry the headers too; the request id is added
    # after it and sits outside it. Starlette's own error middleware is still outside all of ours.
    app.add_middleware(SecurityHeadersMiddleware)
    # The outermost of our middleware: the id is set before anything of ours runs, so a 413 and a preflight carry it.
    # Starlette's error middleware is outside it, which is why an unhandled 500 gets its id from the scope instead
    # (app/core/errors.py).
    app.add_middleware(RequestIdMiddleware)

    register_error_handlers(app, expose_trace=settings.app_env == "local")

    api = APIRouter(prefix=API_PREFIX)

    for module in ROUTERS:
        api.include_router(module.router)

    app.include_router(api)
    return app


def run() -> None:
    """Console script `api` (ADR-0012): serve create_app() on PORT."""
    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        # log_config=None keeps uvicorn's own handlers off, so its lines use our JSON format.
        log_config=None,
        # uvicorn handles SIGTERM itself; the timeout bounds how long in-flight requests get.
        timeout_graceful_shutdown=settings.shutdown_timeout_seconds,
    )
