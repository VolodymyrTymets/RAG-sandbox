"""RetrievalScorer (RAG-5.3, ADR-128): recall@k and MRR@k over a golden dataset, with a fake search."""

from pathlib import Path

import pytest
from utils.eval.reviewing import (
    EXCERPT,
    answerable,
    corpus_with,
    dataset_of,
    off_topic,
)

from app.schemas.eval.golden_dataset import GoldenCase
from app.services.chat.retrieval.chunks import RetrievedChunk
from app.services.eval.retrieval_scorer import (
    NothingToScoreError,
    RetrievalReporter,
    RetrievalScorer,
)

RIGHT = f"# Providers\n\n{EXCERPT}"


def chunk(text: str, path: str = "p.md", chunk_id: str = "c") -> RetrievedChunk:
    return RetrievedChunk(chunk_id, path, ("Providers",), text, 0.2)


def case(case_id: str) -> GoldenCase:
    # One question per case, so the fake can answer each its own way.
    return answerable(case_id).model_copy(update={"question": f"question {case_id}"})


class FakeSearcher:
    def __init__(self, by_question: dict[str, list[RetrievedChunk]]) -> None:
        self._by_question = by_question
        self.calls: list[tuple[str, int]] = []

    async def search(self, question: str, k: int) -> list[RetrievedChunk]:
        self.calls.append((question, k))
        return self._by_question.get(question, [])


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    return corpus_with(tmp_path / "corpus", {"p.md": RIGHT})


async def test_recall_and_mrr_are_the_mean_of_hits_and_of_reciprocal_ranks(
    corpus: Path,
) -> None:
    # Arrange: a hit at rank 1, a hit at rank 3 and a miss.
    other = chunk("unrelated text")
    searcher = FakeSearcher(
        {
            "question q001": [chunk(RIGHT), other],
            "question q002": [other, other, chunk(RIGHT)],
            "question q003": [other],
        }
    )
    dataset = dataset_of(corpus, case("q001"), case("q002"), case("q003"))

    # Act
    report = await RetrievalScorer(searcher, 5).score(dataset)

    # Assert
    assert [score.rank for score in report.scores] == [1, 3, None]
    assert report.recall == pytest.approx(2 / 3)
    assert report.mrr == pytest.approx((1 + 1 / 3 + 0) / 3)
    # One right chunk of five for two cases, none for the third.
    assert report.precision == pytest.approx((1 / 5 + 1 / 5 + 0) / 3)


async def test_the_same_text_in_another_file_is_a_miss(corpus: Path) -> None:
    searcher = FakeSearcher({"question q001": [chunk(RIGHT, path="other.md")]})

    report = await RetrievalScorer(searcher).score(dataset_of(corpus, case("q001")))

    assert report.scores[0].rank is None


async def test_the_first_of_two_neighbours_holding_the_excerpt_counts(
    corpus: Path,
) -> None:
    searcher = FakeSearcher(
        {"question q001": [chunk("x"), chunk(RIGHT, chunk_id="a"), chunk(RIGHT)]}
    )

    report = await RetrievalScorer(searcher).score(dataset_of(corpus, case("q001")))

    assert (report.scores[0].rank, report.scores[0].right) == (2, 2)


async def test_trailing_spaces_the_chunker_adds_do_not_hide_the_excerpt(
    corpus: Path,
) -> None:
    spaced = f"# Providers  \n\n{EXCERPT}  \nmore  "
    searcher = FakeSearcher({"question q001": [chunk(spaced)]})

    report = await RetrievalScorer(searcher).score(dataset_of(corpus, case("q001")))

    assert report.scores[0].rank == 1


async def test_a_list_shorter_than_k_is_ranked_over_what_came_back(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({"question q001": [chunk(RIGHT)]})

    report = await RetrievalScorer(searcher, 5).score(dataset_of(corpus, case("q001")))

    assert report.mrr == 1.0


async def test_a_chunk_beyond_k_is_not_counted(corpus: Path) -> None:
    # A searcher that ignores `k` must not widen the metric.
    other = chunk("unrelated text")
    searcher = FakeSearcher({"question q001": [other, other, chunk(RIGHT)]})

    report = await RetrievalScorer(searcher, 2).score(dataset_of(corpus, case("q001")))

    assert report.scores[0].rank is None


async def test_not_answerable_cases_are_not_searched_and_are_counted(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({"question q001": [chunk(RIGHT)]})
    dataset = dataset_of(corpus, case("q001"), off_topic("q002"), off_topic("q003"))

    report = await RetrievalScorer(searcher, 5).score(dataset)

    assert searcher.calls == [("question q001", 5)]
    assert (len(report.scores), report.left_out) == (1, 2)


async def test_a_dataset_with_no_answerable_case_cannot_be_scored(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({})

    with pytest.raises(NothingToScoreError):
        await RetrievalScorer(searcher).score(dataset_of(corpus, off_topic()))


async def test_the_report_gives_the_header_both_scores_and_each_miss_with_its_question(
    corpus: Path,
) -> None:
    searcher = FakeSearcher({"question q001": [chunk(RIGHT)]})
    dataset = dataset_of(corpus, case("q001"), case("q002"), off_topic("q003"))
    report = await RetrievalScorer(searcher, 5).score(dataset)

    text = RetrievalReporter.render(report, ["k=5 · bge-m3"])

    assert text.splitlines() == [
        "k=5 · bge-m3",
        "scored 2 answerable cases (1 not answerable left out)",
        "recall@5 = 0.5000 (1/2)",
        "MRR@5    = 0.5000",
        "precision@5 = 0.1000",
        "not found in the top 5:",
        "  q002 (concept): question q002",
    ]


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (f"a\n{EXCERPT}  \nb", True),
        (f"{EXCERPT[:40]}\n{EXCERPT[40:]}", False),
        ("nothing here", False),
    ],
    ids=["trailing spaces", "split over two lines", "absent"],
)
def test_contains_excerpt(content: str, expected: bool) -> None:
    assert RetrievalScorer.contains_excerpt(content, EXCERPT) is expected


def test_a_depth_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="k must be at least 1"):
        RetrievalScorer(FakeSearcher({}), 0)


async def test_precision_counts_every_right_chunk_over_k_and_a_short_list_counts_its_gaps(
    corpus: Path,
) -> None:
    # Arrange: two right chunks of five for one case, one right chunk of a list of two for the other.
    other = chunk("unrelated text")
    searcher = FakeSearcher(
        {
            "question q001": [chunk(RIGHT), other, chunk(RIGHT), other, other],
            "question q002": [chunk(RIGHT), other],
        }
    )

    # Act
    report = await RetrievalScorer(searcher, 5).score(
        dataset_of(corpus, case("q001"), case("q002"))
    )

    # Assert
    assert report.precision == pytest.approx((2 / 5 + 1 / 5) / 2)


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        pytest.param([], (None, 0), id="nothing retrieved"),
        pytest.param([chunk("x"), chunk("y")], (None, 0), id="no right chunk"),
        pytest.param([chunk("x"), chunk(RIGHT)], (2, 1), id="second place"),
        pytest.param(
            [chunk(RIGHT, chunk_id="a"), chunk("x"), chunk(RIGHT)],
            (1, 2),
            id="two right ones, the first counts",
        ),
        pytest.param([chunk(RIGHT, path="other.md")], (None, 0), id="other file"),
    ],
)
def test_rank_of_gives_the_first_right_chunk_and_how_many_are_right(
    chunks: list[RetrievedChunk], expected: tuple[int | None, int]
) -> None:
    source = case("q001").sources[0]

    assert RetrievalScorer.rank_of(source, chunks) == expected
