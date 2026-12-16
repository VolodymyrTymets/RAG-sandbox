"""Reads and writes the score history file. Task: RAG-5.4.a (ADR-131).

Pretty-printed with keys in model order and a final newline, so each run shows as one added block in a diff.
"""

import json
import os
from pathlib import Path

from pydantic import ValidationError

from app.schemas.eval.score_history import ScoreEntry, ScoreHistory

# Built from this file, as `GOLDEN_DATASET_PATH` is: the working directory is `api/` under `uv --directory`.
SCORE_HISTORY_PATH = Path(__file__).resolve().parents[3] / "eval" / "scores.json"


class ScoreHistoryError(RuntimeError):
    """The file is missing, is not JSON, or does not match the schema. The message says which and where."""


class ScoreHistoryFile:
    @staticmethod
    def render(history: ScoreHistory) -> str:
        return (
            json.dumps(history.model_dump(mode="json"), indent=2, ensure_ascii=False)
            + "\n"
        )

    @staticmethod
    def load(path: Path = SCORE_HISTORY_PATH) -> ScoreHistory:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise ScoreHistoryError(
                f"cannot read the score history at {path}"
            ) from error
        try:
            return ScoreHistory.model_validate_json(text)
        except ValidationError as error:
            first = error.errors()[0]["loc"]
            raise ScoreHistoryError(
                f"{path} is not a valid score history: {error.error_count()} error(s), first at {list(first)}"
            ) from error

    @staticmethod
    def append(entry: ScoreEntry, path: Path = SCORE_HISTORY_PATH) -> None:
        """Adds `entry` as the newest. It writes a temporary file in the same folder and renames it, so a failure keeps the old file.

        A missing or broken file raises: a history is never started again by accident.
        """
        history = ScoreHistoryFile.load(path)
        updated = ScoreHistory(entries=[*history.entries, entry])
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(ScoreHistoryFile.render(updated), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
