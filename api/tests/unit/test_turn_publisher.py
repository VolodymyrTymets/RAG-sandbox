"""`TurnPublisher` and the event it sends: ids only, one topic made once, a bus that is down. Task: RAG-6.13 (ADR-151)."""

import logging

import pytest
from pydantic import ValidationError
from utils.events import FakeEventPublisher

from app.schemas.chat.turn_events import ChatTurnCompleted
from app.services.chat.turn_publisher import TurnPublisher

TOPIC = "chat.turn.completed"
EVENT = ChatTurnCompleted(account_id="acct-1", session_id="chat-1", seq=2)


async def test_the_event_goes_to_the_topic_keyed_by_chat() -> None:
    bus = FakeEventPublisher()

    await TurnPublisher(bus, TOPIC).publish(EVENT)

    assert [(e.topic, e.key, e.event) for e in bus.events] == [(TOPIC, "chat-1", EVENT)]


async def test_the_event_holds_ids_and_never_the_text_of_the_turn() -> None:
    assert set(EVENT.model_dump()) == {"account_id", "session_id", "seq"}


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"account_id": "", "session_id": "c", "seq": 2}, id="no account"),
        pytest.param({"account_id": "a", "session_id": "", "seq": 2}, id="no chat"),
        pytest.param(
            {"account_id": "a", "session_id": "c", "seq": 0}, id="a seq below 1"
        ),
        pytest.param(
            {"account_id": "a", "session_id": "c", "seq": 2, "question": "q"},
            id="a field the contract does not have",
        ),
    ],
)
def test_an_event_that_breaks_the_contract_is_refused(
    fields: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        ChatTurnCompleted.model_validate(fields)


async def test_the_topic_is_made_once_on_the_first_send() -> None:
    bus = FakeEventPublisher()
    sender = TurnPublisher(bus, TOPIC)

    await sender.publish(EVENT)
    await sender.publish(EVENT)

    assert (bus.topics, len(bus.events)) == ([TOPIC], 2)


async def test_nothing_touches_the_bus_until_the_first_send() -> None:
    bus = FakeEventPublisher()

    TurnPublisher(bus, TOPIC)

    assert (bus.topics, bus.events) == ([], [])


@pytest.mark.parametrize(
    "bus",
    [
        pytest.param(FakeEventPublisher(unreachable=True), id="a dead broker"),
        pytest.param(
            FakeEventPublisher(
                fail_after=0,
                rejection="Kafka refused the request: TopicAuthorizationFailedError",
            ),
            id="a broker that refuses",
        ),
    ],
)
async def test_a_bus_that_fails_is_logged_by_class_and_does_not_raise(
    bus: FakeEventPublisher, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)

    await TurnPublisher(bus, TOPIC).publish(EVENT)

    assert "the turn event was not sent: EventBus" in caplog.text
    assert "chat-1" not in caplog.text


async def test_a_topic_that_could_not_be_made_is_tried_again_at_the_next_send() -> None:
    bus = FakeEventPublisher(unreachable=True)
    sender = TurnPublisher(bus, TOPIC)
    await sender.publish(EVENT)

    bus.recover()
    await sender.publish(EVENT)

    assert (bus.topics, len(bus.events)) == ([TOPIC], 1)


async def test_closing_closes_the_bus() -> None:
    bus = FakeEventPublisher()

    await TurnPublisher(bus, TOPIC).close()

    assert bus.closed is True
