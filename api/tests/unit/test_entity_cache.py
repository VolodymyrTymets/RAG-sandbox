"""`EntityCache`: what decides a key, what survives a stop (RAG-6.11, AC4)."""

import logging
from pathlib import Path

import pytest

from app.schemas.embedding.graph_entities import ChunkGraph, Relation
from app.services.embedding.entity_cache import EntityCache

GRAPH = ChunkGraph(
    entities=("guard", "controller"),
    relations=(Relation(source="guard", target="controller", label="protects"),),
)


def key(
    *,
    model: str = "qwen3:8b",
    prompt_version: int = 1,
    num_predict: int = 350,
    retry_temperature: float = 0.3,
    retry_seed: int = 7,
    source_path: str = "guards.md",
    chunk: str = "a chunk",
) -> str:
    return EntityCache.key(
        model=model,
        prompt_version=prompt_version,
        num_predict=num_predict,
        retry_temperature=retry_temperature,
        retry_seed=retry_seed,
        source_path=source_path,
        chunk=chunk,
    )


@pytest.mark.parametrize(
    "other",
    [
        key(model="other"),
        key(prompt_version=2),
        key(num_predict=400),
        key(retry_temperature=0.5),
        key(retry_seed=8),
        key(source_path="pipes.md"),
        key(chunk="another chunk"),
    ],
    ids=[
        "model",
        "prompt version",
        "num_predict",
        "retry temperature",
        "retry seed",
        "source path",
        "chunk",
    ],
)
def test_every_part_of_the_extraction_changes_the_key(other: str) -> None:
    assert other != key()


def test_the_same_parts_give_the_same_key() -> None:
    assert key() == key()


def test_a_graph_is_found_again_by_a_new_cache_on_the_same_file(tmp_path: Path) -> None:
    path = tmp_path / "graph" / "entities.jsonl"
    EntityCache(path).put(key(), GRAPH)

    assert EntityCache(path).get(key()) == GRAPH


def test_an_unknown_key_is_not_there(tmp_path: Path) -> None:
    cache = EntityCache(tmp_path / "entities.jsonl")

    assert (cache.get(key()), cache.has(key()), cache.is_failed(key())) == (
        None,
        False,
        False,
    )


def test_a_failed_chunk_is_known_but_has_no_graph(tmp_path: Path) -> None:
    path = tmp_path / "entities.jsonl"
    EntityCache(path).put_failed(key())

    again = EntityCache(path)

    assert (again.get(key()), again.has(key()), again.is_failed(key())) == (
        None,
        True,
        True,
    )


def test_a_later_graph_replaces_a_failed_marker(tmp_path: Path) -> None:
    path = tmp_path / "entities.jsonl"
    cache = EntityCache(path)
    cache.put_failed(key())
    cache.put(key(), GRAPH)

    again = EntityCache(path)

    assert (again.get(key()), again.is_failed(key())) == (GRAPH, False)


def test_a_torn_last_line_is_ignored_and_the_next_line_is_not_glued_to_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "entities.jsonl"
    EntityCache(path).put(key(chunk="first"), GRAPH)
    with path.open("a", encoding="utf-8") as file:
        file.write('{"key": "half a li')
    with caplog.at_level(logging.WARNING):
        cache = EntityCache(path)
    cache.put(key(chunk="second"), GRAPH)

    again = EntityCache(path)

    assert again.get(key(chunk="first")) == GRAPH
    assert again.get(key(chunk="second")) == GRAPH
    assert "1 unreadable lines" in caplog.text


def test_a_graph_that_does_not_fit_the_schema_is_not_read(tmp_path: Path) -> None:
    path = tmp_path / "entities.jsonl"
    path.write_text('{"key": "k", "graph": {"entities": "no"}}\n', encoding="utf-8")

    assert EntityCache(path).has("k") is False
