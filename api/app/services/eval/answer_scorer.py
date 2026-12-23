"""Scores the chat's answers against the golden dataset (`AnswerScorer`) and writes the report (`AnswerReporter`): faithfulness, answer relevancy and context precision. Task: RAG-5.4 (ADR-130).

An answer comes from the real chat path (`ChatAnswerer`: `ChatService.retrieve` with `RETRIEVAL_MAX_DISTANCE`, then `stream_answer`), and a judge gives it
its marks. The judge is handed in, so this module holds no model and no Ragas: the same code scores a fake in a unit test and the local model in the eval test
(`tests/utils/eval/ragas_judge.py`). A refused answer ("not found in the docs") is not judged: nothing was claimed, so there is nothing to be faithful to (ADR-130).
A mark the judge could not give is `None`, left out of that metric's mean and counted, never turned into 0 (D5).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from langgraph.graph.state import CompiledStateGraph

from app.graph.graph import GraphBuilder
from app.graph.state import ChunksEvent, RAGState, TurnContext
from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset
from app.services.chat.chat import ChatService
from app.services.eval.retrieval_scorer import NothingToScoreError
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrading
from app.services.retrievals.corrective.query_reformulator import QueryReformulating

# The three metrics, as the names of the fields of `AnswerMarks`; the order of the report.
METRICS = ("faithfulness", "answer_relevancy", "context_precision")


@dataclass(frozen=True)
class Answer:
    text: str
    # The text of each chunk the model was given, in the prompt's order; empty when nothing relevant was found.
    contexts: tuple[str, ...]
    refused: bool


class Answerer(Protocol):
    async def answer(self, question: str) -> Answer: ...


@dataclass(frozen=True)
class AnswerSample:
    """What the judge reads: the question, the answer, the evidence the model had, and the expected answer."""

    question: str
    answer: str
    contexts: tuple[str, ...]
    reference: str


@dataclass(frozen=True)
class AnswerMarks:
    """Each mark is 0 to 1, or None when the judge could not give it for this case."""

    faithfulness: float | None
    answer_relevancy: float | None
    context_precision: float | None


class AnswerJudge(Protocol):
    async def judge(self, sample: AnswerSample) -> AnswerMarks: ...


@dataclass(frozen=True)
class AnswerScore:
    case: GoldenCase
    answer: Answer
    # None for a refused answer: it was not given to the judge.
    marks: AnswerMarks | None


@dataclass(frozen=True)
class AnswerReport:
    scores: tuple[AnswerScore, ...]
    # Cases the docs cannot answer: not asked and in no score.
    left_out: int

    @property
    def refused(self) -> tuple[AnswerScore, ...]:
        return tuple(score for score in self.scores if score.marks is None)

    @property
    def judged(self) -> tuple[AnswerScore, ...]:
        return tuple(score for score in self.scores if score.marks is not None)

    def values(self, metric: str) -> tuple[float, ...]:
        """The marks given for `metric`, one per judged case that has one."""
        found = (getattr(score.marks, metric) for score in self.judged if score.marks)
        return tuple(value for value in found if value is not None)

    def mean(self, metric: str) -> float | None:
        """The mean of the marks given; None, not 0, when there is none."""
        values = self.values(metric)
        return sum(values) / len(values) if values else None

    def not_scorable(self, metric: str) -> tuple[AnswerScore, ...]:
        return tuple(
            score
            for score in self.judged
            if score.marks is not None and getattr(score.marks, metric) is None
        )


class ChatAnswerer:
    """The answers of the app: the chat service as `POST /chat/stream` uses it, without the HTTP and without storing the turn."""

    def __init__(
        self,
        chat: ChatService,
        graph: CompiledStateGraph[RAGState, TurnContext, RAGState, RAGState],
        grader: ChunkGrading,
        reformulator: QueryReformulating,
    ) -> None:
        self._chat = chat
        self._graph = graph
        self._grader = grader
        self._reformulator = reformulator

    async def answer(self, question: str) -> Answer:
        """A down model or database raises `ServiceUnavailableError`, as in the chat; nothing here catches it."""
        # The turn graph, as the route runs it (ADR-148): with `CHAT_CORRECTIVE` off the grader accepts every search, so run 0's path is unchanged.
        context = TurnContext(self._chat, self._grader, self._reformulator)
        chunks: list[RetrievedChunk] = []
        pieces: list[str] = []
        async for event in GraphBuilder.run(self._graph, question, [], context):
            if isinstance(event, ChunksEvent):
                chunks = event.chunks
            else:
                pieces.append(event.text)
        text = "".join(pieces)
        # The chat's own rule (ADR-122): with chunks given, an answer that lists no source is a "not found" answer.
        refused = not chunks or not self._chat.sources(text, chunks)
        return Answer(text, tuple(chunk.content for chunk in chunks), refused)


class AnswerScorer:
    def __init__(self, answerer: Answerer, judge: AnswerJudge) -> None:
        self._answerer = answerer
        self._judge = judge

    async def score(
        self,
        dataset: GoldenDataset,
        on_case: Callable[[int, int], None] | None = None,
    ) -> AnswerReport:
        """Asks and judges one case after the other, so the order and the load are the same every run.

        `on_case(done, of)` is called after each case, so a run of half an hour can say how far it is.

        Raises `NothingToScoreError` when no case got a single mark: a judge that is wrong or a chat that refuses everything is a
        failed run, not a report of "n/a".
        """
        answerable = [case for case in dataset.cases if case.answerable]
        if not answerable:
            raise NothingToScoreError("the dataset has no answerable case")
        scores = []
        for done, case in enumerate(answerable, start=1):
            answer = await self._answerer.answer(case.question)
            if answer.refused:
                scores.append(AnswerScore(case, answer, None))
            else:
                sample = AnswerSample(
                    case.question, answer.text, answer.contexts, case.expected_answer
                )
                judged = await self._judge.judge(sample)
                scores.append(AnswerScore(case, answer, judged))
            if on_case is not None:
                on_case(done, len(answerable))
        report = AnswerReport(tuple(scores), len(dataset.cases) - len(answerable))
        if all(report.mean(metric) is None for metric in METRICS):
            raise NothingToScoreError(
                f"no answer got a mark: {len(report.refused)} of {len(scores)} were refused, the rest were not scorable"
            )
        return report


class AnswerReporter:
    @staticmethod
    def render(report: AnswerReport, header: Sequence[str] = ()) -> str:
        """The report as text: the settings, the three means with how many marks each rests on, and every case left out of one."""
        judged = len(report.judged)
        out = [*header]
        out.append(
            f"asked {len(report.scores)} answerable cases ({report.left_out} not answerable left out): "
            f"{judged} judged, {len(report.refused)} refused"
        )
        for metric in METRICS:
            mean = report.mean(metric)
            shown = "n/a" if mean is None else f"{mean:.4f}"
            out.append(
                f"{metric.replace('_', ' ')} = {shown} ({len(report.values(metric))}/{judged} scored)"
            )
        if report.refused:
            out.append("refused (not judged):")
            out += [
                f"  {score.case.id} ({score.case.kind}): {score.case.question}"
                for score in report.refused
            ]
        for metric in METRICS:
            missing = report.not_scorable(metric)
            if missing:
                out.append(f"no {metric.replace('_', ' ')} mark for:")
                out += [
                    f"  {score.case.id}: {score.case.question}" for score in missing
                ]
        return "\n".join(out) + "\n"
