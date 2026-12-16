"""The Ragas judge of the eval test: gives an answer its three marks with the local chat model. Task: RAG-5.4 (ADR-130).

Ragas lives only here, in a test helper, so `app/` does not import it and the unit tests of the scorer need no Ragas. `tests/conftest.py` sets
`RAGAS_DO_NOT_TRACK` before any test module imports this one (P1). The model and the embeddings are always passed in: Ragas' own default is a
cloud model, which the project never calls. The legacy `single_turn_ascore` API is used because it takes the repo's own LangChain clients; Ragas
deprecates it for 1.0, and this file is the only place that would change (spike: `docs/features/RAG-5.4/verification.md`).
"""

import math
from typing import Protocol

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from ragas import SingleTurnSample
from ragas.embeddings import LangchainEmbeddingsWrapper
from ragas.exceptions import LLMDidNotFinishException, RagasOutputParserException
from ragas.llms import LangchainLLMWrapper
from ragas.metrics import (
    Faithfulness,
    LLMContextPrecisionWithReference,
    ResponseRelevancy,
)

from app.services.eval.answer_scorer import AnswerMarks, AnswerSample

# What the 8B judge does wrong that is about one case, not about the setup: a reply that is not the JSON Ragas asked for, or one that was cut off.
# Anything else (a dead host, a missing model, a bug) is not a missing mark and propagates (D5).
_UNSCORABLE = (RagasOutputParserException, LLMDidNotFinishException)


class MarkScorer(Protocol):
    """What the judge needs of a Ragas metric."""

    async def single_turn_ascore(
        self, sample: SingleTurnSample, callbacks: None = None
    ) -> float: ...


class RagasJudge:
    def __init__(
        self,
        faithfulness: MarkScorer,
        answer_relevancy: MarkScorer,
        context_precision: MarkScorer,
    ) -> None:
        self._faithfulness = faithfulness
        self._answer_relevancy = answer_relevancy
        self._context_precision = context_precision

    @classmethod
    def local(cls, chat_model: BaseChatModel, embeddings: Embeddings) -> RagasJudge:
        """The three metrics on a local chat model (the judge) and local embeddings (answer relevancy compares questions)."""
        llm = LangchainLLMWrapper(chat_model)
        return cls(
            Faithfulness(llm=llm),
            ResponseRelevancy(
                llm=llm, embeddings=LangchainEmbeddingsWrapper(embeddings)
            ),
            LLMContextPrecisionWithReference(llm=llm),
        )

    @staticmethod
    async def mark(scorer: MarkScorer, sample: SingleTurnSample) -> float | None:
        """One mark, or None when this case cannot be scored: a NaN, or a reply of the judge that Ragas could not read."""
        try:
            value = await scorer.single_turn_ascore(sample)
        except _UNSCORABLE:
            return None
        return None if math.isnan(value) else float(value)

    async def judge(self, sample: AnswerSample) -> AnswerMarks:
        ragas_sample = SingleTurnSample(
            user_input=sample.question,
            response=sample.answer,
            retrieved_contexts=list(sample.contexts),
            reference=sample.reference,
        )
        # One after the other: the judge and the chat share one Ollama on a 16 GB machine (P4).
        return AnswerMarks(
            faithfulness=await self.mark(self._faithfulness, ragas_sample),
            answer_relevancy=await self.mark(self._answer_relevancy, ragas_sample),
            context_precision=await self.mark(self._context_precision, ragas_sample),
        )
