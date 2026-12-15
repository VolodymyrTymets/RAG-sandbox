"""RagasJudge (RAG-5.4, ADR-130): which failures of a metric are a missing mark and which stop the run, with fake metrics.

In the eval level because ragas is in the `eval` group, which the default sync (and CI) leaves out: run with `uv --directory api run --group eval pytest tests/eval`.
"""

import os

import pytest
from ragas import SingleTurnSample
from ragas.exceptions import LLMDidNotFinishException, RagasOutputParserException
from utils.eval.ragas_judge import RagasJudge

from app.services.eval.answer_scorer import AnswerMarks, AnswerSample

SAMPLE = AnswerSample("a question", "an answer", ("one", "two"), "a reference")


class FakeMetric:
    """A Ragas metric that returns `value` or raises `error`, and remembers the sample it was given."""

    def __init__(
        self,
        value: float = 0.5,
        error: BaseException | type[BaseException] | None = None,
    ) -> None:
        self.value = value
        self.error = error
        self.samples: list[SingleTurnSample] = []

    async def single_turn_ascore(
        self, sample: SingleTurnSample, callbacks: None = None
    ) -> float:
        self.samples.append(sample)
        if self.error is not None:
            raise self.error
        return self.value


def test_ragas_may_not_send_usage_data_once_the_judge_is_imported() -> None:
    # Ragas posts to its own server unless this is "true" (P1); tests/conftest.py sets it before any test module imports Ragas.
    assert os.environ["RAGAS_DO_NOT_TRACK"] == "true"


async def test_each_mark_comes_from_its_own_metric_and_the_sample_is_the_ragas_one() -> (
    None
):
    faithfulness, relevancy, precision = (
        FakeMetric(0.1),
        FakeMetric(0.2),
        FakeMetric(0.3),
    )

    marks = await RagasJudge(faithfulness, relevancy, precision).judge(SAMPLE)

    assert marks == AnswerMarks(0.1, 0.2, 0.3)
    assert faithfulness.samples == [
        SingleTurnSample(
            user_input="a question",
            response="an answer",
            retrieved_contexts=["one", "two"],
            reference="a reference",
        )
    ]


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(RagasOutputParserException, id="a reply Ragas could not parse"),
        pytest.param(LLMDidNotFinishException, id="a reply that was cut off"),
    ],
)
# The class, not an instance: Ragas builds its message itself and declares the constructor without types.
async def test_a_reply_the_judge_got_wrong_is_a_missing_mark_for_that_metric_only(
    error: type[Exception],
) -> None:
    judge = RagasJudge(FakeMetric(error=error), FakeMetric(0.4), FakeMetric(0.6))

    assert await judge.judge(SAMPLE) == AnswerMarks(None, 0.4, 0.6)


async def test_a_nan_is_a_missing_mark_and_not_a_zero() -> None:
    judge = RagasJudge(FakeMetric(float("nan")), FakeMetric(0.4), FakeMetric(0.6))

    assert await judge.judge(SAMPLE) == AnswerMarks(None, 0.4, 0.6)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ConnectionError("localhost:1 refused"), id="a dead host"),
        pytest.param(RuntimeError("a bug"), id="any other error"),
    ],
)
async def test_an_error_that_is_not_about_one_reply_stops_the_run(
    error: Exception,
) -> None:
    judge = RagasJudge(FakeMetric(0.1), FakeMetric(error=error), FakeMetric(0.3))

    with pytest.raises(type(error), match=str(error)):
        await judge.judge(SAMPLE)
