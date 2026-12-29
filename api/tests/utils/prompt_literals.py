"""Finds the prompts of `app/prompt/` and the prompt wording left in other modules of `app/`. Task: RAG-7.5 (ADR-154)."""

import ast
import importlib
import pkgutil
import string
from pathlib import Path

import app.prompt
from app.prompt.prompt import Prompt

APP = Path(app.__file__ or "").parent
# A literal segment this long is wording, not punctuation.
LONG_SEGMENT = 20
# Labels too short for the rule above that reach a model, matched as a whole string constant or f-string segment.
SHORT_LABELS = frozenset(
    {
        "(none)",
        "(none yet)",
        "User:",
        "User: ",
        "Assistant:",
        "\nAssistant: ",
        "\n\nContext:\n",
        "Conversation:\n",
        "Follow-up question",
        "Question",
    }
)


class PromptLiterals:
    @staticmethod
    def prompts() -> list[Prompt]:
        """Every `Prompt` at module level of `app.prompt`, once each (a `Prompt` imported into another module is the same object)."""
        found: dict[int, Prompt] = {}
        for info in pkgutil.iter_modules(app.prompt.__path__):
            module = importlib.import_module(f"app.prompt.{info.name}")
            for value in vars(module).values():
                if isinstance(value, Prompt):
                    found[id(value)] = value
        return sorted(found.values(), key=lambda prompt: prompt.name)

    @staticmethod
    def segments(prompt: Prompt) -> list[str]:
        """The wording of a template between its placeholders, as the model receives it."""
        return [
            literal
            for literal, _field, _spec, _conversion in string.Formatter().parse(
                prompt.template
            )
            if literal
        ]

    @staticmethod
    def constants(path: Path) -> list[str]:
        """Every string constant of a module, including the literal parts of f-strings."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        ]

    @classmethod
    def leftovers(cls, app_root: Path = APP) -> list[str]:
        """`module: wording` for each prompt text found outside `app/prompt/` under `app_root`."""
        long_segments = {
            segment
            for prompt in cls.prompts()
            for segment in cls.segments(prompt)
            if len(segment) >= LONG_SEGMENT
        }
        found: list[str] = []
        for path in sorted(app_root.rglob("*.py")):
            relative = path.relative_to(app_root)
            if relative.parts[0] == "prompt":
                continue
            for constant in cls.constants(path):
                if constant in SHORT_LABELS:
                    found.append(f"{relative}: {constant!r}")
                found.extend(
                    f"{relative}: {segment[:50]!r}"
                    for segment in long_segments
                    if segment in constant
                )
        return found
