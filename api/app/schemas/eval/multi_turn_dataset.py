"""The multi-turn test set: follow-up questions that only make sense after earlier turns. Task: RAG-6.4 (ADR-139).

Same rules as the golden dataset (`golden_dataset.py`, ADR-127): a source is a file, a heading path and one line of text, found by the excerpt, never by a
chunk id. A case adds the `history` the chat would have stored. The set is separate from the golden dataset on purpose: that one is frozen (P2) and its
questions all stand alone. Whether a follow-up really needs its history is a person's judgement; nothing here checks for pronouns.
The module does no file I/O (`services/eval/multi_turn_dataset_file.py` reads the file) and imports nothing from `services/`.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.eval.golden_dataset import GoldenSource, Text

SCHEMA_VERSION: Literal[1] = 1
MAX_HISTORY_TURNS = 3


class _Strict(BaseModel):
    # An unknown key is a typo in a hand edit, not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


class HistoryTurn(_Strict):
    question: Annotated[Text, StringConstraints(max_length=2000)]
    answer: Text


class MultiTurnCase(_Strict):
    id: Annotated[str, StringConstraints(pattern=r"^m\d{3}$")]
    # The turns before the follow-up, oldest first.
    history: Annotated[
        list[HistoryTurn], Field(min_length=1, max_length=MAX_HISTORY_TURNS)
    ]
    # The follow-up: asked as the user would, with the history in mind.
    question: Annotated[Text, StringConstraints(max_length=2000)]
    expected_answer: Text
    # Exactly one, as an answerable case of the golden dataset.
    sources: list[GoldenSource]

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if len(self.sources) != 1:
            raise ValueError(f"case {self.id} needs 1 source, has {len(self.sources)}")
        return self


class MultiTurnMeta(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    # sha256 over the sorted `path:sha256` lines of the corpus, as in the golden dataset's meta.
    corpus_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    # False until a person has read every case.
    reviewed: bool
    note: str = ""


class MultiTurnDataset(_Strict):
    meta: MultiTurnMeta
    cases: Annotated[list[MultiTurnCase], Field(min_length=1)]

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [case.id for case in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("case ids must be unique")
        return self
