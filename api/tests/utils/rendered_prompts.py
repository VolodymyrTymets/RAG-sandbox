"""The text each prompt of the app sends to a model, for fixed inputs that reach every branch of the code that assembles it. Task: RAG-7.5 (ADR-154).

`tests/unit/test_prompt_wording.py` compares each case with its file in `tests/unit/golden_prompts/`, written from the app's own strings before RAG-7.5
moved them to `app/prompt/` and never changed by that move (non-negotiable P2). A model here never answers: it records the prompt and raises
`PromptSeen`, which no class under test catches.
"""

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime

from pydantic import BaseModel

from app.graph.memory.summarize.utils.summary_writer import SummaryWriter
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.services.chat.chat_history.chat_memory import StoredTurn
from app.services.chat.chat_prompt import build_messages
from app.services.chat.long_term_memory.memory_extractor import MemoryExtractor
from app.services.chat.long_term_memory.memory_recall import Memory
from app.services.embedding.context_writer import ContextWriter, Window
from app.services.embedding.entity_extractor import EntityExtractor
from app.services.eval.dataset_drafter import DatasetDrafter, DraftReply
from app.services.eval.passage_picker import Passage
from app.services.retrievals.chunks import RetrievedChunk
from app.services.retrievals.corrective.chunk_grader import ChunkGrader
from app.services.retrievals.corrective.query_reformulator import QueryReformulator
from app.services.retrievals.graph_rag.question_entities import QuestionEntityExtractor
from app.services.retrievals.hyde.passage import HypotheticalPassage
from app.services.retrievals.multi_query.query_expander import QueryExpander
from app.services.retrievals.query_rewriting.query_rewriter import QueryRewriter
from app.services.retrievals.self_query.extractor import SectionExtractor

QUESTION = "How do I apply a guard to a single controller?"
TURNS = [
    StoredTurn("What is a guard?", "A guard decides whether a request is handled."),
    StoredTurn("Can it read the request?", "y" * 1500),
]
MEMORY_TEXTS = ["The user works with Prisma.", "The user prefers short answers."]
BUDGET = PromptBudget(
    num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
)
PASSAGE = Passage(
    source_path="guards.md",
    chunk_index=2,
    headings=("Guards", "Binding guards"),
    content="Guards determine whether a given request will be handled by the route handler or not, depending on certain conditions.",
    excerpt="Guards determine whether a given request will be handled",
)
COPIED = "Guards determine whether a given request will be handled by the route handler"


class PromptSeen(Exception):
    """Raised by the recording models once they hold the prompt, so the class under test stops before it reads a reply."""


class RecordingModel:
    """A model that records the prompts it is given and never answers."""

    def __init__(self, replies: Sequence[object] = ()) -> None:
        self._replies = list(replies)
        self.prompts: list[str] = []

    def _next(self, prompt: str) -> object:
        self.prompts.append(prompt)
        if len(self.prompts) > len(self._replies):
            raise PromptSeen
        return self._replies[len(self.prompts) - 1]

    async def ainvoke(self, prompt: str, /) -> object:
        return self._next(prompt)

    def invoke(self, prompt: str, /) -> object:
        return self._next(prompt)

    async def complete(self, prompt: str) -> str:
        self._next(prompt)
        raise AssertionError("unreachable: a recording model has no replies")

    async def unload(self) -> None:
        return None


class RenderedPrompts:
    """One async method per case, named `_<case>`; `render` runs one."""

    CASES = (
        "chat_answer_with_headings",
        "chat_answer_without_headings",
        "chat_answer_no_chunk",
        "rewrite_turns",
        "rewrite_summary_and_turns",
        "rewrite_summary_only",
        "rewrite_memories_and_turns",
        "rewrite_memories_only",
        "rewrite_memories_summary_and_turns",
        "multi_query",
        "hyde",
        "self_query",
        "self_query_root_section",
        "chunk_grader",
        "chunk_grader_without_headings",
        "chunk_grader_long_chunk",
        "query_reformulator",
        "question_entities",
        "entity_extractor",
        "context_writer",
        "summary_write",
        "summary_write_first",
        "memory_extract",
        "memory_extract_no_memory",
        "draft_answerable",
        "draft_unanswerable",
        "draft_retry_schema_reply",
        "draft_retry_empty_question",
        "draft_retry_mentions_passage",
        "draft_retry_copies_passage",
        "draft_retry_case_schema",
    )

    @classmethod
    async def render(cls, case: str) -> str:
        step: Callable[[], Awaitable[str]] = getattr(cls, f"_{case}")
        return await step()

    @staticmethod
    def chunk(
        headings: tuple[str, ...] = ("Guards",), content: str = "Use @UseGuards()."
    ) -> RetrievedChunk:
        return RetrievedChunk("c1", "guards.md", headings, content, 0.2)

    @staticmethod
    async def _seen(call: Callable[[RecordingModel], Awaitable[object]]) -> str:
        model = RecordingModel()
        try:
            await call(model)
        except PromptSeen:
            return model.prompts[0]
        raise AssertionError("the class under test never asked the model")

    @staticmethod
    def _messages(chunks: Sequence[RetrievedChunk]) -> str:
        return "\n\n".join(
            f"[{type(message).__name__}]\n{message.content}"
            for message in build_messages(QUESTION, chunks)
        )

    @classmethod
    async def _chat_answer_with_headings(cls) -> str:
        return cls._messages(
            [cls.chunk(), cls.chunk(("Pipes", "Binding"), "Pipes validate.")]
        )

    @classmethod
    async def _chat_answer_without_headings(cls) -> str:
        return cls._messages([cls.chunk((), "No heading here.")])

    @classmethod
    async def _chat_answer_no_chunk(cls) -> str:
        return cls._messages([])

    @staticmethod
    async def _rewrite_turns() -> str:
        return QueryRewriter.build_prompt(QUESTION, TURNS)

    @staticmethod
    async def _rewrite_summary_and_turns() -> str:
        return QueryRewriter.build_prompt(
            QUESTION, TURNS, "The user asked about guards."
        )

    @staticmethod
    async def _rewrite_summary_only() -> str:
        return QueryRewriter.build_prompt(QUESTION, [], "The user asked about guards.")

    @staticmethod
    async def _rewrite_memories_and_turns() -> str:
        return QueryRewriter.build_prompt(QUESTION, TURNS, "", MEMORY_TEXTS)

    @staticmethod
    async def _rewrite_memories_only() -> str:
        return QueryRewriter.build_prompt(QUESTION, [], "", MEMORY_TEXTS)

    @staticmethod
    async def _rewrite_memories_summary_and_turns() -> str:
        return QueryRewriter.build_prompt(
            QUESTION, TURNS, "The user asked about guards.", MEMORY_TEXTS
        )

    @classmethod
    async def _multi_query(cls) -> str:
        return await cls._seen(lambda model: QueryExpander(model, 3).expand(QUESTION))

    @classmethod
    async def _hyde(cls) -> str:
        return await cls._seen(
            lambda model: HypotheticalPassage(model).generate(QUESTION)
        )

    @classmethod
    async def _self_query(cls) -> str:
        sections = {
            "security": ["authentication", "guards"],
            "techniques": ["caching", "queues"],
        }
        return await cls._seen(
            lambda model: SectionExtractor(lambda _schema: model).extract(
                QUESTION, sections
            )
        )

    @classmethod
    async def _self_query_root_section(cls) -> str:
        sections = {"": ["introduction", "first-steps"], "security": ["guards"]}
        return await cls._seen(
            lambda model: SectionExtractor(lambda _schema: model).extract(
                QUESTION, sections
            )
        )

    @classmethod
    async def _chunk_grader(cls) -> str:
        chunks = [cls.chunk(("Guards", "Binding")), cls.chunk(("Pipes",), "Pipes.")]
        return await cls._seen(
            lambda model: ChunkGrader(model, 2).grade(QUESTION, chunks)
        )

    @classmethod
    async def _chunk_grader_without_headings(cls) -> str:
        chunks = [cls.chunk((), "No heading.")]
        return await cls._seen(
            lambda model: ChunkGrader(model, 2).grade(QUESTION, chunks)
        )

    @classmethod
    async def _chunk_grader_long_chunk(cls) -> str:
        chunks = [cls.chunk(content="z" * (ChunkGrader.CHUNK_LIMIT + 300))]
        return await cls._seen(
            lambda model: ChunkGrader(model, 2).grade(QUESTION, chunks)
        )

    @classmethod
    async def _query_reformulator(cls) -> str:
        return await cls._seen(
            lambda model: QueryReformulator(model).reformulate(
                QUESTION, ["guards controller", "apply guard"]
            )
        )

    @classmethod
    async def _question_entities(cls) -> str:
        return await cls._seen(
            lambda model: QuestionEntityExtractor(model).extract(QUESTION)
        )

    @classmethod
    async def _entity_extractor(cls) -> str:
        return await cls._seen(
            lambda model: EntityExtractor(model, model).extract(
                "security/guards.md", "Guards decide whether a request is handled."
            )
        )

    @classmethod
    async def _context_writer(cls) -> str:
        return await cls._seen(
            lambda model: ContextWriter(model).write(
                Window(0, "# Guards\nGuards decide."), "Guards decide."
            )
        )

    @classmethod
    async def _summary_write(cls) -> str:
        return await cls._seen(
            lambda model: SummaryWriter(model).write(
                "The user asked about guards.", TURNS
            )
        )

    @classmethod
    async def _summary_write_first(cls) -> str:
        return await cls._seen(lambda model: SummaryWriter(model).write("", TURNS))

    @staticmethod
    def _extractor() -> MemoryExtractor:
        return MemoryExtractor(RecordingModel(), RecordingModel(), BUDGET)

    @classmethod
    async def _memory_extract(cls) -> str:
        existing = [
            Memory(f"k{number}", text, datetime(2026, 12, 29, tzinfo=UTC))
            for number, text in enumerate(MEMORY_TEXTS)
        ]
        prompt, _shown = cls._extractor().build_prompt(
            "I use Prisma with PostgreSQL.", existing
        )
        return prompt

    @classmethod
    async def _memory_extract_no_memory(cls) -> str:
        prompt, _shown = cls._extractor().build_prompt(
            "I use Prisma with PostgreSQL.", []
        )
        return prompt

    @staticmethod
    def _drafter(model: RecordingModel) -> DatasetDrafter:
        return DatasetDrafter(lambda _schema: model)

    @classmethod
    async def _draft_answerable(cls) -> str:
        model = RecordingModel()
        try:
            cls._drafter(model).draft_answerable(PASSAGE, "q001")
        except PromptSeen:
            return model.prompts[0]
        raise AssertionError("the drafter never asked the model")

    @classmethod
    async def _draft_unanswerable(cls) -> str:
        model = RecordingModel()
        try:
            cls._drafter(model).draft_unanswerable(
                "a greeting or small talk with an assistant", "off-topic", "q041"
            )
        except PromptSeen:
            return model.prompts[0]
        raise AssertionError("the drafter never asked the model")

    @classmethod
    def _retry(cls, first_reply: object) -> str:
        """The second prompt the drafter sends, after a first reply it rejected."""
        model = RecordingModel([first_reply])
        try:
            cls._drafter(model).draft_answerable(PASSAGE, "q001")
        except PromptSeen:
            return model.prompts[1]
        raise AssertionError("the drafter never asked the model twice")

    @staticmethod
    def _reply(question: str, answer: str = "A guard.") -> BaseModel:
        return DraftReply(question=question, answer=answer, kind="factual")

    @classmethod
    async def _draft_retry_schema_reply(cls) -> str:
        return cls._retry({"unexpected": "shape"})

    @classmethod
    async def _draft_retry_empty_question(cls) -> str:
        return cls._retry(cls._reply("", "x"))

    @classmethod
    async def _draft_retry_mentions_passage(cls) -> str:
        return cls._retry(cls._reply("What does the passage say about guards?"))

    @classmethod
    async def _draft_retry_copies_passage(cls) -> str:
        return cls._retry(cls._reply(COPIED + "?"))

    @classmethod
    async def _draft_retry_case_schema(cls) -> str:
        return cls._retry(cls._reply("What is a NUL\x00 provider?"))
