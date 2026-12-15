"""Progress (RAG-5.3): one short line per phase, with the time since the run started."""

import io

from utils.eval.progress import Progress


def test_each_phase_is_one_line_with_the_seconds_since_the_start() -> None:
    # Arrange: a clock that advances by hand.
    now = [100.0]
    stream = io.StringIO()
    progress = Progress(stream, clock=lambda: now[0])

    # Act
    progress.phase("database: connected")
    now[0] = 112.5
    progress.phase("ingestion: 20/193 files")

    # Assert
    assert stream.getvalue().splitlines() == [
        "[eval +   0.0s] database: connected",
        "[eval +  12.5s] ingestion: 20/193 files",
    ]
