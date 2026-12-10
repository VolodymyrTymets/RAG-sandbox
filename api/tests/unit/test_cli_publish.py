"""`python -m app.cli --publish-corpus` (RAG-3.2): the exit status, what it prints, and that `--export-openapi` still works."""

from pathlib import Path

import pytest
from utils.events import FakeEventPublisher

from app.cli import main
from app.cli.publish_corpus import run_corpus_events
from app.config import Settings


def corpus_of(root: Path, count: int) -> Path:
    for number in range(count):
        (root / f"{number}.md").write_text("# page\n", encoding="utf-8")
    return root


def settings_for(corpus: Path) -> Settings:
    return Settings(corpus_dir=corpus)


async def test_it_prints_the_count_and_the_topic_and_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventPublisher()

    # Act
    status = await run_corpus_events(settings_for(corpus_of(tmp_path, 2)), fake)

    # Assert
    captured = capsys.readouterr()
    assert (status, captured.out, captured.err) == (
        0,
        "published 2 events to document.added\n",
        "",
    )
    assert [e.key for e in fake.events] == ["0.md", "1.md"]
    assert fake.closed is True


async def test_a_missing_corpus_is_one_line_naming_the_fetch_script_and_touches_no_broker(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventPublisher()

    # Act
    status = await run_corpus_events(settings_for(tmp_path / "nope"), fake)

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert "./fetch-corpus.sh" in captured.err
    assert fake.topics == []
    assert fake.closed is True


async def test_an_unreachable_broker_is_one_line_naming_the_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventPublisher(unreachable=True)

    # Act
    status = await run_corpus_events(settings_for(corpus_of(tmp_path, 2)), fake)

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert captured.err.count("\n") == 1
    assert "KAFKA_BOOTSTRAP_SERVERS" in captured.err
    assert fake.closed is True


async def test_a_broker_that_dies_part_way_says_how_many_were_acknowledged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventPublisher(fail_after=2)

    # Act
    status = await run_corpus_events(settings_for(corpus_of(tmp_path, 5)), fake)

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.out == ""
    assert "2 of 5 events acknowledged" in captured.err


async def test_a_broker_that_refuses_the_topic_is_one_line_with_the_reason_not_an_outage_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    fake = FakeEventPublisher(
        fail_after=0,
        rejection="Kafka refused the request: TopicAuthorizationFailedError",
    )

    # Act
    status = await run_corpus_events(settings_for(corpus_of(tmp_path, 2)), fake)

    # Assert
    captured = capsys.readouterr()
    assert status == 1
    assert captured.err == (
        "Kafka refused the request: TopicAuthorizationFailedError; "
        "0 of 2 events acknowledged\n"
    )


def test_main_reads_the_corpus_folder_and_the_topic_from_the_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    monkeypatch.setenv("CORPUS_DIR", str(corpus_of(tmp_path, 3)))
    monkeypatch.setenv("KAFKA_DOCUMENT_ADDED_TOPIC", "other.topic")
    fake = FakeEventPublisher()

    # Act
    status = main(["--publish-corpus"], bus_factory=lambda _settings: fake)

    # Assert
    assert status == 0
    assert capsys.readouterr().out == "published 3 events to other.topic\n"
    assert {e.topic for e in fake.events} == {"other.topic"}


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--check"],
        ["--export-openapi", "--publish-corpus"],
        ["--publish-corpus", "--check"],
    ],
    ids=["no command", "check alone", "both commands", "check with publish"],
)
def test_a_wrong_combination_of_options_is_a_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(argv)

    assert raised.value.code == 2


def test_export_openapi_check_still_passes_on_the_committed_file() -> None:
    # The contract did not change: no route was added (AC7).
    assert main(["--export-openapi", "--check"]) == 0
