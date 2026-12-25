"""The knowledge graph of an eval run, built from the entity cache into the run's own Neo4j. Task: RAG-6.11 (ADR-149).

Never the model: an eval run that extracted entities itself would take a day and word them anew (as for the contexts, ADR-146). A chunk with no
entry in the cache stops the run at once, naming `--build-graph`.
"""

from pathlib import Path

from sqlalchemy import func, select

from app.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.graph_db import create_graph_driver
from app.models import Chunk, Document
from app.services.embedding.entity_cache import DEFAULT_CACHE_PATH, EntityCache
from app.services.embedding.graph_builder import GraphBuilder, GraphSummary
from app.services.embedding.knowledge_graph import KnowledgeGraph


class EvalGraph:
    @staticmethod
    async def build(
        settings: Settings, cache_path: Path = DEFAULT_CACHE_PATH
    ) -> tuple[GraphSummary, int]:
        """Builds the graph of the live chunks of `settings`' database from the cache; returns the summary and the live chunk count."""
        engine = create_engine(settings)
        driver = create_graph_driver(settings)
        assert engine is not None, "the run has no database"
        assert driver is not None, "the run has no Neo4j (NEO4J_URI, NEO4J_PASSWORD)"
        try:
            factory = create_session_factory(engine)
            builder = GraphBuilder(
                factory,
                KnowledgeGraph(driver),
                EntityCache(cache_path),
                extractor=None,
                model=settings.ollama_llm_model,
            )
            summary = await builder.build()
            async with factory() as session:
                live = await session.scalar(
                    select(func.count(Chunk.id))
                    .join(Document, Document.id == Chunk.document_id)
                    .where(Chunk.deleted.is_(False), Document.deleted.is_(False))
                )
            return summary, int(live or 0)
        finally:
            await driver.close()
            await engine.dispose()
