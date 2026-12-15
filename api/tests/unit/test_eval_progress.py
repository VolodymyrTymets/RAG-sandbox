"""Progress (RAG-5.3): one short line per phase, with the time since the run started."""

from utils.eval.progress import Progress


def test_each_phase_is_one_line_with_the_seconds_since_the_start() -> None:
    # Arrange: a clock that advances by hand.
    now = [100.0]
    lines: list[str] = []
    progress = Progress(lines.append, clock=lambda: now[0])

    # Act
    progress.phase("database: connected")
    now[0] = 112.5
    progress.phase("ingestion: 20/193 files")

    # Assert
    assert [line.rstrip("\n") for line in lines] == [
        "[eval +   0.0s] database: connected",
        "[eval +  12.5s] ingestion: 20/193 files",
    ]
