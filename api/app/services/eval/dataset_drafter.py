"""Drafts the golden dataset with the local chat model. Task: RAG-5.1 (ADR-127).

The model writes a question and an answer for each passage the picker chose, and a question for each of six fixed topics the
docs do not cover. Nothing here is a judgement of quality: the drafts are reviewed by hand in 5.2. The model is a small
protocol so tests need no Ollama. Nothing is logged but counts: a passage and a question are docs text and user-like text (D8).
"""

import logging
import re
from collections.abc import Callable, Sequence
from typing import Literal, Protocol

import httpx
from ollama import ResponseError
from pydantic import BaseModel, ValidationError

from app.schemas.eval.golden_dataset import GoldenCase, GoldenSource
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.eval.passage_picker import Passage

logger = logging.getLogger(__name__)

PROMPT_VERSION = "v1"
UnanswerableKind = Literal["out-of-docs", "off-topic"]
MAX_TRIES = 3
# A question that repeats this many words of the passage in a row copies it, and retrieval would find it by wording alone.
# Six was tried first and refused honest questions that carry a product name ("version 2 of the MCP TypeScript SDK").
COPY_WORDS = 8
# Kept short: the question must read like a person's, and a long one hides the topic.
_FORBIDDEN_WORDS = ("passage", "the text above", "the document above", "this excerpt")

OUT_OF_DOCS_TOPICS = (
    "a feature of another framework such as Spring Boot, Django or Rails that NestJS does not have",
    "the steps of one specific hosting provider's console or billing, not the framework",
    "an internal detail of NestJS's own source code that the documentation does not describe",
)
OFF_TOPIC_TOPICS = (
    "cooking or food",
    "world geography or history",
    "a greeting or small talk with an assistant",
)

_ANSWERABLE_PROMPT = (
    "You write test questions for a search system over the NestJS documentation.\n"
    "Read the passage. Write ONE question that a developer could ask and that this passage answers, "
    "and its answer, using only the passage.\n"
    "Rules:\n"
    "- Use your own words: do not copy phrases of the passage into the question.\n"
    "- The question must make sense on its own. Never mention 'the passage', 'the text' or 'the document'.\n"
    "- The answer is one to three sentences.\n"
    "- kind: 'factual' (a fact or a name), 'how-to' (how to do something) or 'concept' (what something is or why).\n\n"
    "Passage (from {where}):\n{content}\n"
)
_UNANSWERABLE_PROMPT = (
    "You write test questions for a search system over the NestJS documentation. "
    "Write ONE short question that a user could type about this topic: {topic}. "
    "It must make sense on its own and must not name the documentation."
)


class DraftReply(BaseModel):
    question: str
    answer: str
    kind: Literal["factual", "how-to", "concept"]


class QuestionReply(BaseModel):
    question: str


class StructuredModel(Protocol):
    """What `ChatOllama.with_structured_output(schema)` gives: `invoke(prompt)` returns an instance of the schema or a dict."""

    def invoke(self, prompt: str, /) -> object: ...


class DraftModelUnavailableError(RuntimeError):
    """The model server cannot be reached or refuses the request. The message names no passage and no question."""


class DraftRejectedError(RuntimeError):
    """The model gave no valid draft in `MAX_TRIES` tries. The message names the passage's file, never its text."""


class DatasetDrafter:
    def __init__(self, model_for: Callable[[type[BaseModel]], StructuredModel]) -> None:
        self._answerable = model_for(DraftReply)
        self._question = model_for(QuestionReply)

    @staticmethod
    def words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", text.lower())

    @staticmethod
    def copies_passage(question: str, passage: str) -> bool:
        """True when `COPY_WORDS` words of the question appear in a row, in the same order, in the passage."""
        question_words = DatasetDrafter.words(question)
        passage_text = " ".join(DatasetDrafter.words(passage))
        return any(
            " ".join(question_words[start : start + COPY_WORDS]) in passage_text
            for start in range(len(question_words) - COPY_WORDS + 1)
        )

    @staticmethod
    def _rejection(reply: DraftReply, passage: Passage) -> str | None:
        """Why the draft cannot be used, in words the model can act on, or None when it can."""
        question = reply.question.strip()
        if not question or not reply.answer.strip() or len(question) > 2000:
            return "the question or the answer was empty or too long"
        if any(word in question.lower() for word in _FORBIDDEN_WORDS):
            return "the question mentioned the passage or the text"
        if DatasetDrafter.copies_passage(question, passage.content):
            return f"the question copied {COPY_WORDS} or more words of the passage in a row"
        return None

    def _invoke(self, model: StructuredModel, prompt: str) -> object:
        try:
            return model.invoke(prompt)
        except (OSError, ResponseError, httpx.HTTPError) as error:
            # Not retried: a server that is down stays down, and three tries per passage would only wait three times as long.
            raise DraftModelUnavailableError(
                "the chat model cannot be reached: is Ollama running with the model pulled?"
            ) from error

    def draft_answerable(self, passage: Passage, case_id: str) -> GoldenCase:
        prompt = _ANSWERABLE_PROMPT.format(
            where=" > ".join((passage.source_path, *passage.headings)),
            content=passage.content,
        )
        asked = prompt
        for _try in range(MAX_TRIES):
            try:
                reply = DraftReply.model_validate(self._invoke(self._answerable, asked))
            except ValueError:
                # `ValidationError` is a `ValueError`. Its text would carry the model's reply, so only a fixed reason is kept (D8).
                reason = "the reply did not match the schema"
            else:
                rejected = self._rejection(reply, passage)
                if rejected is None:
                    try:
                        return GoldenCase(
                            id=case_id,
                            kind=reply.kind,
                            question=reply.question,
                            answerable=True,
                            expected_answer=reply.answer,
                            sources=[
                                GoldenSource(
                                    source_path=passage.source_path,
                                    headings=list(passage.headings),
                                    excerpt=passage.excerpt,
                                )
                            ],
                        )
                    except ValidationError:
                        # For example a NUL character in the reply. The error text would quote it, so it is not kept.
                        rejected = "the draft did not fit the case schema"
                reason = rejected
            # Temperature is 0, so the same prompt would give the same reply: the retry says what was wrong.
            asked = f"{prompt}\nYour last attempt was rejected because {reason}. Write a different question, in other words.\n"
        raise DraftRejectedError(
            f"no usable question after {MAX_TRIES} tries for {passage.source_path}"
        )

    def draft_unanswerable(
        self, topic: str, kind: UnanswerableKind, case_id: str
    ) -> GoldenCase:
        prompt = _UNANSWERABLE_PROMPT.format(topic=topic)
        for _try in range(MAX_TRIES):
            try:
                reply = QuestionReply.model_validate(
                    self._invoke(self._question, prompt)
                )
            except ValueError:
                continue
            question = reply.question.strip()
            if question and len(question) <= 2000:
                try:
                    return GoldenCase(
                        id=case_id,
                        kind=kind,
                        question=question,
                        answerable=False,
                        expected_answer=NOT_FOUND_TEXT,
                        sources=[],
                    )
                except ValidationError:
                    # As above: the error text would quote the model's reply.
                    continue
        raise DraftRejectedError(
            f"no usable question after {MAX_TRIES} tries for a {kind} topic"
        )

    def draft(self, passages: Sequence[Passage]) -> list[GoldenCase]:
        cases = [
            self.draft_answerable(passage, f"q{number:03d}")
            for number, passage in enumerate(passages, start=1)
        ]
        number = len(cases)
        groups: tuple[tuple[UnanswerableKind, tuple[str, ...]], ...] = (
            ("out-of-docs", OUT_OF_DOCS_TOPICS),
            ("off-topic", OFF_TOPIC_TOPICS),
        )
        for kind, topics in groups:
            for topic in topics:
                number += 1
                cases.append(self.draft_unanswerable(topic, kind, f"q{number:03d}"))
        logger.info("drafted %d cases", len(cases))
        return cases
