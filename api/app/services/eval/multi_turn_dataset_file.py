"""Reads the multi-turn dataset file. Task: RAG-6.4 (ADR-139).

Read-only: the file is written by hand (it is not drafted by a model), so there is no writer.
"""

from pathlib import Path

from pydantic import ValidationError

from app.schemas.eval.multi_turn_dataset import MultiTurnDataset

# Built from this file, as `GOLDEN_DATASET_PATH` is: the working directory is `api/` under `uv --directory`.
MULTI_TURN_DATASET_PATH = (
    Path(__file__).resolve().parents[3] / "eval" / "multi_turn_dataset.json"
)


class MultiTurnDatasetError(RuntimeError):
    """The file is missing, is not JSON, or does not match the schema. The message says which, never what the file holds."""


class MultiTurnDatasetFile:
    @staticmethod
    def load(path: Path = MULTI_TURN_DATASET_PATH) -> MultiTurnDataset:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise MultiTurnDatasetError(
                f"cannot read the multi-turn dataset at {path}"
            ) from error
        try:
            return MultiTurnDataset.model_validate_json(text)
        except ValidationError as error:
            # The count and the first location, not the values (rule D8).
            first = error.errors()[0]["loc"]
            raise MultiTurnDatasetError(
                f"{path} is not a valid multi-turn dataset: {error.error_count()} error(s), first at {list(first)}"
            ) from error
