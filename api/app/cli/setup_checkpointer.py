"""`python -m app.cli --setup-checkpointer` (RAG-6.12, ADR-150): creates the four tables of the conversation checkpointer.

Run by the compose `migrate` service after `alembic upgrade head`; safe to run again.
"""

import asyncio
import sys

from app.config import Settings
from app.core.checkpointer import CheckpointerUnavailableError, setup_checkpoint_tables
from app.core.logging import configure_logging


def setup_checkpointer(settings: Settings) -> int:
    """Create or update the checkpoint tables. Returns the exit status; an error is one line naming its class."""
    configure_logging(settings.log_level)
    try:
        asyncio.run(setup_checkpoint_tables(settings))
    except CheckpointerUnavailableError as error:
        sys.stderr.write(f"the checkpoint tables could not be set up: {error}\n")
        return 1
    sys.stdout.write("checkpoint tables are ready\n")
    return 0
