"""One piece of wording sent to a model, with a name and a version. Task: RAG-7.5 (ADR-154).

The wording of a prompt is a setting of an evaluation run (non-negotiable P2): rewording one without raising its `version` fails
`tests/unit/test_prompt_wording.py`, and a version above 1 of a prompt a full run uses is recorded in `scores.json` (`RunSettings.prompts`).
"""

import re
from dataclasses import dataclass

_NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")


@dataclass(frozen=True, slots=True)
class Prompt:
    """A template for `str.format`, the same call the classes made on their own strings before."""

    name: str
    version: int
    template: str

    def __post_init__(self) -> None:
        if _NAME.fullmatch(self.name) is None:
            raise ValueError(f"a prompt name is kebab-case, not {self.name!r}")
        if self.version < 1:
            raise ValueError(
                f"the version of {self.name} starts at 1, not {self.version}"
            )

    def format(self, **values: object) -> str:
        """The template with its placeholders filled; a placeholder with no value is a `KeyError`, as with `str.format`."""
        return self.template.format(**values)
