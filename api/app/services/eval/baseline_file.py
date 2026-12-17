"""Reads and writes the run 0 file. Task: RAG-5.6 (ADR-133).

Pretty-printed with keys in model order and a final newline, as the score history is, so a change shows as one block in a diff.
"""

import json
import os
from pathlib import Path

from pydantic import ValidationError

from app.schemas.eval.baseline import Baseline

# Built from this file, as `SCORE_HISTORY_PATH` is: the working directory is `api/` under `uv --directory`.
BASELINE_PATH = Path(__file__).resolve().parents[3] / "eval" / "baseline.json"


class BaselineError(RuntimeError):
    """The file is missing, is not JSON, or does not match the schema. The message says which and where."""


class BaselineFile:
    @staticmethod
    def render(baseline: Baseline) -> str:
        return (
            json.dumps(baseline.model_dump(mode="json"), indent=2, ensure_ascii=False)
            + "\n"
        )

    @staticmethod
    def load(path: Path = BASELINE_PATH) -> Baseline:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            raise BaselineError(f"cannot read the baseline at {path}") from error
        try:
            return Baseline.model_validate_json(text)
        except ValidationError as error:
            first = error.errors()[0]["loc"]
            raise BaselineError(
                f"{path} is not a valid baseline: {error.error_count()} error(s), first at {list(first)}"
            ) from error

    @staticmethod
    def write(baseline: Baseline, path: Path = BASELINE_PATH) -> None:
        """Writes `baseline` to `path`, replacing what is there. It writes a temporary file in the same folder and renames it, so a failure keeps the old file.

        Whether replacing is allowed is the caller's decision: run 0 is frozen (P2), and the command that freezes it asks for `--force`.
        """
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(BaselineFile.render(baseline), encoding="utf-8")
            temporary.replace(path)
        except OSError as error:
            raise BaselineError(f"cannot write the baseline at {path}") from error
        finally:
            temporary.unlink(missing_ok=True)
