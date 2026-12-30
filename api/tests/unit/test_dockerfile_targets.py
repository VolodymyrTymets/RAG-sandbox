"""The shape of the API image's `production` target (RAG-8.1, ADR-155). Reads `api/Dockerfile`; no Docker."""

import re
from dataclasses import dataclass
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[2] / "Dockerfile"


@dataclass(frozen=True)
class Stage:
    parent: str
    instructions: list[str]


def stages() -> dict[str, Stage]:
    """Each stage by name: its parent and its instructions, with `\\` continuation lines joined."""
    text = re.sub(r"\\\n\s*", " ", DOCKERFILE.read_text())
    found: dict[str, Stage] = {}
    current: Stage | None = None
    for line in text.splitlines():
        match = re.match(r"FROM\s+(\S+)\s+AS\s+(\S+)", line, re.IGNORECASE)
        if match:
            current = Stage(parent=match.group(1), instructions=[])
            found[match.group(2)] = current
        elif current is not None and line.strip() and not line.startswith("#"):
            current.instructions.append(line.strip())
    return found


def test_the_production_target_builds_on_base_and_serves() -> None:
    production = stages()["production"]

    assert production.parent == "base"
    assert "ENV APP_ENV=production" in production.instructions
    assert production.instructions[-1] == 'CMD ["api"]'


def test_the_stages_it_builds_on_install_no_dev_group_and_copy_no_tests() -> None:
    for name in ("base", "production"):
        instructions = stages()[name].instructions
        syncs = [line for line in instructions if "uv sync" in line]
        assert all("--no-dev" in line for line in syncs), name
        assert not any(
            " tests" in line or "COPY . " in line for line in instructions
        ), name
    assert any("uv sync" in line for line in stages()["base"].instructions)
