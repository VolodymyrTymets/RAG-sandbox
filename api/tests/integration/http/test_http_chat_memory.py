"""POST /api/v1/chat/stream with the conversation memory: one thread per chat, one turn at a time, a store that fails. Task: RAG-6.12 (ADR-150).

The retriever, the chat model and the stored history are faked; the route, the conversation graph, the lock and the (in-memory) saver are the real ones.
The Postgres saver is exercised in `tests/integration/db/test_db_conversation_graph.py`.
"""

import asyncio
import json
import uuid

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel
from utils.chat import CHUNK, FakeHistory, FakeModel, FakeRetriever
from utils.client import running_client
from utils.events import FakeEventPublisher
from utils.jwt import ACCESS_KEY, REFRESH_KEY
from utils.memory_recall import FakeMemoryRecall, memory_of
from utils.query_rewriter import FakeQueryRewriter
from utils.server import serving

from app.config import Settings
from app.core.errors import ServiceUnavailableError
from app.core.events import EventPublisher
from app.core.security import TokenType, issue_token
from app.dependencies import (
    get_chat_history_service,
    get_chat_history_turns_service,
    get_chat_service,
    get_memory_recall,
    get_summarizer,
    get_turn_publisher,
)
from app.main import create_app
from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.chat import ChatService
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.turn_publisher import TurnPublisher
from app.services.retrievals.chunks import RetrievedChunk

PATH = "/api/v1/chat/stream"
ACCOUNT_ID = "33333333-3333-4333-8333-333333333333"
FIRST = {"question": "What is a guard?"}
Event = tuple[str, dict[str, object]]


def settings() -> Settings:
    return Settings(jwt_secret=ACCESS_KEY, jwt_refresh_token_secret=REFRESH_KEY)


def auth_header() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {issue_token(settings(), ACCOUNT_ID, TokenType.ACCESS)}"
    }


def make_app(
    retriever: FakeRetriever,
    model: FakeModel,
    history: FakeHistory,
    rewriter: FakeQueryRewriter | None = None,
    recall: FakeMemoryRecall | None = None,
) -> FastAPI:
    app = create_app(settings())
    if recall is not None:
        app.dependency_overrides[get_memory_recall] = lambda: recall
    app.dependency_overrides[get_chat_history_service] = lambda: history
    app.dependency_overrides[get_chat_history_turns_service] = lambda: history
    chat = ChatService(
        retriever, model, top_k=5, max_distance=0.55, query_rewriter=rewriter
    )
    app.dependency_overrides[get_chat_service] = lambda: chat
    return app


def parse_events(body: str) -> list[Event]:
    events: list[Event] = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


async def post(app: FastAPI, body: dict[str, str]) -> httpx.Response:
    async with running_client(app) as client:
        return await client.post(PATH, json=body, headers=auth_header())


class SignallingRetriever(FakeRetriever):
    """Sets `searched` at its first search, so a test waits for the turn to start instead of polling."""

    def __init__(self, chunks: list[RetrievedChunk]) -> None:
        super().__init__(chunks)
        self.searched = asyncio.Event()

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        found = await super().search(question, k)
        self.searched.set()
        return found


class FailingSaver(InMemorySaver):
    """A saver whose store goes down on a read (`on_read`) or on the write at the end of the turn (`on_write`)."""

    def __init__(self, *, on_read: bool = False, on_write: bool = False) -> None:
        super().__init__()
        self._on_read = on_read
        self._on_write = on_write

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        if self._on_read:
            raise psycopg.OperationalError("server at 10.0.0.1 refused")
        return await super().aget_tuple(config)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: dict[str, str | int | float],
    ) -> RunnableConfig:
        if self._on_write:
            raise psycopg.OperationalError("server at 10.0.0.1 refused")
        return await super().aput(config, checkpoint, metadata, new_versions)


async def test_a_new_chat_is_made_with_the_id_the_route_chose() -> None:
    history = FakeHistory()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history)

    await post(app, FIRST)

    (made,) = history.new_session_ids
    assert made is not None
    assert str(uuid.UUID(made)) == made


async def test_a_chat_that_exists_gets_no_new_id() -> None:
    history = FakeHistory(sessions=("chat-1",))
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history)

    await post(app, {**FIRST, "session_id": "chat-1"})

    assert history.new_session_ids == [None]


async def test_another_accounts_chat_is_a_404_before_any_search_or_lock() -> None:
    retriever = FakeRetriever([CHUNK])
    history = FakeHistory(sessions=())
    app = make_app(retriever, FakeModel(["a"]), history)

    response = await post(app, {**FIRST, "session_id": "theirs"})

    assert (response.status_code, retriever.calls, history.count_calls) == (
        404,
        [],
        [],
    )


async def test_the_second_turn_of_a_chat_is_rewritten_from_the_first() -> None:
    history = FakeHistory(sessions=("chat-1",))
    rewriter = FakeQueryRewriter("How do I apply a guard?")
    model = FakeModel(["a guard is a class"])
    app = make_app(FakeRetriever([CHUNK]), model, history, rewriter)

    async with running_client(app) as client:
        await client.post(
            PATH, json={**FIRST, "session_id": "chat-1"}, headers=auth_header()
        )
        await client.post(
            PATH,
            json={"question": "How do I apply it?", "session_id": "chat-1"},
            headers=auth_header(),
        )

    assert rewriter.calls[1] == (
        "How do I apply it?",
        [StoredTurn("What is a guard?", "a guard is a class")],
    )
    # P3: the earlier turn steers the search only; the prompt the model answers from holds neither the first question nor its answer.
    second_prompt = " ".join(str(message.content) for message in model.calls[1])
    assert "How do I apply it?" in second_prompt
    assert "What is a guard?" not in second_prompt
    assert "a guard is a class" not in second_prompt


async def test_two_overlapping_turns_of_one_chat_run_one_after_the_other() -> None:
    gate = asyncio.Event()
    retriever = SignallingRetriever([CHUNK])
    model = FakeModel(["first", "second"], gate=gate)
    history = FakeHistory(sessions=("chat-1",))
    app = make_app(retriever, model, history)
    body = {**FIRST, "session_id": "chat-1"}

    async with serving(app) as base_url, httpx.AsyncClient(base_url=base_url) as client:
        first = asyncio.create_task(client.post(PATH, json=body, headers=auth_header()))
        await asyncio.wait_for(retriever.searched.wait(), 5)
        second = asyncio.create_task(
            client.post(PATH, json=body, headers=auth_header())
        )
        # The second turn is queued on the chat's lock: both are counted there, so the check below is not a guess about timing.
        for _ in range(500):
            if app.state.thread_locks.waiting("chat-1") == 2:
                break
            await asyncio.sleep(0.01)
        assert app.state.thread_locks.waiting("chat-1") == 2
        searched_while_the_first_ran = len(retriever.calls)
        gate.set()
        responses = await asyncio.wait_for(asyncio.gather(first, second), 10)

    assert searched_while_the_first_ran == 1
    assert [r.status_code for r in responses] == [200, 200]
    assert len(retriever.calls) == 2
    assert len(history.turns) == 2


async def lock_is_free(app: FastAPI) -> None:
    """Waits, with a limit, until no turn holds or waits for a chat's lock: the server frees it after the client is gone."""
    for _ in range(500):
        if app.state.thread_locks.held() == 0:
            break
        await asyncio.sleep(0.01)
    assert app.state.thread_locks.held() == 0


async def test_a_client_that_leaves_mid_answer_frees_the_chat_for_its_next_turn() -> (
    None
):
    gate = asyncio.Event()  # holds the first answer after its first piece
    model = FakeModel(["first", "second"], gate=gate)
    history = FakeHistory(sessions=("chat-1",))
    app = make_app(FakeRetriever([CHUNK]), model, history)
    body = {**FIRST, "session_id": "chat-1"}

    async with (
        serving(app) as base_url,
        httpx.AsyncClient(base_url=base_url, timeout=5) as client,
    ):
        async with client.stream(
            "POST", PATH, json=body, headers=auth_header()
        ) as response:
            await anext(response.aiter_lines())
            assert app.state.thread_locks.held() == 1
        await lock_is_free(app)
        gate.set()
        again = await client.post(PATH, json=body, headers=auth_header())

    assert [name for name, _ in parse_events(again.text)][-1] == "done"
    assert len(history.turns) == 1


async def test_a_503_before_the_first_token_frees_the_chat_for_its_next_turn() -> None:
    retriever = FakeRetriever([CHUNK], error=ServiceUnavailableError())
    history = FakeHistory(sessions=("chat-1",))
    app = make_app(retriever, FakeModel(["a"]), history)
    body = {**FIRST, "session_id": "chat-1"}

    async with running_client(app) as client:
        failed = await client.post(PATH, json=body, headers=auth_header())
        await lock_is_free(app)
        retriever.error = None
        async with asyncio.timeout(5):
            again = await client.post(PATH, json=body, headers=auth_header())

    assert (failed.status_code, again.status_code) == (503, 200)
    assert len(history.turns) == 1


async def test_a_checkpoint_store_that_is_down_before_the_answer_is_a_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history = FakeHistory()
    model = FakeModel(["a"])
    app = make_app(FakeRetriever([CHUNK]), model, history)

    async def opened(_pool: object) -> BaseCheckpointSaver[str]:
        return FailingSaver(on_read=True)

    monkeypatch.setattr("app.main.open_checkpointer", opened)

    response = await post(app, FIRST)

    assert response.status_code == 503
    assert (model.calls, history.turns) == ([], [])
    assert "10.0.0.1" not in response.text


async def test_a_checkpoint_store_that_fails_after_the_answer_is_an_error_event_and_stores_no_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history = FakeHistory()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history)

    async def opened(_pool: object) -> BaseCheckpointSaver[str]:
        return FailingSaver(on_write=True)

    monkeypatch.setattr("app.main.open_checkpointer", opened)

    response = await post(app, FIRST)

    events = parse_events(response.text)
    assert [name for name, _ in events] == ["token", "error"]
    assert history.turns == []
    assert "10.0.0.1" not in response.text


class FakeSummarizer:
    """The summarizer as the route uses it: `run(thread_id)`. `gate` holds the run; `ended` is set when it finishes or is cancelled."""

    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.gate = gate
        self.threads: list[str] = []
        self.started = asyncio.Event()
        self.cancelled = False

    async def run(self, thread_id: str) -> None:
        self.threads.append(thread_id)
        self.started.set()
        try:
            if self.gate is not None:
                await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def with_summarizer(app: FastAPI, summarizer: FakeSummarizer | None) -> FastAPI:
    app.dependency_overrides[get_summarizer] = lambda: summarizer
    return app


async def test_a_summary_is_started_for_the_chat_after_the_turn_is_stored() -> None:
    history = FakeHistory(sessions=("chat-1",))
    summarizer = FakeSummarizer()
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history), summarizer
    )

    async with running_client(app) as client:
        response = await client.post(
            PATH, json={**FIRST, "session_id": "chat-1"}, headers=auth_header()
        )
        await app.state.summary_tasks.idle()

    assert [name for name, _ in parse_events(response.text)][-1] == "done"
    assert summarizer.threads == ["chat-1"]
    assert len(history.turns) == 1


async def test_a_new_chat_is_summarised_under_the_id_the_route_made() -> None:
    history = FakeHistory()
    summarizer = FakeSummarizer()
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history), summarizer
    )

    await post(app, FIRST)

    assert summarizer.threads == history.new_session_ids


async def test_done_does_not_wait_for_the_summary() -> None:
    gate = asyncio.Event()  # never set during the request: the summary is slow
    summarizer = FakeSummarizer(gate)
    history = FakeHistory()
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history), summarizer
    )

    async with running_client(app) as client:
        response = await asyncio.wait_for(
            client.post(PATH, json=FIRST, headers=auth_header()), 5
        )
        await asyncio.wait_for(summarizer.started.wait(), 5)
        still_running = not summarizer.cancelled

    assert [name for name, _ in parse_events(response.text)][-1] == "done"
    assert still_running


async def test_shutdown_ends_a_summary_that_is_still_running() -> None:
    summarizer = FakeSummarizer(asyncio.Event())
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), FakeHistory()), summarizer
    )

    async with running_client(app) as client:
        await client.post(PATH, json=FIRST, headers=auth_header())
        await asyncio.wait_for(summarizer.started.wait(), 5)

    assert summarizer.cancelled is True


async def test_no_summary_is_started_while_there_is_no_summarizer() -> None:
    history = FakeHistory()
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history), None
    )

    async with running_client(app) as client:
        await client.post(PATH, json=FIRST, headers=auth_header())
        await app.state.summary_tasks.idle()

    assert len(history.turns) == 1


async def test_a_turn_that_is_not_stored_starts_no_summary() -> None:
    summarizer = FakeSummarizer()
    history = FakeHistory(error=ServiceUnavailableError())
    app = with_summarizer(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history), summarizer
    )

    async with running_client(app) as client:
        response = await client.post(PATH, json=FIRST, headers=auth_header())
        await app.state.summary_tasks.idle()

    assert [name for name, _ in parse_events(response.text)][-1] == "error"
    assert summarizer.threads == []


async def test_the_answering_prompt_is_the_same_with_and_without_memories() -> None:
    # P3: a memory feeds the query rewrite only. The messages the answering model gets are compared whole.
    plain_model = FakeModel(["a"])
    await post(
        make_app(FakeRetriever([CHUNK]), plain_model, FakeHistory()),
        FIRST,
    )
    remembered_model = FakeModel(["a"])
    recall = FakeMemoryRecall([memory_of("The user works with Prisma.")])

    await post(
        make_app(
            FakeRetriever([CHUNK]),
            remembered_model,
            FakeHistory(),
            FakeQueryRewriter(),
            recall,
        ),
        FIRST,
    )

    assert remembered_model.calls == plain_model.calls
    assert "Prisma" not in repr(remembered_model.calls)


async def test_a_first_question_is_rewritten_when_the_user_has_memories() -> None:
    rewriter = FakeQueryRewriter("How do I use Prisma with NestJS?")
    retriever = FakeRetriever([CHUNK])
    recall = FakeMemoryRecall([memory_of("The user works with Prisma.")])
    app = make_app(retriever, FakeModel(["a"]), FakeHistory(), rewriter, recall)

    await post(app, {"question": "How do I connect to my database?"})

    assert (recall.calls, rewriter.memories, retriever.calls) == (
        [(ACCOUNT_ID, "How do I connect to my database?")],
        [["The user works with Prisma."]],
        [("How do I use Prisma with NestJS?", 5)],
    )


async def test_a_memory_store_that_is_down_is_a_503_and_no_stream_is_sent() -> None:
    app = make_app(
        FakeRetriever([CHUNK]),
        FakeModel(["a"]),
        FakeHistory(),
        recall=FakeMemoryRecall(down=True),
    )

    response = await post(app, FIRST)

    assert (response.status_code, "event:" in response.text) == (503, False)


def with_bus(app: FastAPI, bus: EventPublisher) -> None:
    """Replace the app's sender of turn events with one over `bus`."""
    sender = TurnPublisher(bus, "chat.turn.completed")
    app.dependency_overrides[get_turn_publisher] = lambda: sender


class BlockedBus:
    """A bus whose send never ends, as one on a broker that does not answer: it says when it started and when it was cut."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cut = False

    async def ensure_topic(self, topic: str) -> None:
        return None

    async def publish(self, topic: str, key: str, event: BaseModel) -> None:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cut = True
            raise

    async def close(self) -> None:
        return None


def done_of(events: list[Event]) -> dict[str, object]:
    return next(data for name, data in events if name == "done")


async def test_a_stored_turn_sends_one_event_with_ids_only() -> None:
    bus = FakeEventPublisher()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), FakeHistory())
    with_bus(app, bus)

    response = await post(app, FIRST)

    session_id = str(done_of(parse_events(response.text))["session_id"])
    (sent,) = bus.events
    assert (sent.topic, sent.key, sent.event) == (
        "chat.turn.completed",
        session_id,
        ChatTurnCompleted(account_id=ACCOUNT_ID, session_id=session_id, seq=2),
    )
    assert "guard" not in sent.event.model_dump_json()


async def test_a_turn_that_could_not_be_stored_sends_no_event() -> None:
    bus = FakeEventPublisher()
    history = FakeHistory(error=ServiceUnavailableError())
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), history)
    with_bus(app, bus)

    await post(app, FIRST)

    assert bus.events == []


async def test_a_turn_whose_model_failed_sends_no_event() -> None:
    bus = FakeEventPublisher()
    app = make_app(
        FakeRetriever([CHUNK]), FakeModel(["a"], error=OSError("down")), FakeHistory()
    )
    with_bus(app, bus)

    response = await post(app, FIRST)

    assert ([name for name, _ in parse_events(response.text)][-1], bus.events) == (
        "error",
        [],
    )


async def test_a_bus_that_is_down_changes_nothing_the_client_sees() -> None:
    plain = await post(
        make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), FakeHistory()), FIRST
    )
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), FakeHistory())
    with_bus(app, FakeEventPublisher(unreachable=True))

    response = await post(app, FIRST)

    assert response.status_code == 200
    assert [name for name, _ in parse_events(response.text)] == [
        name for name, _ in parse_events(plain.text)
    ]


async def test_done_arrives_while_the_send_is_blocked_and_shutdown_cuts_it() -> None:
    bus = BlockedBus()
    app = make_app(FakeRetriever([CHUNK]), FakeModel(["a"]), FakeHistory())
    with_bus(app, bus)

    # `post` returns after the lifespan has ended: it would never return if shutdown waited for the blocked send.
    response = await asyncio.wait_for(post(app, FIRST), 5)

    assert [name for name, _ in parse_events(response.text)][-1] == "done"
    assert (bus.started.is_set(), bus.cut) == (True, True)
