"""Which part of its file a chunk is shown with, and the context the local model writes for it. Task: RAG-6.9 (ADR-146).

The window is fixed, not centred on the chunk: the chunks of one window share the start of their prompt, which Ollama then reads only once.
The values below are constants and not settings because a cached context is only valid for the ones it was written with: each is part of the
cache key (`context_cache.py`) and of an eval run's recorded settings.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.context_model import ContextCompleting

# Raise it whenever the prompt or the fixed part of the request body (`core/context_model.py`: temperature, thinking) changes.
PROMPT_VERSION = 1
# Characters of a file the model sees; a shorter file is shown whole.
WINDOW_SIZE = 40_000
NUM_CTX = 16_384
NUM_PREDICT = 150
# How much of a chunk is searched for in its file.
_SEARCH_PREFIX = 200

_PROMPT = """<document>
{document}
</document>
Here is a chunk of the document:
<chunk>
{chunk}
</chunk>
Write one or two short sentences that say where this chunk sits in the document and what it is about, to improve search retrieval of the chunk. \
Answer only with those sentences."""


@dataclass(frozen=True)
class Window:
    # The offset of the window in the file, in characters.
    start: int
    text: str


@dataclass(frozen=True)
class Places:
    # One offset in the file per chunk, in the order the chunks were given.
    offsets: list[int]
    # Chunks that were not found and took the place of the one before.
    missed: int


class ContextWindows:
    @staticmethod
    def place(text: str, chunks: Sequence[str]) -> Places:
        """Where each chunk starts in `text`; `chunks` must be every chunk of the file in reading order, so a resumed build places them alike.

        Whitespace is ignored on both sides: the chunker strips the indentation of every line (ADR-118), so a chunk with code is not a
        substring of its file.
        """
        positions = [index for index, char in enumerate(text) if not char.isspace()]
        flat = "".join(text[index] for index in positions)
        previous = 0
        missed = 0
        offsets: list[int] = []
        for chunk in chunks:
            found = flat.find("".join(chunk[:_SEARCH_PREFIX].split()), previous)
            if found < 0:
                first_line = chunk.strip().split("\n", 1)[0]
                found = flat.find("".join(first_line.split()), previous)
            if found < 0:
                found = previous
                missed += 1
            previous = found
            offsets.append(positions[found] if positions else 0)
        return Places(offsets, missed)

    @staticmethod
    def at(text: str, offset: int, size: int = WINDOW_SIZE) -> Window:
        """The window that holds the character at `offset`."""
        start = offset // size * size if len(text) > size else 0
        return Window(start, text[start : start + size])


class BlankContextError(Exception):
    """The model answered nothing twice. A blank context would index the chunk as it was, unnoticed."""


class ContextWriter:
    def __init__(self, model: ContextCompleting) -> None:
        self._model = model

    async def release(self) -> None:
        """Free what the model holds for the prompts written so far (`ContextModel.unload`)."""
        await self._model.unload()

    async def write(self, window: Window, chunk: str) -> str:
        prompt = _PROMPT.format(document=window.text, chunk=chunk)
        for _attempt in range(2):
            context = (await self._model.complete(prompt)).strip()
            if context:
                return context
        raise BlankContextError("the model answered with no context twice")
