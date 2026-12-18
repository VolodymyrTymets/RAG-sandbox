"""Which sources an answer lists. Task: RAG-4.3."""

import pytest

from app.services.chat.chat_sources import (
    SourceEntry,
    distinct_sources,
    list_sources,
)
from app.services.chat.retrieval.chunks import RetrievedChunk

ANSWER = "A guard decides whether a request goes on."


def chunk(chunk_id: str, source_path: str, *headings: str) -> RetrievedChunk:
    return RetrievedChunk(chunk_id, source_path, headings, "text", 0.25)


def test_every_chunk_is_listed_in_the_order_it_was_given() -> None:
    chunks = [chunk("c1", "pipes.md", "Pipes"), chunk("c2", "guards.md", "Guards")]

    assert list_sources(ANSWER, chunks) == [
        SourceEntry("pipes.md", ("Pipes",)),
        SourceEntry("guards.md", ("Guards",)),
    ]


def test_two_chunks_of_one_section_are_one_entry_at_the_nearer_place() -> None:
    chunks = [
        chunk("c1", "guards.md", "Guards", "Roles"),
        chunk("c2", "pipes.md", "Pipes"),
        chunk("c3", "guards.md", "Guards", "Roles"),
    ]

    assert list_sources(ANSWER, chunks) == [
        SourceEntry("guards.md", ("Guards", "Roles")),
        SourceEntry("pipes.md", ("Pipes",)),
    ]


def test_the_same_headings_in_two_files_are_two_entries() -> None:
    chunks = [chunk("c1", "a.md", "Setup"), chunk("c2", "b.md", "Setup")]

    assert [entry.source_path for entry in list_sources(ANSWER, chunks)] == [
        "a.md",
        "b.md",
    ]


def test_a_chunk_without_a_heading_is_listed_with_its_file() -> None:
    assert list_sources(ANSWER, [chunk("c1", "intro.md")]) == [
        SourceEntry("intro.md", ())
    ]


def test_no_chunk_gives_no_source() -> None:
    assert list_sources(ANSWER, []) == []


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param("not found in the docs", id="exact"),
        pytest.param("Not found in the docs.", id="capital and full stop"),
        pytest.param('  "not found in the docs"\n', id="quoted"),
        pytest.param("**Not found in the docs**.", id="emphasis"),
        pytest.param("`not found in the docs`", id="backticks"),
    ],
)
def test_a_not_found_answer_lists_nothing(answer: str) -> None:
    assert list_sources(answer, [chunk("c1", "guards.md", "Guards")]) == []


def test_an_answer_that_goes_on_after_the_refusal_keeps_its_sources() -> None:
    answer = "Not found in the docs, but guards are described below."

    assert list_sources(answer, [chunk("c1", "guards.md")]) == [
        SourceEntry("guards.md", ())
    ]


def test_distinct_sources_keeps_the_first_place_of_a_repeated_entry() -> None:
    guards = SourceEntry("guards.md", ("Guards",))
    pipes = SourceEntry("pipes.md", ("Pipes",))

    assert distinct_sources([guards, pipes, guards]) == [guards, pipes]
