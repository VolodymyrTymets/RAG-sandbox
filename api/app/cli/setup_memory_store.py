"""`python -m app.cli --setup-memory-store` (RAG-6.13, ADR-151): creates the four tables of the long-term memory store.

Run by the compose `migrate` service after `--setup-checkpointer`; safe to run again.
"""

import sys

from app.config import Settings
from app.core.logging import configure_logging
from app.core.memory_store import MemoryStoreUnavailableError, setup_memory_store_tables


def setup_memory_store(settings: Settings) -> int:
    """Create the memory store's tables. Returns the exit status; an error is one line naming its class."""
    configure_logging(settings.log_level)
    try:
        setup_memory_store_tables(settings)
    except MemoryStoreUnavailableError as error:
        sys.stderr.write(f"the memory store tables could not be set up: {error}\n")
        return 1
    sys.stdout.write("memory store tables are ready\n")
    return 0
