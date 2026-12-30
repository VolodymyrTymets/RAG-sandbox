"""The shape of the API image's `production` target (RAG-8.1, ADR-155). Reads `api/Dockerfile`; no Docker."""

import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parents[2] / "Dockerfile"


def stages() -> dict[str, str]:
    """Each stage's lines by name; a stage runs from its `FROM ... AS name` to the next `FROM`."""
    found: dict[str, str] = {}
    name = ""
    for line in DOCKERFILE.read_text().splitlines():
        match = re.match(r"FROM\s+\S+\s+AS\s+(\S+)", line, re.IGNORECASE)
        if match:
            name = match.group(1)
            found[name] = ""
        elif name:
            found[name] += line + "\n"
    return found


def test_the_production_target_exists_and_serves() -> None:
    production = stages()["production"]

    assert "ENV APP_ENV=production" in production
    assert production.rstrip().endswith('CMD ["api"]')


def test_the_stages_it_builds_on_install_no_dev_group_and_copy_no_tests() -> None:
    for name in ("base", "production"):
        instructions = [
            line
            for line in stages()[name].splitlines()
            if line.startswith(("RUN", "COPY"))
        ]
        syncs = [line for line in instructions if "uv sync" in line]
        assert syncs or name == "production"
        assert all("--no-dev" in line for line in syncs), name
        assert not any(" tests" in line for line in instructions), name
