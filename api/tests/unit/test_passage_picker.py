"""The passage picker (RAG-5.1): which chunks may be drafted from, and that a seed fixes the picks."""

from pathlib import Path

import pytest

from app.services.embedding.chunking import MarkdownChunker
from app.services.eval.passage_picker import (
    MIN_CHUNK_LENGTH,
    NotEnoughPassagesError,
    PassagePicker,
)

SENTENCE = "A provider is a class that Nest can inject as a dependency into other classes of the application."
PROSE = f"# Providers\n\n{SENTENCE}\n\nThe injector builds the graph of dependencies when the application starts, then resolves each one.\n"
CODE_ONLY = "# Code\n\n```ts\n" + "const value = compute(argument);\n" * 20 + "```\n"
INDENTED = "# List\n\n" + "".join(
    f"  - an indented item {n} that is long enough to pass the length rule of eighty characters or so\n"
    for n in range(10)
)


def picker() -> PassagePicker:
    return PassagePicker(MarkdownChunker(size=1000, overlap=200))


def corpus_of(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_the_excerpt_is_in_the_file_and_in_the_chunk() -> None:
    text = PROSE + "\nMore text so the chunk is long enough. " * 12

    [passage] = picker().eligible("p.md", text)[:1]

    assert passage.excerpt in text.splitlines()
    assert passage.excerpt in passage.content
    assert len(passage.content) >= MIN_CHUNK_LENGTH


def test_a_code_only_chunk_is_never_eligible() -> None:
    assert picker().eligible("c.md", CODE_ONLY) == []


def test_a_chunk_under_300_characters_is_never_eligible() -> None:
    assert picker().eligible("s.md", f"# T\n\n{SENTENCE}\n") == []


def test_a_heading_only_file_is_never_eligible() -> None:
    assert picker().eligible("h.md", "# A\n\n## B\n\n### C\n") == []


def test_a_chunk_with_only_indented_lines_has_no_excerpt() -> None:
    assert picker().eligible("i.md", INDENTED) == []


def test_the_same_seed_gives_the_same_picks_and_another_seed_another(
    tmp_path: Path,
) -> None:
    body = PROSE + "\nMore text so the chunk is long enough. " * 12
    corpus = corpus_of(tmp_path, {f"d{n}.md": body for n in range(8)})

    first = picker().pick(corpus, 3, seed=1)

    assert picker().pick(corpus, 3, seed=1) == first
    assert [p.source_path for p in picker().pick(corpus, 3, seed=2)] != [
        p.source_path for p in first
    ]


def test_one_passage_per_file(tmp_path: Path) -> None:
    body = PROSE + "\nMore text so the chunk is long enough. " * 12
    corpus = corpus_of(tmp_path, {f"d{n}.md": body for n in range(5)})

    paths = [p.source_path for p in picker().pick(corpus, 5, seed=3)]

    assert sorted(set(paths)) == sorted(paths) and len(paths) == 5


def test_too_few_eligible_files_is_an_error(tmp_path: Path) -> None:
    corpus = corpus_of(tmp_path, {"a.md": CODE_ONLY, "b.md": INDENTED})

    with pytest.raises(NotEnoughPassagesError, match="0 corpus files"):
        picker().pick(corpus, 1, seed=1)


def test_the_digest_changes_when_a_file_changes(tmp_path: Path) -> None:
    corpus = corpus_of(tmp_path, {"a.md": "one"})
    before = PassagePicker.corpus_digest(corpus)

    (corpus / "a.md").write_text("two", encoding="utf-8")

    assert PassagePicker.corpus_digest(corpus) != before


def test_a_code_line_outside_a_fence_is_not_an_excerpt() -> None:
    code = "const value = await this.service.compute(argument, options, anotherArgument, third);"
    text = f"# T\n\n{code}\n\n" + "Filler text for the chunk length. " * 15 + "\n"

    assert picker().eligible("c.md", text) == []
