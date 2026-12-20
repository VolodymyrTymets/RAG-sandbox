"""`ChildSplitter`, pure (RAG-6.8)."""

import pytest

from app.services.embedding.child_chunks import ChildSplitter

SPLITTER = ChildSplitter(size=40, overlap=10)


def test_a_chunk_no_longer_than_the_size_is_its_own_child() -> None:
    assert SPLITTER.split("## Guards\nA short chunk.") == ["## Guards\nA short chunk."]


def test_a_long_chunk_is_cut_into_pieces_of_at_most_the_size() -> None:
    content = " ".join(f"word{n}" for n in range(40))

    pieces = SPLITTER.split(content)

    assert len(pieces) > 1
    assert max(len(piece) for piece in pieces) <= 40
    assert pieces[0].startswith("word0 ")
    assert pieces[-1].endswith("word39")


def test_a_piece_of_heading_lines_alone_is_no_child() -> None:
    content = "## A heading that stands alone\n\n" + "Some text of the section here."

    assert SPLITTER.split(content) == ["Some text of the section here."]


def test_a_chunk_with_only_headings_is_kept_whole() -> None:
    assert SPLITTER.split("## Only a heading") == ["## Only a heading"]


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (10, -1), (10, 10)])
def test_a_size_and_overlap_that_do_not_fit_are_refused(
    size: int, overlap: int
) -> None:
    with pytest.raises(ValueError, match="child size and overlap"):
        ChildSplitter(size=size, overlap=overlap)
