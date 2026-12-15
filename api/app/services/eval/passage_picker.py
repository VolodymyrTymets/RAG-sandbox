"""Picks the passages the golden dataset is drafted from. Task: RAG-5.1 (ADR-127).

One chunk from each of N files, chosen by a seeded hash order so the same corpus and seed give the same passages.
Reading is synchronous: the command is one short-lived process with no event loop to block.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from app.schemas.eval.golden_dataset import MAX_EXCERPT_LENGTH, MIN_EXCERPT_LENGTH
from app.services.embedding.chunking import ChunkDraft, MarkdownChunker
from app.services.embedding.corpus_publisher import CorpusPublisherService

MIN_CHUNK_LENGTH = 300
_FENCE = "```"


class NotEnoughPassagesError(RuntimeError):
    """Fewer files have an eligible passage than were asked for."""


@dataclass(frozen=True)
class Passage:
    source_path: str
    chunk_index: int
    headings: tuple[str, ...]
    content: str
    # One line found verbatim in the file and in `content` (the chunker rewrites line breaks, so longer spans do not survive).
    excerpt: str


class PassagePicker:
    def __init__(self, chunker: MarkdownChunker) -> None:
        self._chunker = chunker

    @staticmethod
    def prose_lines(text: str) -> list[str]:
        """The lines outside fenced code blocks, as written."""
        lines: list[str] = []
        in_code = False
        for line in text.splitlines():
            if line.lstrip().startswith(_FENCE):
                in_code = not in_code
            elif not in_code:
                lines.append(line)
        return lines

    @staticmethod
    def is_code_only(content: str) -> bool:
        prose = [
            line
            for line in PassagePicker.prose_lines(content)
            if line.strip() and not line.lstrip().startswith("#")
        ]
        return not prose

    @staticmethod
    def excerpt_candidates(draft: ChunkDraft, file_lines: set[str]) -> list[str]:
        """Unindented prose lines of 80 to 300 characters that are in the chunk and, as written, in the file."""
        # The chunker ends the lines it joins with two spaces, so the trailing space is dropped before the line is compared.
        return [
            line
            for line in (
                raw.rstrip() for raw in PassagePicker.prose_lines(draft.content)
            )
            if line == line.lstrip()
            and MIN_EXCERPT_LENGTH <= len(line) <= MAX_EXCERPT_LENGTH
            # A sentence: it starts with a letter or an inline-code backtick and ends with sentence punctuation. Code
            # outside a fence and table or list lines do not.
            and (line[0].isalpha() or line[0] == "`")
            and line[-1] in ".!?:"
            and line in file_lines
        ]

    @staticmethod
    def corpus_digest(corpus_dir: Path) -> str:
        """sha256 over the sorted `path:sha256` lines of the corpus, so a changed corpus shows in the dataset's meta."""
        lines = [
            f"{file.source_path}:{hashlib.sha256(file.path.read_bytes()).hexdigest()}\n"
            for file in CorpusPublisherService.list_corpus(corpus_dir)
        ]
        return hashlib.sha256("".join(lines).encode()).hexdigest()

    @staticmethod
    def _rank(seed: int, key: str) -> int:
        return int.from_bytes(hashlib.sha256(f"{seed}:{key}".encode()).digest()[:8])

    def eligible(self, source_path: str, text: str) -> list[Passage]:
        file_lines = set(text.splitlines())
        passages: list[Passage] = []
        for draft in self._chunker.chunk(source_path, text):
            if len(draft.content) < MIN_CHUNK_LENGTH or self.is_code_only(
                draft.content
            ):
                continue
            passages.extend(
                Passage(
                    source_path, draft.chunk_index, draft.headings, draft.content, line
                )
                for line in self.excerpt_candidates(draft, file_lines)[:1]
            )
        return passages

    def pick(self, corpus_dir: Path, count: int, seed: int) -> list[Passage]:
        by_file: dict[str, list[Passage]] = {}
        for file in CorpusPublisherService.list_corpus(corpus_dir):
            passages = self.eligible(
                file.source_path, file.path.read_text(encoding="utf-8")
            )
            if passages:
                by_file[file.source_path] = passages
        if len(by_file) < count:
            raise NotEnoughPassagesError(
                f"{len(by_file)} corpus files have an eligible passage, {count} are needed"
            )
        # Ranked by a hash of the seed and the path, not by `random`: the picks are for a fixed dataset, not for secrets, and
        # a hash order does not change with the Python version (the linter's S311 rule would need an exemption otherwise).
        chosen = sorted(by_file, key=lambda path: self._rank(seed, path))[:count]
        return [
            passages[self._rank(seed, f"{path}#choice") % len(passages)]
            for path in sorted(chosen)
            for passages in [by_file[path]]
        ]
