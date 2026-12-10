"""The corpus walk and the one event per file (RAG-3.2). The event bus is the fake; the files are real, in `tmp_path`."""

import hashlib
import stat
from pathlib import Path

import pytest
from utils.events import FakeEventPublisher

from app.core.events import EventBusUnavailableError
from app.schemas.embedding.document_events import DocumentAdded
from app.services.embedding.corpus_publisher import (
    CorpusMissingError,
    CorpusPublishError,
    CorpusPublisherService,
)

TOPIC = "document.added"
# sha256 of b"hello", computed outside this code.
HELLO_SHA256 = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"


def write(root: Path, name: str, content: bytes = b"hello") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def service(fake: FakeEventPublisher) -> CorpusPublisherService:
    return CorpusPublisherService(fake, TOPIC)


async def test_each_markdown_file_gives_one_event_with_its_path_and_sha256(
    tmp_path: Path,
) -> None:
    # Arrange
    write(tmp_path, "first-steps.md")
    write(tmp_path, "fundamentals/custom providers.md")
    write(tmp_path, "é/ü.md")
    fake = FakeEventPublisher()

    # Act
    sent = await service(fake).publish(tmp_path)

    # Assert
    assert sent == 3
    assert [(e.topic, e.key, e.event) for e in fake.events] == [
        (TOPIC, path, DocumentAdded(source_path=path, content_hash=HELLO_SHA256))
        for path in ["first-steps.md", "fundamentals/custom providers.md", "é/ü.md"]
    ]


async def test_the_hash_is_of_the_file_bytes(tmp_path: Path) -> None:
    # Arrange
    content = "# Title\n\nbody é\n".encode()
    write(tmp_path, "a.md", content)
    fake = FakeEventPublisher()

    # Act
    await service(fake).publish(tmp_path)

    # Assert
    (published,) = fake.events
    assert published.event == DocumentAdded(
        source_path="a.md", content_hash=hashlib.sha256(content).hexdigest()
    )


async def test_files_that_are_not_markdown_are_ignored(tmp_path: Path) -> None:
    # Arrange
    write(tmp_path, "a.md")
    write(tmp_path, "LICENSE")
    write(tmp_path, "data.json")
    write(tmp_path, "images/logo.png")
    fake = FakeEventPublisher()

    # Act
    await service(fake).publish(tmp_path)

    # Assert
    assert [e.key for e in fake.events] == ["a.md"]


async def test_events_are_sorted_by_path_so_a_run_is_repeatable(tmp_path: Path) -> None:
    # Arrange
    for name in ["b.md", "a/z.md", "a/b.md", "c.md"]:
        write(tmp_path, name)
    fake = FakeEventPublisher()

    # Act
    await service(fake).publish(tmp_path)

    # Assert
    assert [e.key for e in fake.events] == ["a/b.md", "a/z.md", "b.md", "c.md"]


async def test_a_symlinked_file_and_a_symlinked_folder_are_not_followed(
    tmp_path: Path,
) -> None:
    # Arrange
    outside = tmp_path / "outside"
    write(outside, "secret.md")
    corpus = tmp_path / "corpus"
    write(corpus, "real.md")
    (corpus / "link.md").symlink_to(outside / "secret.md")
    (corpus / "linked-folder").symlink_to(outside, target_is_directory=True)
    fake = FakeEventPublisher()

    # Act
    await service(fake).publish(corpus)

    # Assert
    assert [e.key for e in fake.events] == ["real.md"]


async def test_a_missing_folder_names_the_fetch_script_and_sends_nothing(
    tmp_path: Path,
) -> None:
    # Arrange
    fake = FakeEventPublisher()

    # Act
    with pytest.raises(CorpusMissingError, match=r"\./fetch-corpus\.sh"):
        await service(fake).publish(tmp_path / "nope")

    # Assert
    assert fake.events == []


async def test_the_topic_is_made_sure_of_once_before_the_first_event(
    tmp_path: Path,
) -> None:
    # Arrange
    write(tmp_path, "a.md")
    fake = FakeEventPublisher()

    # Act
    await service(fake).publish(tmp_path)

    # Assert
    assert fake.topics == [TOPIC]


async def test_a_missing_corpus_never_reaches_the_broker(tmp_path: Path) -> None:
    # Arrange
    fake = FakeEventPublisher()

    # Act
    with pytest.raises(CorpusMissingError):
        await service(fake).publish(tmp_path / "nope")

    # Assert
    assert fake.topics == []


async def test_an_unreachable_broker_fails_on_the_topic_before_any_event(
    tmp_path: Path,
) -> None:
    # Arrange
    write(tmp_path, "a.md")
    fake = FakeEventPublisher(unreachable=True)

    # Act / Assert
    with pytest.raises(EventBusUnavailableError, match="KAFKA_BOOTSTRAP_SERVERS"):
        await service(fake).publish(tmp_path)
    assert fake.events == []


async def test_an_empty_folder_names_the_fetch_script_and_sends_nothing(
    tmp_path: Path,
) -> None:
    # Arrange
    write(tmp_path, "data.json")
    fake = FakeEventPublisher()

    # Act
    with pytest.raises(CorpusMissingError, match=r"\./fetch-corpus\.sh"):
        await service(fake).publish(tmp_path)

    # Assert
    assert fake.events == []


async def test_a_broker_that_fails_after_two_of_five_reports_two_of_five(
    tmp_path: Path,
) -> None:
    # Arrange
    for number in range(5):
        write(tmp_path, f"{number}.md")
    fake = FakeEventPublisher(fail_after=2)

    # Act
    with pytest.raises(CorpusPublishError) as raised:
        await service(fake).publish(tmp_path)

    # Assert
    assert (raised.value.sent, raised.value.total) == (2, 5)
    assert "2 of 5 events acknowledged" in str(raised.value)
    assert [e.key for e in fake.events] == ["0.md", "1.md"]


async def test_a_broker_that_refuses_an_event_reports_the_reason_and_how_many_were_sent(
    tmp_path: Path,
) -> None:
    # Arrange
    for number in range(3):
        write(tmp_path, f"{number}.md")
    fake = FakeEventPublisher(
        fail_after=1, rejection="Kafka refused the request: MessageSizeTooLargeError"
    )

    # Act
    with pytest.raises(CorpusPublishError) as raised:
        await service(fake).publish(tmp_path)

    # Assert
    assert str(raised.value) == (
        "Kafka refused the request: MessageSizeTooLargeError; 1 of 3 events acknowledged"
    )


async def test_an_unreadable_file_reports_its_path_and_how_many_were_sent(
    tmp_path: Path,
) -> None:
    # Arrange
    for number in range(5):
        write(tmp_path, f"{number}.md")
    unreadable = tmp_path / "2.md"
    unreadable.chmod(0)
    fake = FakeEventPublisher()

    # Act
    try:
        with pytest.raises(CorpusPublishError) as raised:
            await service(fake).publish(tmp_path)
    finally:
        unreadable.chmod(stat.S_IRUSR | stat.S_IWUSR)

    # Assert
    assert "cannot read 2.md" in str(raised.value)
    assert "2 of 5 events acknowledged" in str(raised.value)
    assert isinstance(raised.value.__cause__, OSError)
    assert [e.key for e in fake.events] == ["0.md", "1.md"]


async def test_nothing_in_the_error_carries_the_file_content(tmp_path: Path) -> None:
    # Arrange
    write(tmp_path, "a.md", b"top secret body")
    fake = FakeEventPublisher(fail_after=0)

    # Act
    with pytest.raises(CorpusPublishError) as raised:
        await service(fake).publish(tmp_path)

    # Assert
    assert "top secret" not in str(raised.value)
