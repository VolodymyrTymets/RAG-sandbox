"""Which markers a test gets, decided from its folder and the fixtures it uses (ADR-0029).

A pure function so it can be tested without running a collection; `tests/conftest.py` calls it from the collection hook.
"""

from collections.abc import Collection, Sequence
from pathlib import Path

LEVELS = {"unit", "integration", "e2e", "eval"}
INTEGRATION_AREAS = {"db", "http"}
# Any test that reaches the database requests one of these, directly or through `client`, `asgi_app` or `db_session`.
DATABASE_FIXTURES = {"database_url", "module_database_url", "unseeded_database_url"}
REDIS_FIXTURES = {"redis_target", "redis_settings"}


class UnplacedTestError(Exception):
    """A test lies outside tests/unit, tests/integration/{db,http} and tests/e2e."""


def markers_for(parts: tuple[str, ...], fixture_names: Collection[str]) -> list[str]:
    """`parts` is the test file's path under `tests/`, for example `("integration", "db", "test_x.py")`."""
    level = parts[0] if parts else ""
    if level not in LEVELS:
        raise UnplacedTestError(
            f"tests/{'/'.join(parts)} is not under tests/unit, tests/integration, tests/e2e or tests/eval"
        )
    markers = [level]
    if level == "integration":
        area = parts[1] if len(parts) > 2 else ""
        if area not in INTEGRATION_AREAS:
            raise UnplacedTestError(
                f"tests/{'/'.join(parts)} is not under tests/integration/db or tests/integration/http"
            )
        markers.append(area)
    # An eval test builds its own database (ADR-129), so `-m "not db and not redis"` leaves it out without a rule of its own.
    if level == "eval":
        markers.append("db")
    if DATABASE_FIXTURES & set(fixture_names) and "db" not in markers:
        markers.append("db")
    if REDIS_FIXTURES & set(fixture_names):
        markers.append("redis")
    return markers


def eval_requested(
    arguments: Sequence[str], invocation_dir: Path, eval_dir: Path
) -> bool:
    """True when a command-line argument is `eval_dir` or a path inside it (`tests/eval`, `tests/eval/test_x.py::test_y`).

    The eval tests are collected on a path and never on a `-m` expression: `-m db` or `-m "not e2e"` is true for a test that is
    marked `eval` and `db`, and would run the minutes-long ingestion by accident (ADR-129). An option is skipped, and so is the
    value of one that takes a separate argument unless it happens to be such a path, which only errs towards running it.
    """
    for argument in arguments:
        if argument.startswith("-"):
            continue
        target = (invocation_dir / argument.split("::")[0]).resolve()
        if target == eval_dir or eval_dir in target.parents:
            return True
    return False


def file_requested(arguments: Sequence[str], invocation_dir: Path, file: Path) -> bool:
    """True when a command-line argument names `file` itself (`tests/eval/test_x.py`, `tests/eval/test_x.py::test_y`), not only its folder.

    For a module that must not run in a full `pytest tests/eval` (RAG-6.4.a, ADR-140): a failed test of it would cost a full run its
    score entry (ADR-131).
    """
    for argument in arguments:
        if argument.startswith("-"):
            continue
        if (invocation_dir / argument.split("::")[0]).resolve() == file:
            return True
    return False
