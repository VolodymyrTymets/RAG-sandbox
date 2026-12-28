"""`MemoryWriter` over an in-memory store: derived keys, a second delivery, a key the user deleted, the limits. Task: RAG-6.13 (ADR-151)."""

from collections.abc import Mapping
from typing import Any, Literal

import httpx
import psycopg
import pytest
from langgraph.store.base import NOT_PROVIDED, BaseStore, NotProvided
from langgraph.store.memory import InMemoryStore
from ollama import ResponseError
from utils.memory_store import FailingStore, new_store

from app.core.memory_store import MEMORY_NAMESPACE, MemoryStoreUnavailableError
from app.services.chat.long_term_memory.memory_extractor import MemoryOp, MemoryPlan
from app.services.chat.long_term_memory.memory_writer import MemoryWriter

ME = "acct-me"
OTHER = "acct-other"
CHAT = "chat-1"


class DataErrorStore(InMemoryStore):
    """A store whose `aput` refuses one text as Postgres does a value it cannot hold."""

    def __init__(self, refused: str) -> None:
        super().__init__()
        self._refused = refused

    async def aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: Mapping[str, Any],
        index: Literal[False] | list[str] | None = None,
        *,
        ttl: float | None | NotProvided = NOT_PROVIDED,
    ) -> None:
        if value.get("text") == self._refused:
            raise psycopg.errors.DataError("invalid value")
        await super().aput(namespace, key, value, index, ttl=ttl)


def add(text: str) -> MemoryOp:
    return MemoryOp(action="add", text=text)


def plan_of(*ops: MemoryOp) -> MemoryPlan:
    return MemoryPlan(ops=list(ops))


def writer_over(store: BaseStore, cap: int = 100, limit: int = 300) -> MemoryWriter:
    return MemoryWriter(store, cap, limit)


async def texts_of(store: BaseStore, account: str) -> list[str]:
    found = await store.asearch((MEMORY_NAMESPACE, account), limit=500)
    return sorted(item.value["text"] for item in found)


async def test_an_add_is_stored_under_the_key_derived_from_the_turn() -> None:
    store = new_store()

    summary = await writer_over(store).apply(
        ME, CHAT, 2, plan_of(add("The user likes Jest."))
    )

    key = MemoryWriter.add_key(CHAT, 2, "The user likes Jest.")
    item = await store.aget((MEMORY_NAMESPACE, ME), key)
    assert (summary.added, item.value if item else None) == (
        1,
        {"text": "The user likes Jest."},
    )


async def test_the_same_plan_applied_twice_adds_one_memory() -> None:
    store = new_store()
    plan = plan_of(add("The user likes Jest."), add("The user uses Prisma."))
    writer = writer_over(store)

    first = await writer.apply(ME, CHAT, 2, plan)
    second = await writer.apply(ME, CHAT, 2, plan)

    assert (first.added, second.added) == (2, 0)
    assert await texts_of(store, ME) == [
        "The user likes Jest.",
        "The user uses Prisma.",
    ]


async def test_two_turns_or_two_facts_never_derive_the_same_key() -> None:
    keys = {
        MemoryWriter.add_key(chat, seq, text)
        for chat in ("c1", "c2")
        for seq in (2, 4)
        for text in ("The user likes Jest.", "The user uses Prisma.")
    }

    assert len(keys) == 8


async def test_a_memory_the_user_deleted_meanwhile_is_not_brought_back_by_an_update() -> (
    None
):
    store = new_store()
    namespace = (MEMORY_NAMESPACE, ME)
    await store.aput(namespace, "k1", {"text": "The user uses Prisma."})
    await store.adelete(namespace, "k1")

    summary = await writer_over(store).apply(
        ME,
        CHAT,
        2,
        plan_of(MemoryOp(action="update", key="k1", text="The user uses Drizzle.")),
    )

    assert (summary.updated, summary.dropped, await texts_of(store, ME)) == (0, 1, [])


async def test_an_update_replaces_the_text_and_a_delete_removes_the_memory() -> None:
    store = new_store()
    namespace = (MEMORY_NAMESPACE, ME)
    await store.aput(namespace, "k1", {"text": "The user uses Prisma."})
    await store.aput(namespace, "k2", {"text": "The user uses MongoDB."})

    summary = await writer_over(store).apply(
        ME,
        CHAT,
        2,
        plan_of(
            MemoryOp(action="update", key="k1", text="The user uses Drizzle."),
            MemoryOp(action="delete", key="k2"),
        ),
    )

    assert (summary.updated, summary.deleted) == (1, 1)
    assert await texts_of(store, ME) == ["The user uses Drizzle."]


async def test_a_key_that_is_not_the_accounts_is_dropped_whoever_holds_it() -> None:
    store = new_store()
    await store.aput(
        (MEMORY_NAMESPACE, OTHER), "theirs", {"text": "The user uses Redis."}
    )

    summary = await writer_over(store).apply(
        ME,
        CHAT,
        2,
        plan_of(
            MemoryOp(action="delete", key="theirs"),
            MemoryOp(action="update", key="theirs", text="The user uses nothing."),
        ),
    )

    assert summary.dropped == 2
    assert await texts_of(store, OTHER) == ["The user uses Redis."]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("x" * 301, id="over the limit"),
        pytest.param("", id="empty"),
        pytest.param("   \n ", id="blank"),
        pytest.param("The user likes\x00Jest.", id="a NUL byte"),
    ],
)
async def test_a_text_that_breaks_the_rules_is_refused_and_not_cut(text: str) -> None:
    store = new_store()

    summary = await writer_over(store).apply(ME, CHAT, 2, plan_of(add(text)))

    assert (summary.dropped, await texts_of(store, ME)) == (1, [])


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "The user's email is jane.doe@example.com.", id="an email address"
        ),
        pytest.param(
            "The user can be called on +380 44 123 45 67.", id="a phone number"
        ),
        pytest.param(
            "The user's key is sk-live-abcdef123456.", id="a key with a known prefix"
        ),
        pytest.param(
            "The user's token is Zm9vYmFyMTIzNDU2Nzg5MGFiY2RlZg.",
            id="a long mixed token",
        ),
        pytest.param("The user's password is hunter2.", id="a password"),
    ],
)
async def test_a_text_that_looks_like_contact_details_or_a_secret_is_refused(
    text: str,
) -> None:
    store = new_store()

    summary = await writer_over(store).apply(ME, CHAT, 2, plan_of(add(text)))

    assert (summary.dropped, await texts_of(store, ME)) == (1, [])


@pytest.mark.parametrize(
    "text",
    [
        "The user uses NestJS 11 with Prisma 6.",
        "The user prefers answers under 100 words.",
        "The user works on the UserAuthenticationServiceFactory.",
        "The user's team has 12 people.",
    ],
)
async def test_an_ordinary_fact_with_numbers_or_long_names_is_kept(text: str) -> None:
    store = new_store()

    summary = await writer_over(store).apply(ME, CHAT, 2, plan_of(add(text)))

    assert (summary.added, await texts_of(store, ME)) == (1, [text])


async def test_a_shorter_plan_on_redelivery_still_adds_the_fact_that_was_not_written() -> (
    None
):
    # The first delivery wrote Prisma and the store failed before Jest; the second is planned from what is stored, so it holds Jest alone.
    store = new_store()
    writer = writer_over(store)
    await writer.apply(ME, CHAT, 2, plan_of(add("The user uses Prisma.")))

    second = await writer.apply(ME, CHAT, 2, plan_of(add("The user likes Jest.")))

    assert second.added == 1
    assert await texts_of(store, ME) == [
        "The user likes Jest.",
        "The user uses Prisma.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "The user started the project on 2026-12-28.",
        "The user's server is at 192.168.10.12.",
        "The user likes skateboarding and ghostwriter plots.",
        "The user keeps guards in src/modules/oauth2-provider/guards.",
        "The user decided the refresh token is kept in a cookie.",
        "The user wants answers in 3 steps.",
    ],
)
async def test_an_ordinary_fact_that_resembles_a_secret_is_kept(text: str) -> None:
    store = new_store()

    summary = await writer_over(store).apply(ME, CHAT, 2, plan_of(add(text)))

    assert (summary.added, await texts_of(store, ME)) == (1, [text])


@pytest.mark.parametrize(
    "text",
    [
        "The user's database password for staging is hunter2.",
        "The user's password hunter2 is shared with the team.",
        "The user's api key = abc123def456.",
        "The user can be reached at 555-123-4567.",
    ],
)
async def test_a_password_or_number_stated_in_a_sentence_is_refused(text: str) -> None:
    store = new_store()

    summary = await writer_over(store).apply(ME, CHAT, 2, plan_of(add(text)))

    assert (summary.dropped, await texts_of(store, ME)) == (1, [])


async def test_a_text_postgres_refuses_is_dropped_and_the_rest_is_kept() -> None:
    store = DataErrorStore("The user likes bad.")

    summary = await writer_over(store).apply(
        ME, CHAT, 2, plan_of(add("The user likes bad."), add("The user likes Jest."))
    )

    assert (summary.added, summary.dropped) == (1, 1)
    assert await texts_of(store, ME) == ["The user likes Jest."]


async def test_an_embedding_model_that_answers_with_an_error_is_flagged_as_refusing() -> (
    None
):
    store = FailingStore(ResponseError("busy", 500))

    with pytest.raises(MemoryStoreUnavailableError) as raised:
        await writer_over(store).apply(
            ME, CHAT, 2, plan_of(add("The user likes Jest."))
        )

    assert (str(raised.value), raised.value.model_refused) == ("ResponseError", True)


async def test_a_store_that_is_unreachable_is_not_flagged_as_refusing() -> None:
    store = FailingStore(httpx.ConnectError("refused"))

    with pytest.raises(MemoryStoreUnavailableError) as raised:
        await writer_over(store).apply(
            ME, CHAT, 2, plan_of(add("The user likes Jest."))
        )

    assert raised.value.model_refused is False


async def test_a_text_on_several_lines_is_stored_as_one() -> None:
    store = new_store()

    await writer_over(store).apply(ME, CHAT, 2, plan_of(add("The user likes\n\nJest.")))

    assert await texts_of(store, ME) == ["The user likes Jest."]


async def test_an_add_beyond_the_cap_is_dropped_and_a_delete_makes_room() -> None:
    store = new_store()
    writer = writer_over(store, cap=2)
    await writer.apply(
        ME, CHAT, 2, plan_of(add("The user uses a."), add("The user uses b."))
    )

    full = await writer.apply(ME, CHAT, 4, plan_of(add("The user uses c.")))
    kept = await texts_of(store, ME)
    first_key = MemoryWriter.add_key(CHAT, 2, "The user uses a.")
    made_room = await writer.apply(
        ME,
        CHAT,
        6,
        plan_of(MemoryOp(action="delete", key=first_key), add("The user uses d.")),
    )

    assert (full.added, full.dropped, kept) == (
        0,
        1,
        ["The user uses a.", "The user uses b."],
    )
    assert (made_room.deleted, made_room.added) == (1, 1)


async def test_the_cap_of_one_account_does_not_count_anothers_memories() -> None:
    store = new_store()
    await store.aput((MEMORY_NAMESPACE, OTHER), "o", {"text": "The user uses a."})

    summary = await writer_over(store, cap=1).apply(
        ME, CHAT, 2, plan_of(add("The user uses b."))
    )

    assert summary.added == 1


async def test_a_store_that_does_not_answer_is_unavailable_with_the_class_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = FailingStore(httpx.ConnectError("10.0.0.1 refused the text"))

    with pytest.raises(MemoryStoreUnavailableError) as raised:
        await writer_over(store).apply(
            ME, CHAT, 2, plan_of(add("The user likes Jest."))
        )

    assert str(raised.value) == "ConnectError"
    assert "10.0.0.1" not in caplog.text
