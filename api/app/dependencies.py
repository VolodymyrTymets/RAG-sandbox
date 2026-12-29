"""Shared FastAPI dependencies: the current account from the Bearer token, the refresh account, require_roles and one provider per service. Tasks: 4.4, 5.2, 6.1, 7.3, 7.4, I.9, RAG-1.1.

Task 4.4 builds the two token dependencies. They verify the token only and return its claims;
loading the account (and rejecting a deleted one) is done by the route that needs it, as `GET /account` does
(task 5.3, ADR-0022); the refresh-hash check is `TokenService.rotate`, which `POST /auth/refresh` calls with `refresh_credentials` (task 7.4). Task 5.2 adds `require_roles`, the role layer of rule P7.
Issue I.9 adds the service providers (ADR-0025): a route never builds a service, it takes `Depends(get_x_service)`, so a test can
swap one through `dependency_overrides` and a request shares one session (`get_session` is cached per request).
The chat routes reject a deleted account here, in `live_account` (RAG-4.4, ADR-124): their history is personal data.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.db import get_session
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.health import build_probes
from app.core.queue import QueueClient
from app.core.security import TokenClaims, TokenType, verify_token
from app.core.tracing import ChatTracer
from app.graph.graph import Conversation
from app.graph.memory.summarize.summarizer import ThreadSummarizer
from app.graph.memory.summarize.utils.summary_tasks import SummaryTasks
from app.graph.memory.summarize.utils.thread_locks import ThreadLocks
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.models import AccountRoleType
from app.services.auth.account import AccountService
from app.services.auth.account_profile import AccountProfileService
from app.services.auth.account_role import AccountRoleService
from app.services.auth.password_auth import PasswordAuthService
from app.services.auth.tokens import TokenService
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_history_service import ChatHistoryService
from app.services.chat.chat_history.chat_history_turns_service import (
    ChatHistoryTurnsService,
)
from app.services.chat.long_term_memory.memory_manager import MemoryManager
from app.services.chat.long_term_memory.memory_recall import (
    MemoryRecall,
    MemoryRecalling,
)
from app.services.chat.tracing.trace_observer import TraceObserver
from app.services.chat.tracing.turn_trace import TurnTrace
from app.services.chat.turn_publisher import TurnPublisher
from app.services.embedding.document_publisher import DocumentPublisher
from app.services.embedding.document_upload import DocumentUploadService
from app.services.files.file_assert import FileAssertService
from app.services.files.files import FilesService
from app.services.health import HealthService
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating
from app.services.retrievals.service import RetrievalService

REFRESH_HEADER_NAME = "x-refresh-token"

# auto_error=False: the schemes would answer 401/403 with their own body, and the contract
# body is built by the error handlers instead.
_bearer = HTTPBearer(auto_error=False, description="Access token from sign-in")
_refresh_header = APIKeyHeader(
    name=REFRESH_HEADER_NAME, auto_error=False, description="Refresh token"
)


def app_settings(request: Request) -> Settings:
    """The settings the app was built with (`create_app` stores them), not a second read of the environment."""
    settings: Settings = request.app.state.settings
    return settings


def get_queue(request: Request) -> QueueClient:
    """The queue a route or service enqueues jobs on (task 6.1); tests override it with `FakeQueue`."""
    queue: QueueClient = request.app.state.queue
    return queue


def get_tracer(request: Request) -> ChatTracer:
    """The tracer of the chat (RAG-5.5): Langfuse or nothing; tests override it with `FakeTracer`."""
    tracer: ChatTracer = request.app.state.tracer
    return tracer


def get_health_service(
    request: Request, settings: Annotated[Settings, Depends(app_settings)]
) -> HealthService:
    """The `HealthService` with one probe per dependency; it takes the engine, not a session (ADR-110)."""
    return HealthService(build_probes(request.app.state.engine, settings))


def get_retrieval_service(
    request: Request, settings: Annotated[Settings, Depends(app_settings)]
) -> RetrievalService:
    """The `RetrievalService` over the app's embeddings (RAG-4.2, ADR-117).

    It takes the session factory, not a request session: the chat streams for as long as the model generates, and a
    request session stays open until the stream ends. So this provider does not depend on `get_session` either.
    """
    factory = request.app.state.session_factory
    if factory is None:
        raise RuntimeError("DATABASE_URL is not set, so there is nothing to search")
    return RetrievalService.from_settings(
        settings,
        factory,
        request.app.state.embeddings,
        # Built once at startup (app/main.py), never per request: it owns a connection pool.
        request.app.state.reranker,
        # Built once at startup (app/main.py), None while RETRIEVAL_MULTI_QUERY is off.
        query_expander=request.app.state.query_expander,
        # Built once at startup (app/main.py), None while RETRIEVAL_HYDE is off.
        passage_generator=request.app.state.hypothetical_passage,
        # Built once at startup (app/main.py), None while RETRIEVAL_SELF_QUERY is off.
        section_extractor=request.app.state.section_extractor,
        # Built once at startup (app/main.py), None while RETRIEVAL_GRAPH is off.
        graph_rag=request.app.state.graph_rag,
    )


async def get_turn_trace(
    tracer: Annotated[ChatTracer, Depends(get_tracer)],
) -> AsyncIterator[TurnTrace]:
    """The trace of this request, ended on every path: its exit runs after the last byte of the stream (RAG-5.5)."""
    turn = TurnTrace(tracer)
    try:
        yield turn
    except Exception:
        turn.outcome = "error"
        raise
    finally:
        turn.end()


def get_chat_service(
    request: Request,
    settings: Annotated[Settings, Depends(app_settings)],
    retrieval: Annotated[RetrievalService, Depends(get_retrieval_service)],
) -> ChatService:
    """The `ChatService` over the app's chat model and the retrieval service (RAG-4.2, ADR-117)."""
    return ChatService(
        retrieval,
        request.app.state.chat_model,
        settings.retrieval_top_k,
        settings.retrieval_max_distance,
        # Built once at startup (app/main.py); it has no model while `CHAT_QUERY_REWRITE` is off.
        request.app.state.query_rewriter,
        PromptBudget.from_settings(settings),
    )


def get_chunk_grader(request: Request) -> ChunkGrading:
    """The chunk grader, built once at startup (app/main.py); it has no model while `CHAT_CORRECTIVE` is off (RAG-6.10, ADR-148)."""
    grader: ChunkGrading = request.app.state.chunk_grader
    return grader


def get_query_reformulator(request: Request) -> QueryReformulating:
    """The query reformulator, built once at startup; idle while `CHAT_CORRECTIVE` is off (RAG-6.10, ADR-148)."""
    reformulator: QueryReformulating = request.app.state.query_reformulator
    return reformulator


def get_memory_recall(
    request: Request, settings: Annotated[Settings, Depends(app_settings)]
) -> MemoryRecalling | None:
    """The recall of a user's long-term memories over the store built in the lifespan (RAG-6.13, ADR-151).

    `None` while `CHAT_QUERY_REWRITE` is off: only the rewrite reads a memory, so a turn would embed its question and read the store for nothing,
    and a store that is down would be a 503 for a turn that never needed it.
    """
    if not settings.chat_query_rewrite:
        return None
    return MemoryRecall(
        request.app.state.memory_store,
        settings.memory_recall_limit,
        settings.memory_text_limit,
    )


def get_memory_manager(
    request: Request, settings: Annotated[Settings, Depends(app_settings)]
) -> MemoryManager:
    """The reader and deleter of a user's memories over the store built in the lifespan (RAG-6.13, ADR-151)."""
    return MemoryManager(
        request.app.state.memory_store,
        settings.memory_max_per_user,
        settings.memory_text_limit,
    )


def get_turn_graph(request: Request) -> Conversation:
    """The compiled conversation graph over the chat turn graph, built once in the lifespan with the checkpointer; it holds no collaborator (ADR-148, ADR-150)."""
    graph: Conversation = request.app.state.turn_graph
    return graph


def get_summarizer(request: Request) -> ThreadSummarizer | None:
    """What moves a chat's oldest turns into its summary after a turn, or `None` while the rewrite is off (RAG-6.12)."""
    summarizer: ThreadSummarizer | None = request.app.state.summarizer
    return summarizer


def get_summary_tasks(request: Request) -> SummaryTasks:
    """The background summary tasks of this process; the lifespan ends them before the checkpoint pool closes."""
    tasks: SummaryTasks = request.app.state.summary_tasks
    return tasks


def get_turn_publisher(request: Request) -> TurnPublisher:
    """The sender of finished-turn events, built once at startup; it opens no connection until the first send (RAG-6.13)."""
    publisher: TurnPublisher = request.app.state.turn_publisher
    return publisher


def get_turn_tasks(request: Request) -> SummaryTasks:
    """The background sends of turn events, ended at shutdown before the bus is closed (RAG-6.13)."""
    tasks: SummaryTasks = request.app.state.turn_tasks
    return tasks


def get_thread_locks(request: Request) -> ThreadLocks:
    """The per-chat locks of this process (RAG-6.12): two turns of one chat never run at once."""
    locks: ThreadLocks = request.app.state.thread_locks
    return locks


def get_chat_history_service(request: Request) -> ChatHistoryService:
    """The `ChatHistoryService` (RAG-4.4). It takes the session factory, as `get_retrieval_service` does and why."""
    factory = request.app.state.session_factory
    if factory is None:
        raise RuntimeError("DATABASE_URL is not set, so there is no chat history")
    return ChatHistoryService(factory)


def get_chat_history_turns_service(request: Request) -> ChatHistoryTurnsService:
    """The `ChatHistoryTurnsService` (RAG-6.12): it stores a turn and reads turns back; built as `get_chat_history_service` is."""
    factory = request.app.state.session_factory
    if factory is None:
        raise RuntimeError("DATABASE_URL is not set, so there is no chat history")
    return ChatHistoryTurnsService(factory)


def get_account_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AccountService:
    """The `AccountService` on the request's session (ADR-0025)."""
    return AccountService(session)


def get_account_role_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AccountRoleService:
    """The `AccountRoleService` on the request's session (ADR-0025)."""
    return AccountRoleService(session)


def get_file_assert_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> FileAssertService:
    """The `FileAssertService` on the request's session, with the upload limits of the app's settings (ADR-0025)."""
    return FileAssertService(session, settings)


def get_files_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    file_assert: Annotated[FileAssertService, Depends(get_file_assert_service)],
) -> FilesService:
    """The `FilesService`; its `FileAssertService` is a provider too, so a test may replace either (ADR-0025)."""
    return FilesService(session, file_assert)


def get_document_upload_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> DocumentUploadService:
    """The admin upload's service on the request's session, with the size limit of the app's settings (RAG-7.1)."""
    return DocumentUploadService(session, settings.document_upload_max_size)


def get_document_publisher(request: Request) -> DocumentPublisher:
    """The sender of `document.added` events, built once at startup; it opens no connection until the first send (RAG-7.1)."""
    document_publisher: DocumentPublisher = request.app.state.document_publisher
    return document_publisher


def get_account_profile_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    file_assert: Annotated[FileAssertService, Depends(get_file_assert_service)],
) -> AccountProfileService:
    """The `AccountProfileService`; its `FileAssertService` is a provider too, so a test may replace either (ADR-0025)."""
    return AccountProfileService(session, file_assert)


def get_password_auth_service(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> PasswordAuthService:
    """The `PasswordAuthService` on the request's session (ADR-0025)."""
    return PasswordAuthService(session)


def get_token_service(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> TokenService:
    """The `TokenService` on the request's session, with the app's token secrets and lifetimes (ADR-0025)."""
    return TokenService(session, settings)


async def current_account(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> TokenClaims:
    """The account named by a valid access token in `Authorization: Bearer`; otherwise 401 UNAUTHORIZED."""
    # An HTTPException, not UnauthorizedError: its handler keeps the headers, and a 401
    # must say which scheme to use (RFC 9110).
    challenge = {"WWW-Authenticate": "Bearer"}
    if credentials is None:
        raise HTTPException(status_code=401, headers=challenge)
    try:
        return verify_token(settings, credentials.credentials, TokenType.ACCESS)
    except UnauthorizedError:
        raise HTTPException(status_code=401, headers=challenge) from None


async def live_account(
    claims: Annotated[TokenClaims, Depends(current_account)],
    history: Annotated[ChatHistoryService, Depends(get_chat_history_service)],
) -> TokenClaims:
    """`current_account`, refusing a deleted account too: the same 401 with its Bearer challenge, as `GET /account`."""
    if not await history.is_live_account(claims.account_id):
        raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})
    return claims


async def refresh_account(
    token: Annotated[str | None, Depends(_refresh_header)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> TokenClaims:
    """The account named by a valid refresh token in `x-refresh-token`; otherwise 401 UNAUTHORIZED.

    The token is verified (signature, expiry, type) and nothing more: the comparison with the stored hash is `TokenService.rotate` (task 7.4).
    """
    if not token:
        raise UnauthorizedError
    return verify_token(settings, token, TokenType.REFRESH)


@dataclass(frozen=True)
class RefreshCredentials:
    account_id: str
    # repr=False: a dataclass repr lands in logs and tracebacks, and a token must not (rules D8, P4).
    token: str = field(repr=False)


async def refresh_credentials(
    claims: Annotated[TokenClaims, Depends(refresh_account)],
    token: Annotated[str | None, Depends(_refresh_header)],
) -> RefreshCredentials:
    """The account of a valid refresh token together with the token itself, for the route that compares it with the stored hash.

    It builds on `refresh_account`, so it never accepts what that rejects; the header is read again only to hand the raw value on.
    """
    if not token:
        # `refresh_account` has already rejected a missing token; this keeps the type honest and fails closed.
        raise UnauthorizedError
    return RefreshCredentials(claims.account_id, token)


def require_roles(
    *roles: AccountRoleType,
) -> Callable[..., Awaitable[TokenClaims]]:
    """A dependency that admits an account holding at least one of `roles`; 401 without a valid token, else 403 FORBIDDEN.

    Use it as `Depends(require_roles(AccountRoleType.ADMIN))`. It returns the caller's claims, so a route
    that needs the id does not also depend on `current_account`.
    """
    if not roles:
        # Fail closed. The Node guard logged "no roles" and let the request through.
        raise ValueError("require_roles needs at least one role")
    allowed = frozenset(roles)

    async def guard(
        # Listed before the session so that an unauthenticated request is a 401 even with no database.
        claims: Annotated[TokenClaims, Depends(current_account)],
        role_service: Annotated[AccountRoleService, Depends(get_account_role_service)],
    ) -> TokenClaims:
        held = await role_service.get_account_roles(claims.account_id)
        if allowed.isdisjoint(held):
            raise ForbiddenError
        return claims

    return guard


def get_trace_observer(
    # "request", not "function": the trace must stay open while the answer streams.
    traced: Annotated[TurnTrace, Depends(get_turn_trace, scope="request")],
    service: Annotated[ChatService, Depends(get_chat_service)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> TraceObserver:
    """What reports the steps of the turn graph to the trace (RAG-6.10, ADR-148)."""
    return TraceObserver(traced, service, settings.ollama_llm_model)
