"""One line per phase of an eval run, written past pytest's capture so a run of minutes is not silent. Task: RAG-5.3 (ADR-129).

A phase is a short sentence with no document text, question or credential (rule D8): settings, a database name and address, counts.
"""

import sys
import time
from collections.abc import Callable
from typing import TextIO


class Progress:
    def __init__(
        self,
        stream: TextIO | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        # `sys.__stderr__` is the real terminal; `sys.stderr` is replaced by pytest's capture while a fixture or a test runs.
        self._stream = stream or sys.__stderr__ or sys.stderr
        self._clock = clock
        self._start = clock()

    def phase(self, message: str) -> None:
        elapsed = self._clock() - self._start
        self._stream.write(f"[eval +{elapsed:6.1f}s] {message}\n")
        self._stream.flush()
