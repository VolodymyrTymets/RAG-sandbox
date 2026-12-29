"""`python -m app.cli --consume-turns` (RAG-6.13, ADR-151): the exit status, what it prints, and the refusals before it reads an event."""

import pytest
from utils.events import FakeEventConsumer, FakeEventPublisher
from utils.memory_recall import FakeMemoryRecall
from utils.memory_store import new_store
from utils.tracing import FakeTracer

from app.cli import consume_turns, main
from app.cli.consume_turns import run_turn_consumer
from app.config import Settings
from app.core.events import ConsumedEvent
from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.long_term_memory.memory_extractor import (
    MemoryExtractionUnavailable,
    MemoryOp,
    MemoryPlan,
)
from app.services.chat.long_term_memory.memory_writer import MemoryWriter

TURN = StoredTurn("I use NestJS 11. How do I add a guard?", "Use @UseGuards().")


def event_of(offset: int = 0) -> ConsumedEvent:
    value = ChatTurnCompleted(account_id="acct", session_id="chat", seq=2)
    return ConsumedEvent(
        "chat.turn.completed", 0, offset, b"chat", value.model_dump_json().encode()
    )


class Turns:
    async def read_turn(
        self, account_id: str, session_id: str, seq: int
    ) -> StoredTurn | None:
        return TURN


class Extractor:
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error

    async def extract(self, question: str, answer: str, existing: object) -> MemoryPlan:
        if self._error is not None:
            raise self._error
        return MemoryPlan(ops=[MemoryOp(action="add", text="The user uses NestJS 11.")])


async def run(
    fake: FakeEventConsumer, extractor: Extractor, tracer: FakeTracer | None = None
) -> int:
    return await run_turn_consumer(
        fake,
        Turns(),
        FakeMemoryRecall(),
        extractor,
        MemoryWriter(new_store(), 100, 300),
        fake.stop,
        0,
        tracer,
    )


async def test_it_prints_what_it_consumed_and_exits_zero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeEventConsumer([event_of()])

    status = await run(fake, Extractor())

    assert (status, capsys.readouterr().out, fake.closed) == (
        0,
        "consumed 1 events, 1 memory operations, 0 skipped\n",
        True,
    )


async def test_a_model_that_is_down_is_one_line_naming_the_class_and_the_event_is_not_committed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeEventConsumer([event_of()])

    status = await run(fake, Extractor(MemoryExtractionUnavailable("ConnectError")))

    captured = capsys.readouterr()
    assert (status, captured.err, fake.commits, fake.closed) == (
        1,
        "MemoryExtractionUnavailable: ConnectError\n",
        [],
        True,
    )


async def test_a_broker_that_goes_away_is_exit_one_with_one_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeEventConsumer([event_of(0), event_of(1)], fail_after=1)

    status = await run(fake, Extractor())

    captured = capsys.readouterr()
    assert (status, captured.err.count("\n"), len(fake.commits)) == (1, 1, 1)


@pytest.mark.parametrize(
    ("variables", "named"),
    [
        ({"LANGSMITH_TRACING": "true"}, "LANGSMITH_TRACING"),
        ({"DATABASE_URL": ""}, "DATABASE_URL"),
    ],
    ids=["cloud tracing on", "no database"],
)
def test_it_refuses_to_start_before_it_reads_an_event(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variables: dict[str, str],
    named: str,
) -> None:
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(consume_turns, "configure_logging", lambda _level: None)
    bus = FakeEventPublisher()
    built: list[FakeEventConsumer] = []

    def factory(_settings: Settings) -> FakeEventConsumer:
        built.append(FakeEventConsumer())
        return built[-1]

    status = consume_turns.consume_turns(Settings(), factory, lambda _settings: bus)

    captured = capsys.readouterr()
    assert (status, built, captured.err.count("\n")) == (1, [], 1)
    assert named in captured.err


@pytest.mark.parametrize(
    "argv",
    [
        ["--consume-turns", "--check"],
        ["--consume-turns", "--consume-documents"],
    ],
    ids=["check with consume-turns", "two consumers"],
)
def test_a_wrong_combination_is_a_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)

    assert raised.value.code == 2


async def test_the_tracer_it_is_given_traces_each_turn() -> None:
    tracer = FakeTracer()

    await run(FakeEventConsumer([event_of()]), Extractor(), tracer)

    assert [trace.outcome for trace in tracer.memory_traces] == ["ok"]
