"""The golden dataset file: questions with expected answers and the passage each answer comes from. Task: RAG-5.1 (ADR-127).

A source is a file, a heading path and one line of text (the excerpt), never a chunk id or a `chunk_index`: those change with
every re-ingest and every chunking change (ADR-121). 5.3 matches a retrieved chunk by whether it contains the excerpt.
The module does no file I/O (`services/eval/golden_dataset_file.py` reads the file) and imports nothing from `services/`.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SCHEMA_VERSION: Literal[1] = 1
# One line of the chunk, long enough to be specific and short enough to survive the chunker's rewriting of line breaks.
MIN_EXCERPT_LENGTH = 80
MAX_EXCERPT_LENGTH = 300
ANSWERABLE_KINDS = ("factual", "how-to", "concept")
UNANSWERABLE_KINDS = ("out-of-docs", "off-topic")

# No NUL (it ends up in text columns elsewhere) and trimmed, so a question of spaces is empty and refused.
_NO_NUL = r"^[^\x00]*$"
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=_NO_NUL)
]


class _Strict(BaseModel):
    # An unknown key is a typo in a hand edit (5.2), not something to ignore.
    model_config = ConfigDict(extra="forbid", frozen=True)


class GoldenSource(_Strict):
    # Relative to the corpus folder with `/` separators, as `documents.source_path` (ADR-112).
    source_path: Annotated[
        str, StringConstraints(min_length=1, pattern=r"^[^\x00]+\.md$")
    ]
    # Outermost first, its own last; empty before the first heading (as `ChunkDraft.headings`).
    headings: list[str]
    # One unindented line found verbatim in the file and in the chunk it was picked from.
    excerpt: Annotated[
        str,
        StringConstraints(
            min_length=MIN_EXCERPT_LENGTH,
            max_length=MAX_EXCERPT_LENGTH,
            pattern=r"^[^\x00\r\n]*$",
        ),
    ]


class GoldenCase(_Strict):
    id: Annotated[str, StringConstraints(pattern=r"^q\d{3}$")]
    kind: Literal["factual", "how-to", "concept", "out-of-docs", "off-topic"]
    question: Annotated[Text, StringConstraints(max_length=2000)]
    answerable: bool
    expected_answer: Text
    sources: list[GoldenSource]

    @model_validator(mode="after")
    def _sources_follow_answerable(self) -> Self:
        if self.answerable and self.kind not in ANSWERABLE_KINDS:
            raise ValueError(f"an answerable case cannot be of kind {self.kind}")
        if not self.answerable and self.kind not in UNANSWERABLE_KINDS:
            raise ValueError(f"a not-answerable case cannot be of kind {self.kind}")
        # A question the docs answer has exactly one source (multi-file questions are out of scope for 5.1).
        expected = 1 if self.answerable else 0
        if len(self.sources) != expected:
            raise ValueError(
                f"case {self.id} needs {expected} source(s), has {len(self.sources)}"
            )
        return self


class GoldenMeta(_Strict):
    schema_version: Literal[1] = SCHEMA_VERSION
    chat_model: Text
    seed: int
    prompt_version: Text
    # sha256 over the sorted `path:sha256` lines of the corpus, so a changed corpus is visible.
    corpus_digest: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    # False until the hand review of 5.2 is done.
    reviewed: bool
    note: str = Field(
        default="The passages are picked from the seed; the model's wording of a question or answer can differ between runs.",
    )


class GoldenDataset(_Strict):
    meta: GoldenMeta
    cases: Annotated[list[GoldenCase], Field(min_length=1)]

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [case.id for case in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("case ids must be unique")
        return self
