"""Which part of its file a chunk is shown with (RAG-6.9, ADR-146). Pure text, no model."""

from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.context_writer import ContextWindows, Window


def test_an_indented_chunk_is_found_though_the_chunker_stripped_it() -> None:
    text = "# T\n\n```ts\nclass A {\n  run() {\n    return 1;\n  }\n}\n```\n"
    chunks = [
        draft.content
        for draft in MarkdownChunker(size=1000, overlap=0).chunk("a.md", text)
    ]

    places = ContextWindows.place(text, chunks)

    assert places.offsets == [0]
    assert places.missed == 0


def test_a_first_line_that_repeats_earlier_is_placed_by_more_of_the_chunk() -> None:
    text = "```ts\nfirst();\n```\n\nmiddle\n\n```ts\nsecond();\n```\n"

    places = ContextWindows.place(text, ["```ts\nsecond();\n```"])

    assert places.offsets == [text.rindex("```ts")]


def test_a_chunk_that_is_not_in_the_file_takes_the_place_before_and_is_counted() -> (
    None
):
    places = ContextWindows.place("alpha beta", ["beta", "gamma"])

    assert places.offsets == [6, 6]
    assert places.missed == 1


def test_a_short_file_is_one_window() -> None:
    assert ContextWindows.at("abcdef", 5, size=10) == Window(0, "abcdef")


def test_a_long_file_is_cut_into_fixed_windows_and_a_chunk_belongs_to_the_one_it_starts_in() -> (
    None
):
    text = "0123456789" * 3

    assert ContextWindows.at(text, 9, size=10) == Window(0, text[:10])
    # A chunk that starts at 9 and runs over the edge is still shown the first window; at 10 the next one begins.
    assert ContextWindows.at(text, 10, size=10) == Window(10, text[10:20])
    assert ContextWindows.at(text, 29, size=10) == Window(20, text[20:])
