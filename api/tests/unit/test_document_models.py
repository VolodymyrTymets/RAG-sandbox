"""The shape of the `documents` and `chunks` tables as the models declare it (RAG-2.2). No database."""

import re
from typing import cast

import pytest
from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Index, Table

from app.config import Settings
from app.core.db import Base
from app.models import Chunk, Document
from app.models.chunk import EMBEDDING_DIMENSION

SNAKE_CASE = re.compile(r"^[a-z][a-z0-9_]*$")


def table_of(model: type[Base]) -> Table:
    return cast(Table, model.__table__)


def index_named(table: Table, name: str) -> Index:
    (found,) = [index for index in table.indexes if index.name == name]
    return found


@pytest.mark.parametrize("model", [Document, Chunk], ids=["documents", "chunks"])
def test_table_and_column_names_are_snake_case(model: type[Base]) -> None:
    table = table_of(model)

    names = [table.name, *(column.name for column in table.columns)]

    assert [name for name in names if not SNAKE_CASE.match(name)] == []


@pytest.mark.parametrize(
    ("model", "attribute"),
    [(Document, "doc_metadata"), (Chunk, "chunk_metadata")],
    ids=["documents", "chunks"],
)
def test_the_metadata_column_is_named_metadata_behind_a_safe_attribute(
    model: type[Base], attribute: str
) -> None:
    # `metadata` itself is the table registry of a declarative class, so it cannot be an attribute.
    column = table_of(model).c["metadata"]

    assert model.__mapper__.get_property(attribute).columns[0] is column
    assert type(column.type).__name__ == "JSONB"
    assert column.nullable is False


def test_the_embedding_is_a_vector_of_the_default_dimension_and_not_null() -> None:
    column = table_of(Chunk).c["embedding"]

    assert isinstance(column.type, VECTOR)
    assert column.type.dim == EMBEDDING_DIMENSION
    assert EMBEDDING_DIMENSION == Settings.model_fields["vector_dimension"].default
    assert column.nullable is False


def test_the_embedding_index_is_hnsw_on_cosine_distance() -> None:
    index = index_named(table_of(Chunk), "chunks_embedding_idx")

    assert index.dialect_options["postgresql"]["using"] == "hnsw"
    assert index.dialect_options["postgresql"]["ops"] == {
        "embedding": "vector_cosine_ops"
    }
    assert index.dialect_options["postgresql"]["with"] == {
        "m": 16,
        "ef_construction": 64,
    }


def test_source_path_is_unique() -> None:
    index = index_named(table_of(Document), "documents_source_path_key")

    assert index.unique is True
    assert [column.name for column in index.columns] == ["source_path"]


def test_the_foreign_keys_restrict_deletion_like_the_rest_of_the_schema() -> None:
    keys = {
        str(key.name): (
            [element.target_fullname for element in key.elements],
            key.ondelete,
            key.onupdate,
        )
        for key in table_of(Chunk).foreign_key_constraints
    }

    assert keys == {
        "chunks_document_id_fkey": (["documents.id"], "RESTRICT", "CASCADE"),
        "chunks_parent_id_fkey": (["chunks.id"], "RESTRICT", "CASCADE"),
    }


def test_both_tables_are_soft_deleted() -> None:
    assert [table_of(model).c["deleted"].nullable for model in (Document, Chunk)] == [
        False,
        False,
    ]
