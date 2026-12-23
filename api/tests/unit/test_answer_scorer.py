"""AnswerScorer, ChatAnswerer and AnswerReporter (RAG-5.4, ADR-130): the means and the counts, with a fake chat and a fake judge."""

from pathlib import Path

import pytest
from utils.chat import CHUNK, FakeModel, FakeRetriever
from utils.corrective import FakeGrader, FakeReformulator
from utils.eval.reviewing import answerable, dataset_of, off_topic

from app.graph.graph import GraphBuilder
from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset
from app.services.chat.chat import ChatService
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.eval.answer_scorer import (
    Answer,
    AnswerMarks,
    AnswerReporter,
    AnswerSample,
    AnswerScorer,
    ChatAnswerer,
)
from app.services.eval.retrieval_scorer import NothingToScoreError

NO_DIGEST = "0" * 64


def case(case_id: str) -> GoldenCase:
    return answerable(case_id).model_copy(
        update={"question": f"question {case_id}", "expected_answer": f"ref {case_id}"}
    )


def dataset(tmp_path: Path, *cases: GoldenCase) -> GoldenDataset:
    return dataset_of(tmp_path, *cases, digest=NO_DIGEST)


def given(text: str, refused: bool = False) -> Answer:
    return Answer(text, () if refused else ("evidence",), refused)


class FakeAnswerer:
    def __init__(self, by_question: dict[str, Answer]) -> None:
        self._by_question = by_question
        self.asked: list[str] = []

    async def answer(self, question: str) -> Answer:
        self.asked.append(question)
        return self._by_question[question]


class FakeJudge:
    def __init__(self, by_answer: dict[str, AnswerMarks]) -> None:
        self._by_answer = by_answer
        self.samples: list[AnswerSample] = []

    async def judge(self, sample: AnswerSample) -> AnswerMarks:
        self.samples.append(sample)
        return self._by_answer[sample.answer]


async def test_the_means_are_over_the_judged_cases_and_hand_the_judge_what_it_reads(
    tmp_path: Path,
) -> None:
    # Arrange
    answerer = FakeAnswerer(
        {"question q001": given("a1"), "question q002": given("a2")}
    )
    judge = FakeJudge(
        {"a1": AnswerMarks(1.0, 0.5, 1.0), "a2": AnswerMarks(0.5, 0.25, 0.0)}
    )

    # Act
    report = await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), case("q002"))
    )

    # Assert
    assert [
        report.mean(m)
        for m in ("faithfulness", "answer_relevancy", "context_precision")
    ] == [
        pytest.approx(0.75),
        pytest.approx(0.375),
        pytest.approx(0.5),
    ]
    assert judge.samples[0] == AnswerSample(
        "question q001", "a1", ("evidence",), "ref q001"
    )


async def test_a_refused_answer_is_not_judged_and_is_left_out_of_every_mean(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer(
        {
            "question q001": given("a1"),
            "question q002": given(NOT_FOUND_TEXT, refused=True),
        }
    )
    judge = FakeJudge({"a1": AnswerMarks(0.5, 0.5, 0.5)})

    report = await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), case("q002"))
    )

    assert [score.case.id for score in report.refused] == ["q002"]
    assert [sample.question for sample in judge.samples] == ["question q001"]
    assert report.mean("faithfulness") == pytest.approx(0.5)


async def test_a_mark_the_judge_could_not_give_is_counted_and_not_turned_into_zero(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer(
        {"question q001": given("a1"), "question q002": given("a2")}
    )
    judge = FakeJudge(
        {"a1": AnswerMarks(1.0, None, 1.0), "a2": AnswerMarks(0.5, 0.5, 1.0)}
    )

    report = await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), case("q002"))
    )

    assert report.mean("faithfulness") == pytest.approx(0.75)
    assert report.mean("answer_relevancy") == pytest.approx(0.5)
    assert [score.case.id for score in report.not_scorable("answer_relevancy")] == [
        "q001"
    ]
    assert report.not_scorable("faithfulness") == ()


async def test_a_metric_without_any_mark_has_no_mean_and_the_others_still_do(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer({"question q001": given("a1")})
    judge = FakeJudge({"a1": AnswerMarks(1.0, None, None)})

    report = await AnswerScorer(answerer, judge).score(dataset(tmp_path, case("q001")))

    assert (report.mean("faithfulness"), report.mean("context_precision")) == (
        1.0,
        None,
    )


async def test_every_answer_refused_raises(tmp_path: Path) -> None:
    answerer = FakeAnswerer({"question q001": given(NOT_FOUND_TEXT, refused=True)})

    with pytest.raises(NothingToScoreError, match="1 of 1 were refused"):
        await AnswerScorer(answerer, FakeJudge({})).score(
            dataset(tmp_path, case("q001"))
        )


async def test_a_judge_that_gives_no_mark_at_all_raises_instead_of_reporting_n_a(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer({"question q001": given("a1")})
    judge = FakeJudge({"a1": AnswerMarks(None, None, None)})

    with pytest.raises(NothingToScoreError, match="no answer got a mark"):
        await AnswerScorer(answerer, judge).score(dataset(tmp_path, case("q001")))


async def test_a_dataset_without_an_answerable_case_raises(tmp_path: Path) -> None:
    with pytest.raises(NothingToScoreError, match="no answerable case"):
        await AnswerScorer(FakeAnswerer({}), FakeJudge({})).score(
            dataset(tmp_path, off_topic())
        )


async def test_not_answerable_cases_are_not_asked_and_are_counted(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer({"question q001": given("a1")})
    judge = FakeJudge({"a1": AnswerMarks(1.0, 1.0, 1.0)})

    report = await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), off_topic())
    )

    assert (answerer.asked, report.left_out) == (["question q001"], 1)


async def test_cases_are_asked_one_after_the_other_in_dataset_order(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer({f"question q00{n}": given(f"a{n}") for n in (1, 2, 3)})
    judge = FakeJudge({f"a{n}": AnswerMarks(1.0, 1.0, 1.0) for n in (1, 2, 3)})

    await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q003"), case("q001"), case("q002"))
    )

    assert answerer.asked == ["question q003", "question q001", "question q002"]


def chat_answerer(model: FakeModel, retriever: FakeRetriever) -> ChatAnswerer:
    return ChatAnswerer(
        ChatService(retriever, model, top_k=3, max_distance=0.5),
        GraphBuilder.build(),
        FakeGrader([True], max_retries=0),
        FakeReformulator(["unused"]),
    )


async def test_the_chat_answerer_joins_the_pieces_and_hands_over_the_chunk_texts() -> (
    None
):
    model = FakeModel(["Guards ", "decide."])

    answer = await chat_answerer(model, FakeRetriever([CHUNK])).answer("q")

    assert answer == Answer("Guards decide.", (CHUNK.content,), refused=False)


async def test_no_relevant_chunk_is_a_refusal_and_the_model_is_not_called() -> None:
    model = FakeModel(["never used"])

    answer = await chat_answerer(model, FakeRetriever([])).answer("q")

    assert (answer, model.calls) == (Answer(NOT_FOUND_TEXT, (), refused=True), [])


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(NOT_FOUND_TEXT, id="the exact words"),
        pytest.param("Not found in the docs.", id="a capital and a full stop"),
        pytest.param("  not found in the docs\n", id="spaces around"),
        pytest.param("*Not found in the docs.*", id="markdown emphasis"),
        pytest.param('"not found in the docs"', id="quotes"),
    ],
)
async def test_the_models_not_found_reply_is_a_refusal_that_keeps_its_contexts(
    reply: str,
) -> None:
    answer = await chat_answerer(FakeModel([reply]), FakeRetriever([CHUNK])).answer("q")

    assert (answer.refused, answer.contexts) == (True, (CHUNK.content,))


async def test_a_retrieval_error_is_not_swallowed() -> None:
    retriever = FakeRetriever([], error=RuntimeError("database down"))

    with pytest.raises(RuntimeError, match="database down"):
        await chat_answerer(FakeModel([]), retriever).answer("q")


async def test_the_report_gives_the_means_the_counts_and_the_cases_left_out(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer(
        {
            "question q001": given("a1"),
            "question q002": given("a2"),
            "question q003": given(NOT_FOUND_TEXT, refused=True),
        }
    )
    judge = FakeJudge(
        {"a1": AnswerMarks(1.0, None, 0.5), "a2": AnswerMarks(0.5, 0.5, 0.5)}
    )
    report = await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), case("q002"), case("q003"), off_topic("q009"))
    )

    text = AnswerReporter.render(report, ["chat model m"])

    assert text.splitlines() == [
        "chat model m",
        "asked 3 answerable cases (1 not answerable left out): 2 judged, 1 refused",
        "faithfulness = 0.7500 (2/2 scored)",
        "answer relevancy = 0.5000 (1/2 scored)",
        "context precision = 0.5000 (2/2 scored)",
        "refused (not judged):",
        "  q003 (concept): question q003",
        "no answer relevancy mark for:",
        "  q001: question q001",
    ]


async def test_the_progress_callback_is_called_after_each_case_with_the_count(
    tmp_path: Path,
) -> None:
    answerer = FakeAnswerer(
        {
            "question q001": given("a1"),
            "question q002": given(NOT_FOUND_TEXT, refused=True),
        }
    )
    judge = FakeJudge({"a1": AnswerMarks(1.0, 1.0, 1.0)})
    seen: list[tuple[int, int]] = []

    await AnswerScorer(answerer, judge).score(
        dataset(tmp_path, case("q001"), case("q002"), off_topic("q009")),
        on_case=lambda done, of: seen.append((done, of)),
    )

    assert seen == [(1, 2), (2, 2)]
