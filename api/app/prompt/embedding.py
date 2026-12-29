"""The prompts of ingestion: the entities of a chunk and the context of a chunk. Moved here by RAG-7.5 (ADR-154).

The version of each is part of a cache key (`EntityCache.key`, `ContextCache.key`): raise it whenever the wording, or the fixed part of the request, changes.
"""

from app.prompt.prompt import Prompt

# RAG-6.11 (ADR-149).
ENTITY_EXTRACT = Prompt(
    "entity-extract",
    1,
    "Extract a small knowledge graph from one passage of the NestJS documentation.\n"
    "List at most {entities} entities the passage is mainly about (concepts, decorators, classes, modules, packages, tools), as written in "
    "the docs, and at most {relations} relations between them. Do not invent any.\n"
    "Passage (file {path}):\n{text}",
)

# RAG-6.9 (ADR-146).
CONTEXT_WRITE = Prompt(
    "context-write",
    1,
    """<document>
{document}
</document>
Here is a chunk of the document:
<chunk>
{chunk}
</chunk>
Write one or two short sentences that say where this chunk sits in the document and what it is about, to improve search retrieval of the chunk. \
Answer only with those sentences.""",
)
