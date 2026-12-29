"""`python -m app.cli --consume-turns` (RAG-6.13, ADR-151): updates each user's long-term memories from the turns the chat has finished."""

import asyncio
import logging
import os
import signal
import sys
from collections.abc import Callable

from app.config import Settings
from app.core.checkpointer import create_checkpoint_pool
from app.core.db import create_engine, create_session_factory
from app.core.errors import ServiceUnavailableError
from app.core.events import (
    EventBusError,
    EventConsumer,
    EventPublisher,
    KafkaEventConsumer,
    KafkaEventPublisher,
)
from app.core.llm import CloudTracingError, forbid_cloud_tracing
from app.core.logging import configure_logging
from app.core.memory_store import MemoryStoreUnavailableError, open_memory_store
from app.core.tracing import ChatTracer, create_tracer
from app.services.chat.chat_history.chat_history_turns_service import (
    ChatHistoryTurnsService,
)
from app.services.chat.long_term_memory.memory_extractor import (
    MemoryExtracting,
    MemoryExtractionUnavailable,
    MemoryExtractor,
)
from app.services.chat.long_term_memory.memory_recall import (
    MemoryRecall,
    MemoryRecalling,
)
from app.services.chat.long_term_memory.memory_writer import MemoryWriter
from app.services.chat.long_term_memory.turn_consumer import (
    TurnConsumerService,
    TurnConsumerUnavailable,
    TurnReading,
)


class MissingDatabaseError(Exception):
    """The command reads the chat tables and writes the store, so it cannot run without a database."""


def kafka_consumer(settings: Settings) -> EventConsumer:
    return KafkaEventConsumer(
        settings,
        topic=settings.kafka_turn_completed_topic,
        group_id=settings.kafka_memory_group_id,
    )


async def run_turn_consumer(
    event_consumer: EventConsumer,
    turn_reader: TurnReading,
    memory_recall: MemoryRecalling,
    memory_extractor: MemoryExtracting,
    memory_writer: MemoryWriter,
    stop: asyncio.Event,
    poll_seconds: float,
    chat_tracer: ChatTracer | None = None,
) -> int:
    """Handle each `chat.turn.completed` event until `stop` is set. Returns the exit status; an error is one line naming its class."""
    service = TurnConsumerService(
        event_consumer,
        turn_reader,
        memory_recall,
        memory_extractor,
        memory_writer,
        poll_seconds=poll_seconds,
        chat_tracer=chat_tracer,
    )
    try:
        summary = await service.run(stop)
    except (
        EventBusError,
        MemoryExtractionUnavailable,
        MemoryStoreUnavailableError,
        TurnConsumerUnavailable,
    ) as error:
        # The class of a cause or the bus' own text: neither holds a question, an answer or a memory (D8).
        sys.stderr.write(f"{type(error).__name__}: {error}\n")
        return 1
    finally:
        await event_consumer.close()
    sys.stdout.write(
        f"consumed {summary.events} events, {summary.remembered} memory operations, {summary.skipped} skipped\n"
    )
    return 0


async def consume_until_stopped(
    settings: Settings, consumer_factory: Callable[[Settings], EventConsumer]
) -> int:
    """Build the collaborators and run until SIGTERM or SIGINT, which is what `docker compose stop` and Ctrl-C send."""
    engine = create_engine(settings)
    pool = create_checkpoint_pool(settings)
    if engine is None or pool is None:
        raise MissingDatabaseError("DATABASE_URL is not set")
    await pool.open(wait=False)
    store = open_memory_store(pool, settings)
    event_consumer = consumer_factory(settings)
    # A no-op unless LANGFUSE_* is set (ADR-132); its traces hold what the user said, as the chat's do.
    chat_tracer = create_tracer(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    try:
        return await run_turn_consumer(
            event_consumer,
            ChatHistoryTurnsService(create_session_factory(engine)),
            MemoryRecall(
                store, settings.memory_extract_context, settings.memory_text_limit
            ),
            MemoryExtractor.from_settings(settings),
            MemoryWriter(
                store, settings.memory_max_per_user, settings.memory_text_limit
            ),
            stop,
            settings.kafka_poll_seconds,
            chat_tracer,
        )
    except ServiceUnavailableError:
        # `MemoryRecall` reports a store that does not answer this way; the consumer maps it, so this is only a bug's net.
        sys.stderr.write("ServiceUnavailableError\n")
        return 1
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)
        await chat_tracer.close()
        await pool.close()
        await engine.dispose()


async def ensure_topic(
    settings: Settings, bus_factory: Callable[[Settings], EventPublisher]
) -> None:
    """The topic exists before the consumer subscribes: the chat makes it at its first send, which may come after this service starts."""
    bus = bus_factory(settings)
    try:
        await bus.ensure_topic(settings.kafka_turn_completed_topic)
    finally:
        await bus.close()


def consume_turns(
    settings: Settings,
    consumer_factory: Callable[[Settings], EventConsumer] = kafka_consumer,
    bus_factory: Callable[[Settings], EventPublisher] = KafkaEventPublisher,
) -> int:
    configure_logging(settings.log_level)
    # Same reason as in `consume_documents`: aiokafka logs every failed fetch with a traceback of its own.
    logging.getLogger("aiokafka").setLevel(logging.CRITICAL)
    try:
        # Before any LangChain client exists: this command hands the model every user's questions (rule P1).
        forbid_cloud_tracing(os.environ)
        asyncio.run(ensure_topic(settings, bus_factory))
        return asyncio.run(consume_until_stopped(settings, consumer_factory))
    except (CloudTracingError, MissingDatabaseError, EventBusError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
