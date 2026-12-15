"""Fakes and fixtures for the golden dataset drafting tests (RAG-5.1)."""

from collections.abc import Callable
from pathlib import Path

import httpx
from pydantic import BaseModel

from app.services.eval.dataset_drafter import (
    DraftReply,
    QuestionReply,
    StructuredModel,
)

SENTENCE = "A provider is a class that Nest can inject as a dependency into other classes of the application."
BODY = (
    f"# Providers\n\n{SENTENCE}\n\n"
    + "The injector builds the graph of dependencies when the application starts.\n" * 6
)


def corpus_of(root: Path, count: int) -> Path:
    for number in range(count):
        (root / f"doc{number}.md").write_text(BODY, encoding="utf-8")
    return root


class FakeModel:
    """Answers `invoke` from a list, one reply per call; an `Exception` in the list is raised, the last reply repeats."""

    def __init__(self, replies: list[object]) -> None:
        self._replies = replies
        self.prompts: list[str] = []

    def invoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


GOOD_DRAFT = DraftReply(
    question="Which kind of object can the injector hand to another class?",
    answer="A provider.",
    kind="concept",
)
GOOD_QUESTION = QuestionReply(question="How long does bread dough need to rise?")


def provider_of(
    draft: FakeModel, question: FakeModel
) -> Callable[[type[BaseModel]], StructuredModel]:
    return lambda schema: draft if schema is DraftReply else question


def good_provider() -> Callable[[type[BaseModel]], StructuredModel]:
    return provider_of(FakeModel([GOOD_DRAFT]), FakeModel([GOOD_QUESTION]))


REFUSED = httpx.ConnectError("refused")
