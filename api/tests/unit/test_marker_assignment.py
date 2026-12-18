"""The markers a test gets from its folder and its fixtures (ADR-0029)."""

from pathlib import Path

import pytest
from utils.markers import (
    UnplacedTestError,
    eval_requested,
    file_requested,
    markers_for,
)


@pytest.mark.parametrize(
    ("parts", "fixtures", "expected"),
    [
        (("unit", "test_a.py"), [], ["unit"]),
        (("integration", "db", "test_a.py"), ["db_session"], ["integration", "db"]),
        (("integration", "http", "test_a.py"), [], ["integration", "http"]),
        (
            ("integration", "http", "test_a.py"),
            ["client", "asgi_app", "module_database_url", "database_url"],
            ["integration", "http", "db"],
        ),
        (("e2e", "test_a.py"), ["redis_settings"], ["e2e", "redis"]),
        (("e2e", "test_a.py"), ["unseeded_database_url"], ["e2e", "db"]),
        (("eval", "test_a.py"), [], ["eval", "db"]),
    ],
    ids=[
        "unit",
        "integration-db",
        "integration-http-without-database",
        "integration-http-with-database",
        "e2e-with-redis",
        "e2e-with-database",
        "eval-is-always-db",
    ],
)
def test_markers_follow_the_folder_and_the_fixtures(
    parts: tuple[str, ...], fixtures: list[str], expected: list[str]
) -> None:
    # Arrange: the path and fixture names are the parameters.

    # Act
    markers = markers_for(parts, fixtures)

    # Assert
    assert markers == expected


@pytest.mark.parametrize(
    "parts",
    [
        ("test_a.py",),
        ("other", "test_a.py"),
        ("integration", "test_a.py"),
        ("integration", "other", "test_a.py"),
    ],
    ids=["tests-root", "unknown-folder", "integration-root", "unknown-area"],
)
def test_a_test_outside_the_four_folders_is_refused(parts: tuple[str, ...]) -> None:
    # Act
    with pytest.raises(UnplacedTestError, match="is not under"):
        # Assert: the call itself raises.
        markers_for(parts, [])


EVAL_DIR = Path("/repo/api/tests/eval")


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ([], False),
        (["tests"], False),
        (["tests/unit"], False),
        (["-m", "eval"], False),
        (["-m", "db"], False),
        (["-m", "not e2e", "tests/unit/test_a.py"], False),
        (["tests/eval"], True),
        (["tests/eval/"], True),
        (["tests/eval/test_x.py"], True),
        (["tests/eval/test_x.py::test_y", "-q"], True),
        (["-q", "/repo/api/tests/eval"], True),
        (["tests/evaluation"], False),
    ],
    ids=[
        "no-argument",
        "whole-tests-folder",
        "unit-folder",
        "marker-eval-alone",
        "marker-db",
        "marker-not-e2e",
        "eval-folder",
        "eval-folder-slash",
        "eval-file",
        "eval-node-id",
        "absolute-path",
        "similar-name",
    ],
)
def test_eval_tests_are_collected_only_on_a_path_into_their_folder(
    arguments: list[str], expected: bool
) -> None:
    # Act
    requested = eval_requested(arguments, Path("/repo/api"), EVAL_DIR)

    # Assert
    assert requested is expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["tests/eval"], False),
        ([], False),
        (["tests/eval/test_eval_search.py"], False),
        (["tests/eval/test_eval_multi_turn.py"], True),
        (["tests/eval/test_eval_multi_turn.py::test_x", "-q"], True),
        (["-q", "/repo/api/tests/eval/test_eval_multi_turn.py"], True),
        (["-m", "eval", "tests/eval"], False),
    ],
    ids=[
        "folder",
        "no-argument",
        "another-file",
        "the-file",
        "node-id",
        "absolute-path",
        "marker-and-folder",
    ],
)
def test_a_module_for_one_file_runs_only_when_that_file_is_named(
    arguments: list[str], expected: bool
) -> None:
    requested = file_requested(
        arguments,
        Path("/repo/api"),
        Path("/repo/api/tests/eval/test_eval_multi_turn.py"),
    )

    assert requested is expected
