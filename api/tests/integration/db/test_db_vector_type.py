"""The `pgvector` SQLAlchemy type on a real Postgres through asyncpg (RAG-2.2, R1).

It answers three questions before the chunk model is built on it: does a value make the round trip, does
reflection (what `alembic check` uses) see the column as `VECTOR` of the right length, and which side refuses a
value of the wrong length. The table lives in a schema of its own that is dropped afterwards.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Column, Integer, MetaData, Table, insert, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.core.db import create_engine

DIMENSION = 3


@dataclass
class Probe:
    engine: AsyncEngine
    table: Table
    schema: str


@pytest.fixture
async def probe(database_url: str) -> AsyncIterator[Probe]:
    created = create_engine(Settings(database_url=database_url))
    assert created is not None
    # A schema generated here, never taken from input: the only one this test drops.
    schema = f"poc_vector_type_{uuid.uuid4().hex[:8]}"
    async with created.begin() as connection:
        await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    table = Table(
        "probe",
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("embedding", VECTOR(DIMENSION), nullable=False),
        schema=schema,
    )
    try:
        async with created.begin() as connection:
            await connection.run_sync(table.metadata.create_all)
        yield Probe(engine=created, table=table, schema=schema)
    finally:
        async with created.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await created.dispose()


async def test_a_vector_makes_the_round_trip(probe: Probe) -> None:
    async with probe.engine.begin() as connection:
        await connection.execute(
            insert(probe.table).values(id=1, embedding=[1.0, 0.0, 0.5])
        )

        stored = (
            await connection.execute(select(probe.table.c.embedding))
        ).scalar_one()

    assert stored == [1.0, 0.0, 0.5]


async def test_reflection_sees_the_column_as_vector_and_the_catalog_holds_its_length(
    probe: Probe,
) -> None:
    async with probe.engine.connect() as connection:
        columns = await connection.run_sync(
            lambda sync: {
                column["name"]: column["type"]
                for column in inspect(sync).get_columns("probe", schema=probe.schema)
            }
        )
        # Postgres keeps the length in `atttypmod`; the reflected type itself carries none.
        length = (
            await connection.execute(
                text(
                    "select atttypmod from pg_attribute "
                    "where attrelid = to_regclass(:name) and attname = 'embedding'"
                ),
                {"name": f'"{probe.schema}".probe'},
            )
        ).scalar_one()

    assert isinstance(columns["embedding"], VECTOR)
    assert length == DIMENSION


async def test_a_value_of_the_wrong_length_is_refused_by_postgres(
    probe: Probe,
) -> None:
    """The client type does not count the values, so the refusal comes from the database (AC7 of RAG-2.2)."""
    with pytest.raises(DBAPIError, match="expected 3 dimensions, not 2"):
        async with probe.engine.begin() as connection:
            await connection.execute(
                insert(probe.table).values(id=1, embedding=[1.0, 2.0])
            )
