"""The docs sections self-query can pick from, read from the stored documents. Task: RAG-6.6 (ADR-143).

Read per search from the live documents, so the sections cannot drift from what is searched. The session is this class's own and closes
before the model is asked.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ServiceUnavailableError
from app.models import Document
from app.services.retrievals.self_query.extractor import ROOT

logger = logging.getLogger(__name__)

# What "Postgres is down" looks like here, as in `RetrievalService`: anything wider would hide a configuration bug.
_DATABASE_DOWN = (OperationalError, InterfaceError, OSError, TimeoutError)


class SectionsReading(Protocol):
    """What `SelfQueryPlanning` needs of the sections; tests pass a fake with the same member."""

    async def extract(self) -> Mapping[str, Sequence[str]]: ...


class SectionsExtractor:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @staticmethod
    def group_pages(paths: Sequence[str]) -> dict[str, list[str]]:
        """The pages of each section, from `documents.source_path`: the top folder names the section; a top-level file has none."""
        sections: dict[str, list[str]] = {}
        for path in paths:
            folder, slash, rest = path.partition("/")
            name, page = (folder, rest) if slash else (ROOT, path)
            sections.setdefault(name, []).append(page.removesuffix(".md"))
        return sections

    async def extract(self) -> dict[str, list[str]]:
        """The sections of the live documents with their pages. Postgres being unreachable is a 503."""
        statement = (
            select(Document.source_path)
            .where(Document.deleted.is_(False))
            .order_by(Document.source_path)
        )
        try:
            async with self._session_factory() as session:
                paths = (await session.execute(statement)).scalars().all()
        except _DATABASE_DOWN as error:
            logger.warning("database is down: %s", type(error).__name__)
            raise ServiceUnavailableError from error
        return self.group_pages(paths)
