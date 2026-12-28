"""`--setup-checkpointer` (RAG-6.12): the exit status and the line it prints. No database."""

import pytest

from app.cli import main, setup_checkpointer
from app.core.checkpointer import CheckpointerUnavailableError


def test_it_says_the_tables_are_ready_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def made(_settings: object) -> None:
        return None

    monkeypatch.setattr(setup_checkpointer, "setup_checkpoint_tables", made)

    assert main(["--setup-checkpointer"]) == 0
    assert capsys.readouterr().out == "checkpoint tables are ready\n"


def test_a_database_that_is_down_is_one_line_with_the_class_of_the_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def down(_settings: object) -> None:
        raise CheckpointerUnavailableError("OperationalError")

    monkeypatch.setattr(setup_checkpointer, "setup_checkpoint_tables", down)

    assert main(["--setup-checkpointer"]) == 1
    assert (
        capsys.readouterr().err
        == "the checkpoint tables could not be set up: OperationalError\n"
    )


def test_without_a_database_url_it_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "")

    assert main(["--setup-checkpointer"]) == 1
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_check_does_not_go_with_it(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--setup-checkpointer", "--check"])
    assert "--check only goes with --export-openapi" in capsys.readouterr().err
