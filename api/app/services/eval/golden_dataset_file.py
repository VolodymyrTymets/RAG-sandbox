"""Reads and writes the golden dataset file. Task: RAG-5.1 (ADR-127).

The file is pretty-printed with keys in model order and a final newline, so a hand edit (5.2) shows as a small diff.
"""

import json
import os
from pathlib import Path

from pydantic import ValidationError

from app.schemas.eval.golden_dataset import GoldenDataset

# Built from this file, as `export_openapi.OPENAPI_PATH` is: the working directory is `api/` under `uv --directory`.
GOLDEN_DATASET_PATH = (
    Path(__file__).resolve().parents[3] / "eval" / "golden_dataset.json"
)


class GoldenDatasetError(RuntimeError):
    """The file is missing, is not JSON, or does not match the schema. The message says which, never what the file holds."""


class GoldenDatasetFile:
    @staticmethod
    def render(dataset: GoldenDataset) -> str:
        return (
            json.dumps(dataset.model_dump(mode="json"), indent=2, ensure_ascii=False)
            + "\n"
        )

    @staticmethod
    def load(path: Path = GOLDEN_DATASET_PATH) -> GoldenDataset:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise GoldenDatasetError(
                f"cannot read the golden dataset at {path}"
            ) from error
        try:
            return GoldenDataset.model_validate_json(text)
        except ValidationError as error:
            # The count and the first location, not the values: a case holds docs text and questions (rule D8).
            first = error.errors()[0]["loc"]
            raise GoldenDatasetError(
                f"{path} is not a valid golden dataset: {error.error_count()} error(s), first at {list(first)}"
            ) from error

    @staticmethod
    def write(dataset: GoldenDataset, path: Path) -> None:
        """Writes to a temporary file in the same folder, then renames, so a failure never leaves a half-written file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(GoldenDatasetFile.render(dataset), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
