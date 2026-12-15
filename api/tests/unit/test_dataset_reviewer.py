"""The dataset reviewer (RAG-5.2): what it flags, and the sheet it renders. Uses a temporary corpus, no Ollama."""

from pathlib import Path

import pytest

from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset, GoldenMeta
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.embedding.chunking import MarkdownChunker
from app.services.eval.dataset_reviewer import MAX_PASSAGE_LINES, DatasetReviewer
from app.services.eval.passage_picker import PassagePicker

EXCERPT = "A provider is a class that Nest can inject as a dependency into other classes of the application."
FILLER = "The injector builds the graph of dependencies when the application starts.\n"
FILE_TEXT = f"# Providers\n\n{EXCERPT}\n\n{FILLER * 6}\n# Modules\n\nA module groups providers.\n"


def reviewer() -> DatasetReviewer:
    return DatasetReviewer(MarkdownChunker(size=1000, overlap=200))


def corpus_with(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def answerable(
    case_id: str = "q001", *, path: str = "p.md", excerpt: str = EXCERPT
) -> GoldenCase:
    return GoldenCase.model_validate(
        {
            "id": case_id,
            "kind": "concept",
            "question": "What is a provider?",
            "answerable": True,
            "expected_answer": "A class Nest can inject.",
            "sources": [
                {"source_path": path, "headings": ["Providers"], "excerpt": excerpt}
            ],
        }
    )


def off_topic(case_id: str = "q002") -> GoldenCase:
    return GoldenCase.model_validate(
        {
            "id": case_id,
            "kind": "off-topic",
            "question": "How long does bread dough need to rise?",
            "answerable": False,
            "expected_answer": NOT_FOUND_TEXT,
            "sources": [],
        }
    )


def dataset_of(
    corpus: Path, *cases: GoldenCase, digest: str | None = None
) -> GoldenDataset:
    return GoldenDataset(
        meta=GoldenMeta(
            chat_model="m",
            seed=1,
            prompt_version="v1",
            corpus_digest=digest or PassagePicker.corpus_digest(corpus),
            reviewed=False,
        ),
        cases=list(cases),
    )


def test_a_good_case_has_no_problem_and_shows_the_passage_with_its_excerpt(
    tmp_path: Path,
) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})

    report = reviewer().check(dataset_of(corpus, answerable()), corpus)

    [review] = report.cases
    assert review.problems == ()
    assert review.passage[review.excerpt_line] == EXCERPT
    assert "# Modules" not in review.passage
    assert report.ok


def test_a_missing_source_file_is_a_problem(tmp_path: Path) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})

    report = reviewer().check(dataset_of(corpus, answerable(path="gone.md")), corpus)

    assert report.cases[0].problems == ("the source file is not in the corpus",)
    assert not report.ok


def test_a_source_path_outside_the_corpus_folder_is_a_problem(tmp_path: Path) -> None:
    corpus = corpus_with(tmp_path / "corpus", {"p.md": FILE_TEXT})
    (tmp_path / "outside.md").write_text(FILE_TEXT, encoding="utf-8")

    report = reviewer().check(
        dataset_of(corpus, answerable(path="../outside.md")), corpus
    )

    assert report.cases[0].problems == ("the source file is not in the corpus",)


def test_an_excerpt_that_is_not_in_the_file_is_a_problem(tmp_path: Path) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})
    edited = EXCERPT.replace("provider", "service")

    report = reviewer().check(dataset_of(corpus, answerable(excerpt=edited)), corpus)

    assert report.cases[0].problems == ("the excerpt is not in the source file",)
    assert report.cases[0].passage == ()


def test_an_excerpt_in_the_file_but_in_no_chunk_is_a_problem(tmp_path: Path) -> None:
    # An indented line is in the file but the chunker strips the line, so no chunk holds it with the indent (ADR-127).
    indented = "  " + EXCERPT
    corpus = corpus_with(tmp_path, {"p.md": f"# Providers\n\n{indented}\n\n{FILLER}"})

    report = reviewer().check(dataset_of(corpus, answerable(excerpt=indented)), corpus)

    assert report.cases[0].problems == (
        "the excerpt is in the file but in no chunk of it",
    )


def test_a_not_answerable_case_has_no_passage_and_no_problem(tmp_path: Path) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})

    report = reviewer().check(dataset_of(corpus, off_topic()), corpus)

    assert (report.cases[0].problems, report.cases[0].passage) == ((), ())


def test_a_changed_corpus_is_a_warning_on_the_first_line(tmp_path: Path) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})
    dataset = dataset_of(corpus, answerable(), digest="0" * 64)

    report = reviewer().check(dataset, corpus)

    assert not report.ok
    assert DatasetReviewer.render(report).splitlines()[0].startswith("WARNING:")


def test_the_first_occurrence_of_a_repeated_excerpt_is_shown(tmp_path: Path) -> None:
    text = f"# One\n\n{EXCERPT}\n\n# Two\n\n{EXCERPT}\n"
    corpus = corpus_with(tmp_path, {"p.md": text})

    report = reviewer().check(dataset_of(corpus, answerable()), corpus)

    assert report.cases[0].passage[0] == "# One"


def test_a_long_section_is_cut_and_keeps_the_excerpt(tmp_path: Path) -> None:
    text = f"# Long\n\n{FILLER * 80}\n{EXCERPT}\n{FILLER * 80}"
    corpus = corpus_with(tmp_path, {"p.md": text})

    review = reviewer().check(dataset_of(corpus, answerable()), corpus).cases[0]

    assert len(review.passage) <= MAX_PASSAGE_LINES
    assert review.passage[review.excerpt_line] == EXCERPT


def test_a_hash_line_in_a_code_fence_is_not_a_heading() -> None:
    lines = ["# Title", "```bash", "# a comment", "```", "the line", "# Next"]

    passage, position = DatasetReviewer.section(lines, 4)

    assert (passage, position) == (lines[:5], 4)


def test_the_sheet_has_one_section_per_case_and_marks_the_excerpt(
    tmp_path: Path,
) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})
    report = reviewer().check(dataset_of(corpus, answerable(), off_topic()), corpus)

    sheet = DatasetReviewer.render(report)

    assert [line for line in sheet.splitlines() if line.startswith("## ")] == [
        "## q001 · concept",
        "## q002 · off-topic",
    ]
    assert f"> >>> {EXCERPT}" in sheet.splitlines()
    assert "2 cases: 1 answerable, 1 not answerable; 0 with a PROBLEM." in sheet


@pytest.mark.parametrize("count", [0, 3])
def test_the_problem_count_is_the_number_of_flagged_cases(
    tmp_path: Path, count: int
) -> None:
    corpus = corpus_with(tmp_path, {"p.md": FILE_TEXT})
    bad = [answerable(f"q{n:03d}", path="gone.md") for n in range(count)]

    report = reviewer().check(dataset_of(corpus, answerable("q900"), *bad), corpus)

    assert report.problem_count == count
