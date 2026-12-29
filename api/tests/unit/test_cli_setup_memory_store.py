"""`--setup-memory-store` (RAG-6.13): the exit status and the line it prints. No database."""

import pytest

from app.cli import main, setup_memory_store
from app.core.memory_store import MemoryStoreUnavailableError


def test_it_says_the_tables_are_ready_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        setup_memory_store, "setup_memory_store_tables", lambda _s: None
    )

    assert main(["--setup-memory-store"]) == 0
    assert capsys.readouterr().out == "memory store tables are ready\n"


def test_a_database_that_is_down_is_one_line_with_the_class_of_the_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def down(_settings: object) -> None:
        raise MemoryStoreUnavailableError("OperationalError")

    monkeypatch.setattr(setup_memory_store, "setup_memory_store_tables", down)

    assert main(["--setup-memory-store"]) == 1
    assert (
        capsys.readouterr().err
        == "the memory store tables could not be set up: OperationalError\n"
    )


def test_without_a_database_url_it_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "")

    assert main(["--setup-memory-store"]) == 1
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_check_does_not_go_with_it(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--setup-memory-store", "--check"])
    assert "--check only goes with --export-openapi" in capsys.readouterr().err
