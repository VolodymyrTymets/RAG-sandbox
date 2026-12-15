"""Fixtures for the golden dataset review tests (RAG-5.2): a temporary corpus and the cases that point into it."""

from pathlib import Path

from app.schemas.eval.golden_dataset import GoldenCase, GoldenDataset, GoldenMeta
from app.services.chat.chat_prompt import NOT_FOUND_TEXT
from app.services.eval.passage_picker import PassagePicker

EXCERPT = "A provider is a class that Nest can inject as a dependency into other classes of the application."
FILLER = "The injector builds the graph of dependencies when the application starts.\n"
FILE_TEXT = f"# Providers\n\n{EXCERPT}\n\n{FILLER * 6}\n# Modules\n\nA module groups providers.\n"


def corpus_with(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def answerable(
    case_id: str = "q001", *, path: str = "p.md", excerpt: str = EXCERPT
) -> GoldenCase:
    return GoldenCase.model_validate(
        {
            "id": case_id,
            "kind": "concept",
            "question": "What is a provider?",
            "answerable": True,
            "expected_answer": "A class Nest can inject.",
            "sources": [
                {"source_path": path, "headings": ["Providers"], "excerpt": excerpt}
            ],
        }
    )


def off_topic(case_id: str = "q002") -> GoldenCase:
    return GoldenCase.model_validate(
        {
            "id": case_id,
            "kind": "off-topic",
            "question": "How long does bread dough need to rise?",
            "answerable": False,
            "expected_answer": NOT_FOUND_TEXT,
            "sources": [],
        }
    )


def dataset_of(
    corpus: Path, *cases: GoldenCase, digest: str | None = None
) -> GoldenDataset:
    return GoldenDataset(
        meta=GoldenMeta(
            chat_model="m",
            seed=1,
            prompt_version="v1",
            corpus_digest=digest or PassagePicker.corpus_digest(corpus),
            reviewed=False,
        ),
        cases=list(cases),
    )
