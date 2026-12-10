from itertools import pairwise

import pytest

from app.services.embedding.chunking import MarkdownChunker

PATH = "fundamentals/providers.md"


def chunker(size: int = 1000, overlap: int = 200) -> MarkdownChunker:
    return MarkdownChunker(size=size, overlap=overlap)


def words(count: int) -> str:
    # Fixed-width tokens, so a test can count how many of them two neighbouring chunks share.
    return " ".join(f"w{i:03d}" for i in range(count))


def test_every_chunk_carries_the_source_path_and_the_heading_path() -> None:
    # Arrange
    text = "# Providers\n\nintro\n\n## Scopes\n\nabout scopes\n\n### Request\n\nper request\n"

    # Act
    chunks = chunker().chunk(PATH, text)

    # Assert
    assert [(c.source_path, c.headings) for c in chunks] == [
        (PATH, ("Providers",)),
        (PATH, ("Providers", "Scopes")),
        (PATH, ("Providers", "Scopes", "Request")),
    ]


def test_text_before_the_first_heading_has_an_empty_heading_path() -> None:
    # Act
    chunks = chunker().chunk(PATH, "preface\n\n# Title\n\nbody\n")

    # Assert
    assert [(c.headings, c.content.splitlines()[0].strip()) for c in chunks] == [
        ((), "preface"),
        (("Title",), "# Title"),
    ]


def test_a_skipped_heading_level_leaves_the_path_without_it() -> None:
    # Act
    chunks = chunker().chunk(PATH, "# A\n\n### C\n\ntext\n")

    # Assert
    assert [c.headings for c in chunks] == [("A", "C")]


def test_the_heading_line_stays_in_the_content() -> None:
    # Act
    chunks = chunker().chunk(PATH, "## Scopes\n\nabout scopes\n")

    # Assert
    assert chunks[0].content.startswith("## Scopes")


def test_a_hash_line_inside_a_code_fence_is_not_a_heading() -> None:
    # Arrange
    text = "# Install\n\n```bash\n# not a heading\nnpm i\n```\n\n## Next\n\ntext\n"

    # Act
    chunks = chunker().chunk(PATH, text)

    # Assert
    assert [c.headings for c in chunks] == [("Install",), ("Install", "Next")]


def test_a_section_longer_than_the_size_is_split_and_every_piece_keeps_its_path() -> (
    None
):
    # Arrange
    text = f"# Big\n\n## Part\n\n{words(120)}\n"

    # Act
    chunks = chunker(size=100, overlap=20).chunk(PATH, text)

    # Assert
    assert len(chunks) > 3
    assert {c.headings for c in chunks} == {("Big", "Part")}


def test_no_chunk_is_longer_than_the_size() -> None:
    # Arrange
    text = f"# Big\n\n{words(300)}\n"

    # Act
    chunks = chunker(size=100, overlap=20).chunk(PATH, text)

    # Assert
    assert max(len(c.content) for c in chunks) <= 100


def test_neighbouring_pieces_of_one_section_share_some_text_but_no_more_than_the_overlap() -> (
    None
):
    # Arrange
    overlap = 20

    # Act
    chunks = chunker(size=100, overlap=overlap).chunk(PATH, f"# Big\n\n{words(120)}\n")

    # Assert
    shared = [
        len(set(a.content.split()) & set(b.content.split())) * 5 - 1
        for a, b in pairwise(chunks)
    ]
    assert all(0 < chars <= overlap for chars in shared)


def test_overlap_does_not_cross_a_heading_boundary() -> None:
    # Arrange
    text = f"## One\n\n{words(40)}\n\n## Two\n\nxxxxx yyyyy\n"

    # Act
    chunks = chunker(size=100, overlap=40).chunk(PATH, text)

    # Assert
    assert [c.content for c in chunks if c.headings == ("Two",)] == [
        "## Two  \nxxxxx yyyyy"
    ]


@pytest.mark.parametrize(
    "text",
    ["", "\n\n  \n", "# Title\n\n## Subtitle\n"],
    ids=["empty", "blank", "headings only"],
)
def test_a_file_with_no_text_under_its_headings_gives_no_chunks(text: str) -> None:
    # Act
    chunks = chunker().chunk(PATH, text)

    # Assert
    assert chunks == []


def test_chunk_indexes_count_from_zero_over_the_whole_file() -> None:
    # Arrange
    text = f"intro\n\n# A\n\n{words(60)}\n\n# B\n\nlast\n"

    # Act
    chunks = chunker(size=100, overlap=20).chunk(PATH, text)

    # Assert
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_non_ascii_text_is_kept_and_counted_in_characters() -> None:
    # Arrange
    text = "# Привіт\n\n" + "щ" * 80 + "\n"

    # Act
    chunks = chunker(size=100, overlap=10).chunk(PATH, text)

    # Assert
    assert [c.headings for c in chunks] == [("Привіт",)]
    assert "щ" * 80 in chunks[0].content


@pytest.mark.parametrize(
    ("size", "overlap"),
    [(0, 0), (100, 100), (100, 150), (100, -1)],
    ids=["size zero", "overlap equals size", "overlap above size", "negative overlap"],
)
def test_a_size_and_overlap_that_do_not_fit_are_refused(
    size: int, overlap: int
) -> None:
    # Act / Assert
    with pytest.raises(ValueError, match="chunk size and overlap"):
        MarkdownChunker(size=size, overlap=overlap)
