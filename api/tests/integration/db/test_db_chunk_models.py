"""Documents and chunks on a real Postgres, built by the migrations (RAG-2.2): a similarity query finds a stored chunk.

The test database comes from `alembic upgrade head`, so this also proves that revision 0002 builds what the models read.
Everything a test writes is undone when it ends (`db_session`).
"""

import pytest
from sqlalchemy import Select, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Chunk, ChunkChild, ChunkContext, Document

# The length of the column: `VECTOR_DIMENSION`, read when the models were imported.
DIMENSION = get_settings().vector_dimension


def one_hot(position: int, weight: float = 1.0) -> list[float]:
    """A vector with a single non-zero value: its cosine distance to another one-hot vector is 0 or 1."""
    vector = [0.0] * DIMENSION
    vector[position] = weight
    return vector


def as_literal(vector: list[float]) -> str:
    return "[" + ",".join(str(value) for value in vector) + "]"


async def add_document(session: AsyncSession) -> Document:
    document = Document(
        source_path="techniques/caching.md",
        title="Caching",
        content_hash="0" * 64,
        doc_metadata={"corpus": "nestjs"},
    )
    session.add(document)
    await session.flush()
    return document


def new_chunk(
    document: Document,
    index: int,
    embedding: list[float],
    *,
    deleted: bool = False,
    parent_id: str | None = None,
) -> Chunk:
    return Chunk(
        document_id=document.id,
        parent_id=parent_id,
        chunk_index=index,
        content=f"chunk {index}",
        embedding=embedding,
        chunk_metadata={"headings": ["Caching", f"Part {index}"]},
        deleted=deleted,
    )


def nearest(query: list[float], limit: int) -> Select[Chunk]:
    return (
        select(Chunk)
        .where(Chunk.deleted.is_(False))
        .order_by(Chunk.embedding.cosine_distance(query))
        .limit(limit)
    )


async def test_a_stored_chunk_is_found_by_a_similarity_query(
    db_session: AsyncSession,
) -> None:
    document = await add_document(db_session)
    chunks = [new_chunk(document, index, one_hot(index)) for index in range(3)]
    # Closest of all to the query, but soft-deleted: it must never be returned.
    gone = new_chunk(document, 3, one_hot(1), deleted=True)
    db_session.add_all([*chunks, gone])
    await db_session.flush()

    # Mostly the second axis, a little of the first: chunk 1 is nearest, chunk 0 next.
    query = one_hot(1)
    query[0] = 0.1
    found = (await db_session.scalars(nearest(query, 2))).all()

    assert [item.content for item in found] == ["chunk 1", "chunk 0"]


async def test_the_embedding_and_the_metadata_come_back_as_stored(
    db_session: AsyncSession,
) -> None:
    document = await add_document(db_session)
    stored = new_chunk(document, 0, one_hot(5, 0.5))
    db_session.add(stored)
    await db_session.flush()
    # An async session cannot reload an expired attribute on access, so the id is read first.
    document_id = document.id
    db_session.expire_all()

    (read,) = (await db_session.scalars(select(Chunk))).all()
    read_document = await db_session.get(Document, document_id)

    assert read.embedding == one_hot(5, 0.5)
    assert read.chunk_metadata == {"headings": ["Caching", "Part 0"]}
    assert read_document is not None
    assert read_document.doc_metadata == {"corpus": "nestjs"}


async def test_a_child_chunk_points_at_its_parent(db_session: AsyncSession) -> None:
    document = await add_document(db_session)
    parent = new_chunk(document, 0, one_hot(0))
    db_session.add(parent)
    await db_session.flush()
    child = new_chunk(document, 1, one_hot(1), parent_id=parent.id)
    db_session.add(child)
    await db_session.flush()
    parent_id, child_id = parent.id, child.id
    db_session.expire_all()

    read = await db_session.get(Chunk, child_id)

    assert read is not None
    assert read.parent_id == parent_id


async def test_a_parent_that_does_not_exist_is_refused(
    db_session: AsyncSession,
) -> None:
    document = await add_document(db_session)
    db_session.add(new_chunk(document, 0, one_hot(0), parent_id="no-such-chunk"))

    with pytest.raises(IntegrityError, match="chunks_parent_id_fkey"):
        await db_session.flush()


async def test_a_document_path_is_stored_once(db_session: AsyncSession) -> None:
    await add_document(db_session)
    db_session.add(
        Document(
            source_path="techniques/caching.md",
            content_hash="1" * 64,
        )
    )

    with pytest.raises(IntegrityError, match="documents_source_path_key"):
        await db_session.flush()


async def test_the_similarity_query_can_use_the_hnsw_index(
    db_session: AsyncSession,
) -> None:
    document = await add_document(db_session)
    db_session.add_all(
        [new_chunk(document, index, one_hot(index)) for index in range(3)]
    )
    await db_session.flush()

    # With three rows the planner prefers a table scan; switching it off shows the index can serve the query.
    await db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        (
            await db_session.execute(
                text(
                    "EXPLAIN SELECT id FROM chunks WHERE deleted IS false "
                    "ORDER BY embedding <=> CAST(:query AS vector) LIMIT 2"
                ),
                {"query": as_literal(one_hot(1))},
            )
        )
        .scalars()
        .all()
    )

    assert "chunks_embedding_idx" in "\n".join(plan)


@pytest.mark.parametrize(
    "length", [DIMENSION - 1, DIMENSION + 1], ids=["short", "long"]
)
async def test_postgres_refuses_an_embedding_of_the_wrong_length(
    db_session: AsyncSession, length: int
) -> None:
    document = await add_document(db_session)

    # A raw literal, so the refusal is the database's own: the Python type does not count the values.
    with pytest.raises(
        DBAPIError, match=f"expected {DIMENSION} dimensions, not {length}"
    ):
        await db_session.execute(
            text(
                "INSERT INTO chunks (id, document_id, chunk_index, content, embedding) "
                "VALUES ('wrong-length', :document_id, 0, 'x', CAST(:embedding AS vector))"
            ),
            {"document_id": document.id, "embedding": as_literal([1.0] * length)},
        )


async def test_a_child_of_a_chunk_comes_back_as_stored(
    db_session: AsyncSession,
) -> None:
    document = await add_document(db_session)
    parent = new_chunk(document, 0, one_hot(0))
    db_session.add(parent)
    await db_session.flush()
    db_session.add(
        ChunkChild(
            parent_id=parent.id,
            chunk_index=0,
            content="a piece",
            embedding=one_hot(1),
        )
    )
    await db_session.flush()

    stored = (
        await db_session.execute(
            select(ChunkChild.parent_id, ChunkChild.content, ChunkChild.deleted)
        )
    ).one()

    assert tuple(stored) == (parent.id, "a piece", False)


async def test_a_chunk_context_is_stored_and_its_words_are_indexed(
    db_session: AsyncSession,
) -> None:
    # Arrange
    document = await add_document(db_session)
    chunk = new_chunk(document, 0, one_hot(0))
    db_session.add(chunk)
    await db_session.flush()

    # Act
    db_session.add(
        ChunkContext(
            chunk_id=chunk.id,
            context="About interceptors.",
            content="About interceptors.\n\nchunk 0",
            embedding=one_hot(1),
        )
    )
    await db_session.flush()

    # Assert
    found = await db_session.scalar(
        select(ChunkContext.chunk_id).where(
            ChunkContext.content_tsv.bool_op("@@")(
                func.plainto_tsquery("english", "interceptor")
            )
        )
    )
    assert found == chunk.id


async def test_a_chunk_has_one_live_context(db_session: AsyncSession) -> None:
    # Arrange
    document = await add_document(db_session)
    chunk = new_chunk(document, 0, one_hot(0))
    db_session.add(chunk)
    await db_session.flush()

    def row(*, deleted: bool) -> ChunkContext:
        return ChunkContext(
            chunk_id=chunk.id,
            context="c",
            content="c",
            embedding=one_hot(1),
            deleted=deleted,
        )

    db_session.add_all([row(deleted=True), row(deleted=False)])
    await db_session.flush()

    # Act / Assert
    db_session.add(row(deleted=False))
    with pytest.raises(IntegrityError):
        await db_session.flush()
