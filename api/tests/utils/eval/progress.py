"""One line per phase of an eval run, so a run of minutes is not silent. Task: RAG-5.3 (ADR-129).

A phase is a short sentence with no document text, question or credential (rule D8): settings, a database name and address, counts.
Where the line goes is the caller's: pytest captures everything a fixture writes, so the eval test hands in a writer that suspends capture.
"""

import sys
import time
from collections.abc import Callable


def write_to_stderr(line: str) -> None:
    sys.stderr.write(line)
    sys.stderr.flush()


class Progress:
    def __init__(
        self,
        write: Callable[[str], None] = write_to_stderr,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._write = write
        self._clock = clock
        self._start = clock()

    def phase(self, message: str) -> None:
        elapsed = self._clock() - self._start
        self._write(f"[eval +{elapsed:6.1f}s] {message}\n")
