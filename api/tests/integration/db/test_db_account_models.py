"""The account models on a real Postgres (rule P8): the indexes and foreign keys the database holds, and a round trip.

The tables live in a throwaway schema made for each test, so a developer's own tables are never touched and
nothing is dropped except that schema.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import selectinload
from sqlalchemy.schema import CreateSchema, DropSchema

from app.config import Settings
from app.core.db import Base, create_engine, create_session_factory, utc_now
from app.models import (
    Account,
    AccountIdentity,
    AccountOnRole,
    AccountProfile,
    AccountRole,
    AccountRoleType,
)

OWN_SCHEMA_PREFIX = "rag_account_models_"
OWN_SCHEMAS = f"{OWN_SCHEMA_PREFIX}%"

# A value the seeded identity stores and the offending rows try to repeat.
FIRST_HASH = "first-password-hash"


@dataclass
class Database:
    engine: AsyncEngine  # every statement is translated into `schema`
    schema: str


@pytest.fixture
async def database(database_url: str) -> AsyncIterator[Database]:
    """The account tables and the enum type created in a schema of their own, dropped after the test."""
    base_engine = create_engine(Settings(database_url=database_url))
    assert base_engine is not None
    async with base_engine.connect() as connection:
        # A schema left by a crashed earlier run of this suite is its own leftover, not a
        # developer's table, so it must not make every later run fail.
        found_tables = (
            await connection.execute(
                text(
                    "select table_schema from information_schema.tables "
                    "where table_name like 'Account%' and table_schema not like :own"
                ),
                {"own": OWN_SCHEMAS},
            )
        ).all()
        found_types = (
            await connection.execute(
                text(
                    "select n.nspname from pg_type t join pg_namespace n on n.oid = t.typnamespace "
                    "where t.typname = 'AccountRoleType' and n.nspname not like :own"
                ),
                {"own": OWN_SCHEMAS},
            )
        ).all()
    if found_tables or found_types:
        # Not a skip and not a drop: these tests only ever remove what they created.
        pytest.fail(
            f"the test database already holds account objects {[*found_tables, *found_types]}; "
            "point TEST_DATABASE_URL at a scratch database (docs/RUNBOOK.md)",
            pytrace=False,
        )

    schema = f"{OWN_SCHEMA_PREFIX}{uuid.uuid4().hex[:8]}"
    async with base_engine.begin() as connection:
        # The chunks table has a `vector` column, and only the migrations create the extension: a fresh server
        # (CI) has none in this database (RAG-2.2).
        await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await connection.execute(CreateSchema(schema))
    engine = base_engine.execution_options(schema_translate_map={None: schema})
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield Database(engine=engine, schema=schema)
    finally:
        async with base_engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        await base_engine.dispose()


# index name -> the definition Postgres reports, with the schema prefix removed. The names, columns,
# uniqueness and order come from the Prisma migrations; the text is how pg_indexes spells them.
INDEX_DEFINITIONS = {
    "Account_pkey": 'CREATE UNIQUE INDEX "Account_pkey" ON "Account" USING btree (id)',
    "AccountRole_pkey": 'CREATE UNIQUE INDEX "AccountRole_pkey" ON "AccountRole" USING btree (id)',
    "AccountOnRole_pkey": 'CREATE UNIQUE INDEX "AccountOnRole_pkey" ON "AccountOnRole" USING btree ("roleId", "accountId")',
    "AccountIdentity_pkey": 'CREATE UNIQUE INDEX "AccountIdentity_pkey" ON "AccountIdentity" USING btree (id)',
    "AccountProfile_pkey": 'CREATE UNIQUE INDEX "AccountProfile_pkey" ON "AccountProfile" USING btree (id)',
    "Account_createdAt_idx": 'CREATE INDEX "Account_createdAt_idx" ON "Account" USING btree ("createdAt" DESC)',
    "AccountRole_type_key": 'CREATE UNIQUE INDEX "AccountRole_type_key" ON "AccountRole" USING btree (type)',
    "AccountRole_type_deleted_idx": 'CREATE INDEX "AccountRole_type_deleted_idx" ON "AccountRole" USING btree (type, deleted)',
    "AccountOnRole_deleted_idx": 'CREATE INDEX "AccountOnRole_deleted_idx" ON "AccountOnRole" USING btree (deleted)',
    "AccountIdentity_accountId_key": 'CREATE UNIQUE INDEX "AccountIdentity_accountId_key" ON "AccountIdentity" USING btree ("accountId")',
    "AccountIdentity_deleted_idx": 'CREATE INDEX "AccountIdentity_deleted_idx" ON "AccountIdentity" USING btree (deleted)',
    "AccountProfile_accountId_key": 'CREATE UNIQUE INDEX "AccountProfile_accountId_key" ON "AccountProfile" USING btree ("accountId")',
    "AccountProfile_email_key": 'CREATE UNIQUE INDEX "AccountProfile_email_key" ON "AccountProfile" USING btree (email)',
    "AccountProfile_deleted_idx": 'CREATE INDEX "AccountProfile_deleted_idx" ON "AccountProfile" USING btree (deleted)',
    # Task 2.3
    "File_pkey": 'CREATE UNIQUE INDEX "File_pkey" ON "File" USING btree (id)',
    "File_createdAt_mimeType_idx": 'CREATE INDEX "File_createdAt_mimeType_idx" ON "File" USING btree ("createdAt" DESC, "mimeType")',
    # Task 5.1: not a Prisma table (the seed runner's own), but it is on the same metadata.
    "SeedHistory_pkey": 'CREATE UNIQUE INDEX "SeedHistory_pkey" ON "SeedHistory" USING btree (id)',
    "SeedHistory_name_key": 'CREATE UNIQUE INDEX "SeedHistory_name_key" ON "SeedHistory" USING btree (name)',
    # RAG-2.2: documents and chunks, snake_case and not Prisma tables, on the same metadata.
    "documents_pkey": "CREATE UNIQUE INDEX documents_pkey ON documents USING btree (id)",
    "documents_source_path_key": "CREATE UNIQUE INDEX documents_source_path_key ON documents USING btree (source_path)",
    "chunks_pkey": "CREATE UNIQUE INDEX chunks_pkey ON chunks USING btree (id)",
    "chunks_document_id_idx": "CREATE INDEX chunks_document_id_idx ON chunks USING btree (document_id)",
    "chunks_parent_id_idx": "CREATE INDEX chunks_parent_id_idx ON chunks USING btree (parent_id)",
    "chunks_embedding_idx": "CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m='16', ef_construction='64')",
    # WHY: RAG-6.1 fourth revision. The keyword leg of the hybrid search reads this GIN index (ADR-134).
    "chunks_content_tsv_idx": "CREATE INDEX chunks_content_tsv_idx ON chunks USING gin (content_tsv)",
    # WHY: RAG-2.3 extends the closed set with the chat tables.
    "chat_sessions_pkey": "CREATE UNIQUE INDEX chat_sessions_pkey ON chat_sessions USING btree (id)",
    "chat_sessions_account_id_idx": "CREATE INDEX chat_sessions_account_id_idx ON chat_sessions USING btree (account_id)",
    "chat_messages_pkey": "CREATE UNIQUE INDEX chat_messages_pkey ON chat_messages USING btree (id)",
    "chat_messages_session_id_seq_idx": "CREATE INDEX chat_messages_session_id_seq_idx ON chat_messages USING btree (session_id, seq)",
    "chat_message_sources_pkey": "CREATE UNIQUE INDEX chat_message_sources_pkey ON chat_message_sources USING btree (id)",
    "chat_message_sources_message_id_chunk_id_key": "CREATE UNIQUE INDEX chat_message_sources_message_id_chunk_id_key ON chat_message_sources USING btree (message_id, chunk_id)",
    "chat_message_sources_message_id_rank_key": "CREATE UNIQUE INDEX chat_message_sources_message_id_rank_key ON chat_message_sources USING btree (message_id, rank)",
    "chat_message_sources_chunk_id_idx": "CREATE INDEX chat_message_sources_chunk_id_idx ON chat_message_sources USING btree (chunk_id)",
    # WHY: RAG-6.8 fifth revision.
    "chunk_children_pkey": "CREATE UNIQUE INDEX chunk_children_pkey ON chunk_children USING btree (id)",
    "chunk_children_parent_id_idx": "CREATE INDEX chunk_children_parent_id_idx ON chunk_children USING btree (parent_id)",
    # WHY: RAG-6.9 sixth revision.
    "chunk_contexts_pkey": "CREATE UNIQUE INDEX chunk_contexts_pkey ON chunk_contexts USING btree (id)",
    "chunk_contexts_chunk_id_key": "CREATE UNIQUE INDEX chunk_contexts_chunk_id_key ON chunk_contexts USING btree (chunk_id) WHERE (NOT deleted)",
    "chunk_contexts_content_tsv_idx": "CREATE INDEX chunk_contexts_content_tsv_idx ON chunk_contexts USING gin (content_tsv)",
}

# pg_constraint codes: r = RESTRICT, c = CASCADE, n = SET NULL.
FOREIGN_KEY_ACTIONS = {
    "Account_lastAccountRoleId_fkey": ("n", "c"),
    "AccountOnRole_roleId_fkey": ("r", "c"),
    "AccountOnRole_accountId_fkey": ("r", "c"),
    "AccountIdentity_accountId_fkey": ("r", "c"),
    "AccountProfile_accountId_fkey": ("r", "c"),
    # Task 2.3
    "AccountProfile_avatarId_fkey": ("n", "c"),
    "File_createdById_fkey": ("r", "c"),
    # RAG-2.2
    "chunks_document_id_fkey": ("r", "c"),
    "chunks_parent_id_fkey": ("r", "c"),
    # WHY: RAG-2.3 extends the closed set with the chat tables.
    "chat_sessions_account_id_fkey": ("r", "c"),
    "chat_messages_session_id_fkey": ("r", "c"),
    "chat_message_sources_message_id_fkey": ("r", "c"),
    "chat_message_sources_chunk_id_fkey": ("r", "c"),
    "chunk_children_parent_id_fkey": ("r", "c"),
    "chunk_contexts_chunk_id_fkey": ("r", "c"),
}


async def test_the_database_holds_exactly_the_prisma_indexes(
    database: Database,
) -> None:
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "select indexname, indexdef from pg_indexes where schemaname = :schema"
                ),
                {"schema": database.schema},
            )
        ).all()

    actual = {
        name: definition.replace(f"{database.schema}.", "") for name, definition in rows
    }

    assert actual == INDEX_DEFINITIONS


async def test_the_database_holds_the_prisma_foreign_key_actions(
    database: Database,
) -> None:
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "select c.conname, c.confdeltype::text, c.confupdtype::text from pg_constraint c "
                    "join pg_namespace n on n.oid = c.connamespace "
                    "where n.nspname = :schema and c.contype = 'f'"
                ),
                {"schema": database.schema},
            )
        ).all()

    assert {
        name: (on_delete, on_update) for name, on_delete, on_update in rows
    } == FOREIGN_KEY_ACTIONS


async def test_the_database_holds_the_enum_types_with_their_labels(
    database: Database,
) -> None:
    """FileType has no column, so only the metadata registration (Enum(metadata=)) creates it (POC-2.3)."""
    async with database.engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    "select t.typname, e.enumlabel from pg_type t "
                    "join pg_namespace n on n.oid = t.typnamespace "
                    "join pg_enum e on e.enumtypid = t.oid "
                    "where n.nspname = :schema order by t.typname, e.enumsortorder"
                ),
                {"schema": database.schema},
            )
        ).all()

    assert [(name, label) for name, label in rows] == [
        ("AccountRoleType", "CLIENT"),
        ("AccountRoleType", "ADMIN"),
        ("FileType", "IMG"),
        ("FileType", "VIDEO"),
    ]


@dataclass
class Seeded:
    account_id: str
    role_id: str


@pytest.fixture
async def seeded(database: Database) -> Seeded:
    """One account with an identity, a profile, a role and the link between them, committed."""
    factory = create_session_factory(database.engine)
    async with factory() as session:
        role = AccountRole(type=AccountRoleType.CLIENT)
        account = Account(last_login_at=utc_now(), last_account_role=role)
        session.add_all(
            [
                account,
                role,
                AccountIdentity(account=account, hash=FIRST_HASH),
                AccountProfile(account=account, email="first@example.com"),
                AccountOnRole(account=account, account_role=role),
            ]
        )
        await session.commit()
        return Seeded(account_id=account.id, role_id=role.id)


async def test_an_account_graph_is_stored_and_read_back_through_its_relationships(
    database: Database, seeded: Seeded
) -> None:
    factory = create_session_factory(database.engine)

    async with factory() as session:
        account = await session.get(
            Account,
            seeded.account_id,
            options=[
                selectinload(Account.identity),
                selectinload(Account.profile),
                selectinload(Account.account_on_roles).selectinload(
                    AccountOnRole.account_role
                ),
                selectinload(Account.last_account_role),
            ],
        )

        assert account is not None
        assert account.identity is not None
        assert account.identity.hash == FIRST_HASH
        assert account.profile is not None
        assert account.profile.email == "first@example.com"
        assert [link.account_role.type for link in account.account_on_roles] == [
            AccountRoleType.CLIENT
        ]
        assert account.last_account_role is not None
        assert account.last_account_role.id == seeded.role_id


async def test_a_new_account_gets_its_defaults_and_an_update_time(
    database: Database, seeded: Seeded
) -> None:
    factory = create_session_factory(database.engine)

    async with factory() as session:
        account = await session.get(Account, seeded.account_id)

        assert account is not None
        assert account.deleted is False
        assert account.created_at is not None
        assert account.updated_at is not None
        # Both are UTC "now" (the session time zone is UTC); a wide window keeps this clock-proof.
        assert abs(utc_now() - account.created_at) < timedelta(minutes=5)
        assert abs(utc_now() - account.updated_at) < timedelta(minutes=5)


def _account_with(**profile_or_identity: object) -> list[object]:
    """A second account carrying the one row that repeats a value of the seeded account."""
    other = Account(last_login_at=utc_now())
    rows: list[object] = [other]
    if "email" in profile_or_identity:
        rows.append(
            AccountProfile(account=other, email=str(profile_or_identity["email"]))
        )
    return rows


# offence -> (the rows that break one rule, the constraint Postgres must name). Built lazily: every row
# links to its neighbours, so an unused one would be pulled into the session and fail on another rule.
OFFENCES: dict[str, tuple[Callable[[Seeded], list[object]], str]] = {
    "second_role_of_the_same_type": (
        lambda s: [AccountRole(type=AccountRoleType.CLIENT)],
        "AccountRole_type_key",
    ),
    "second_identity_for_the_account": (
        lambda s: [AccountIdentity(account_id=s.account_id)],
        "AccountIdentity_accountId_key",
    ),
    "second_profile_for_the_account": (
        lambda s: [AccountProfile(account_id=s.account_id)],
        "AccountProfile_accountId_key",
    ),
    "repeated_email": (
        lambda s: _account_with(email="first@example.com"),
        "AccountProfile_email_key",
    ),
    "link_to_a_missing_role": (
        lambda s: [AccountOnRole(account_id=s.account_id, role_id="no-such-role")],
        "AccountOnRole_roleId_fkey",
    ),
    "link_to_a_missing_account": (
        lambda s: [AccountOnRole(account_id="no-such-account", role_id=s.role_id)],
        "AccountOnRole_accountId_fkey",
    ),
}


@pytest.mark.parametrize("offence", OFFENCES)
async def test_the_database_refuses(
    database: Database, seeded: Seeded, offence: str
) -> None:
    build_rows, constraint = OFFENCES[offence]
    factory = create_session_factory(database.engine)

    async with factory() as session:
        session.add_all(build_rows(seeded))

        with pytest.raises(IntegrityError, match=constraint):
            await session.flush()
