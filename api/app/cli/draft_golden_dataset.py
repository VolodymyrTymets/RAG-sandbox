"""`python -m app.cli --draft-golden-dataset` (RAG-5.1, ADR-127)."""

import os
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from app.config import Settings
from app.core.llm import CloudTracingError, create_chat_model, forbid_cloud_tracing
from app.schemas.eval.golden_dataset import GoldenDataset, GoldenMeta
from app.services.embedding.chunking import MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusMissingError
from app.services.eval.dataset_drafter import (
    PROMPT_VERSION,
    DatasetDrafter,
    DraftModelUnavailableError,
    DraftRejectedError,
    StructuredModel,
)
from app.services.eval.golden_dataset_file import write_golden_dataset
from app.services.eval.passage_picker import (
    NotEnoughPassagesError,
    PassagePicker,
    corpus_digest,
)

ANSWERABLE_COUNT = 40
DEFAULT_SEED = 20261215

ModelProvider = Callable[[type[BaseModel]], StructuredModel]


def ollama_models(settings: Settings) -> ModelProvider:
    # Temperature 0 so the wording varies as little as it can between runs; the model server is the local Ollama (P1).
    chat = create_chat_model(settings, temperature=0)
    return lambda schema: chat.with_structured_output(schema)


def draft_golden_dataset(
    settings: Settings,
    out: Path,
    seed: int = DEFAULT_SEED,
    *,
    force: bool = False,
    count: int = ANSWERABLE_COUNT,
    model_factory: Callable[[Settings], ModelProvider] = ollama_models,
) -> int:
    """Picks `count` passages, drafts the cases, writes `out` once all are valid. Returns the exit status; an error is one line on stderr."""
    try:
        # Before any LangChain client exists: this command hands it the text of the docs (rule P1).
        forbid_cloud_tracing(os.environ)
    except CloudTracingError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    if out.exists() and not force:
        # The dataset is a frozen input of every evaluation run (P2): it is replaced on purpose only.
        sys.stderr.write(f"{out} exists: pass --force to replace it\n")
        return 1
    try:
        picker = PassagePicker(
            MarkdownChunker(size=settings.chunk_size, overlap=settings.chunk_overlap)
        )
        passages = picker.pick(settings.corpus_dir, count, seed)
        digest = corpus_digest(settings.corpus_dir)
        cases = DatasetDrafter(model_factory(settings)).draft(passages)
    except (
        OSError,
        UnicodeDecodeError,
        CorpusMissingError,
        NotEnoughPassagesError,
        DraftModelUnavailableError,
        DraftRejectedError,
    ) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    dataset = GoldenDataset(
        meta=GoldenMeta(
            chat_model=settings.ollama_llm_model,
            seed=seed,
            prompt_version=PROMPT_VERSION,
            corpus_digest=digest,
            reviewed=False,
        ),
        cases=cases,
    )
    try:
        write_golden_dataset(dataset, out)
    except OSError as error:
        sys.stderr.write(f"cannot write {out}: {error.strerror or error}\n")
        return 1
    answerable = sum(case.answerable for case in cases)
    sys.stdout.write(
        f"drafted {answerable} answerable and {len(cases) - answerable} not-answerable cases to {out}\n"
    )
    return 0
