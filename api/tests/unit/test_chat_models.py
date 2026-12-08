"""The shape of the chat tables as the models declare it (RAG-2.3). No database."""

import re
from typing import cast

import pytest
from sqlalchemy import CheckConstraint, Identity, Index, Table, Text

from app.core.db import Base
from app.models import ChatMessage, ChatMessageRole, ChatMessageSource, ChatSession

SNAKE_CASE = re.compile(r"^[a-z][a-z0-9_]*$")
MODELS = [ChatSession, ChatMessage, ChatMessageSource]
IDS = ["chat_sessions", "chat_messages", "chat_message_sources"]


def table_of(model: type[Base]) -> Table:
    return cast(Table, model.__table__)


def index_named(table: Table, name: str) -> Index:
    (found,) = [index for index in table.indexes if index.name == name]
    return found


@pytest.mark.parametrize("model", MODELS, ids=IDS)
def test_table_and_column_names_are_snake_case(model: type[Base]) -> None:
    table = table_of(model)

    names = [table.name, *(column.name for column in table.columns)]

    assert [name for name in names if not SNAKE_CASE.match(name)] == []


@pytest.mark.parametrize("model", MODELS, ids=IDS)
def test_every_table_is_soft_deleted(model: type[Base]) -> None:
    column = table_of(model).c["deleted"]

    assert column.nullable is False


def test_the_tables_are_named_for_the_chat_domain() -> None:
    assert [table_of(model).name for model in MODELS] == IDS


def test_the_foreign_keys_restrict_deletion_like_the_rest_of_the_schema() -> None:
    keys = {
        str(key.name): (
            [element.target_fullname for element in key.elements],
            key.ondelete,
            key.onupdate,
        )
        for model in MODELS
        for key in table_of(model).foreign_key_constraints
    }

    assert keys == {
        "chat_sessions_account_id_fkey": (["Account.id"], "RESTRICT", "CASCADE"),
        "chat_messages_session_id_fkey": (
            ["chat_sessions.id"],
            "RESTRICT",
            "CASCADE",
        ),
        "chat_message_sources_message_id_fkey": (
            ["chat_messages.id"],
            "RESTRICT",
            "CASCADE",
        ),
        "chat_message_sources_chunk_id_fkey": (["chunks.id"], "RESTRICT", "CASCADE"),
    }


def test_a_message_is_ordered_by_a_database_identity_column() -> None:
    column = table_of(ChatMessage).c["seq"]

    assert isinstance(column.identity, Identity)
    assert column.identity.always is True
    assert column.nullable is False


def test_the_messages_of_a_session_are_read_in_seq_order() -> None:
    assert [order.name for order in ChatSession.messages.property.order_by] == ["seq"]


def test_sources_are_read_in_rank_order() -> None:
    assert [order.name for order in ChatMessage.sources.property.order_by] == ["rank"]


def test_the_role_is_plain_text_behind_one_named_check() -> None:
    table = table_of(ChatMessage)
    (check,) = [c for c in table.constraints if isinstance(c, CheckConstraint)]

    assert isinstance(table.c["role"].type, Text)
    assert check.name == "chat_messages_role_check"
    assert str(check.sqltext) == "role IN ('user', 'assistant')"


def test_the_stored_roles_are_a_question_and_an_answer_and_never_system() -> None:
    assert list(ChatMessageRole) == ["user", "assistant"]


@pytest.mark.parametrize(
    ("model", "name", "columns", "unique"),
    [
        (ChatSession, "chat_sessions_account_id_idx", ["account_id"], False),
        (
            ChatMessage,
            "chat_messages_session_id_seq_idx",
            ["session_id", "seq"],
            False,
        ),
        (
            ChatMessageSource,
            "chat_message_sources_message_id_chunk_id_key",
            ["message_id", "chunk_id"],
            True,
        ),
        (
            ChatMessageSource,
            "chat_message_sources_message_id_rank_key",
            ["message_id", "rank"],
            True,
        ),
        (ChatMessageSource, "chat_message_sources_chunk_id_idx", ["chunk_id"], False),
    ],
    ids=[
        "session-account",
        "message-order",
        "source-once",
        "rank-once",
        "source-by-chunk",
    ],
)
def test_the_indexes_are_declared(
    model: type[Base], name: str, columns: list[str], unique: bool
) -> None:
    index = index_named(table_of(model), name)

    assert [column.name for column in index.columns] == columns
    assert index.unique is unique
