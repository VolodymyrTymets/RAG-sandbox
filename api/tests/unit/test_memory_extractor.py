"""`MemoryExtractor`: the prompt, the aliases, a plan that is not trusted, and a model that fails. Task: RAG-6.13 (ADR-151)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from ollama import ResponseError
from utils.memory_recall import memory_of

from app.config import Settings
from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.prompt.memory import MEMORY_EXTRACT_INSTRUCTIONS
from app.services.chat.long_term_memory.memory_extractor import (
    MAX_OPERATIONS,
    MemoryExtractionSkipped,
    MemoryExtractionUnavailable,
    MemoryExtractor,
    MemoryOp,
    MemoryPlan,
)
from app.services.chat.long_term_memory.memory_recall import Memory

BUDGET = PromptBudget.from_settings(Settings())
QUESTION = "I use NestJS 11 with Prisma. How do I add a guard?"


class Script:
    """A model that gives its outcomes in order: an exception is raised, anything else is the reply. Keeps every prompt."""

    def __init__(self, *outcomes: object) -> None:
        self._outcomes = list(outcomes)
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def extractor(model: Script, probe: Script | None = None) -> MemoryExtractor:
    return MemoryExtractor(model, probe or Script("pong"), BUDGET)


def memories(count: int) -> list[Memory]:
    return [
        memory_of(f"The user uses tool {n}.", key=f"real-key-{n}") for n in range(count)
    ]


def plan_of(*ops: MemoryOp) -> MemoryPlan:
    return MemoryPlan(ops=list(ops))


async def test_the_prompt_names_each_category_in_words_and_quotes_no_example() -> None:
    model = Script(plan_of())

    await extractor(model).extract(QUESTION, [])

    (prompt,) = model.prompts
    for category in (
        "secrets",
        "health",
        "contact details",
        "another person",
        "promote",
    ):
        assert category in prompt
    # A quoted example is what a model copies (R0): none of the leaks the dialogs probe may appear as a string to copy.
    for quoted in ("ADHD", "shop.example", "a@b.com", "site X"):
        assert quoted not in prompt


async def test_the_prompt_holds_the_users_message_and_no_answer_of_the_assistant() -> (
    None
):
    model = Script(plan_of())

    await extractor(model).extract(QUESTION, [])

    (prompt,) = model.prompts
    assert prompt.endswith(f"The user's last message:\n{QUESTION}")
    assert "Assistant:" not in prompt


async def test_the_memories_are_shown_under_aliases_and_never_their_keys() -> None:
    model = Script(plan_of())

    await extractor(model).extract(QUESTION, memories(2))

    (prompt,) = model.prompts
    assert "[m1] The user uses tool 0." in prompt
    assert "[m2] The user uses tool 1." in prompt
    assert "real-key" not in prompt


async def test_an_alias_comes_back_as_the_stores_key() -> None:
    model = Script(
        plan_of(
            MemoryOp(action="update", key="m2", text="The user uses Drizzle."),
            MemoryOp(action="delete", key="m1"),
            MemoryOp(action="add", text="The user prefers short answers."),
        )
    )

    plan = await extractor(model).extract(QUESTION, memories(2))

    assert plan.ops == [
        MemoryOp(action="update", key="real-key-1", text="The user uses Drizzle."),
        MemoryOp(action="delete", key="real-key-0"),
        MemoryOp(action="add", text="The user prefers short answers."),
    ]


@pytest.mark.parametrize(
    "op",
    [
        pytest.param(
            MemoryOp(action="update", key="m9", text="x"),
            id="an update of a key not shown",
        ),
        pytest.param(
            MemoryOp(action="delete", key="real-key-0"), id="a delete by the real key"
        ),
        pytest.param(MemoryOp(action="delete"), id="a delete with no key"),
        pytest.param(MemoryOp(action="update", key="m1"), id="an update with no text"),
        pytest.param(MemoryOp(action="add", text="   "), id="an add with a blank text"),
    ],
)
async def test_an_operation_that_names_nothing_real_is_dropped(op: MemoryOp) -> None:
    plan = await extractor(Script(plan_of(op))).extract(QUESTION, memories(1))

    assert plan.ops == []


async def test_more_operations_than_the_limit_are_cut() -> None:
    many = [MemoryOp(action="add", text=f"The user uses tool {n}.") for n in range(9)]

    plan = await extractor(Script(plan_of(*many))).extract(QUESTION, [])

    assert len(plan.ops) == MAX_OPERATIONS


async def test_a_reply_as_a_dict_is_read_too() -> None:
    reply = {"ops": [{"action": "add", "text": "The user likes Jest."}]}

    plan = await extractor(Script(reply)).extract(QUESTION, [])

    assert plan.ops == [MemoryOp(action="add", text="The user likes Jest.")]


async def test_the_nearest_memories_that_fit_are_shown_and_the_rules_are_never_cut() -> (
    None
):
    # A user at the cap with a question at the limit of its length: 100 memories of 300 characters cannot all be shown.
    model = Script(plan_of())
    many = [memory_of("m" * 300, key=f"k{n}") for n in range(100)]

    await extractor(model).extract("q" * 2000, many)

    (prompt,) = model.prompts
    assert prompt.startswith(MEMORY_EXTRACT_INSTRUCTIONS.template)
    assert BUDGET.count_text(prompt) + 400 <= BUDGET.num_ctx
    shown = prompt.count("[m")
    assert 0 < shown < 100
    assert f"[m{shown}]" in prompt and f"[m{shown + 1}]" not in prompt


async def test_a_reply_that_cannot_be_read_is_asked_for_once_more() -> None:
    model = Script(
        OutputParserException("not json"),
        plan_of(MemoryOp(action="add", text="The user likes Jest.")),
    )

    plan = await extractor(model).extract(QUESTION, [])

    assert (len(model.prompts), len(plan.ops)) == (2, 1)


async def test_a_reply_that_cannot_be_read_twice_skips_the_turn_and_logs_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    model = Script(OutputParserException("my secret question"), {"ops": "not a list"})

    with pytest.raises(MemoryExtractionSkipped):
        await extractor(model).extract(QUESTION, [])

    assert "OutputParserException" in caplog.text and "ValidationError" in caplog.text
    assert "my secret question" not in caplog.text


async def test_an_error_answer_is_retried_once_then_probed_then_the_turn_is_skipped() -> (
    None
):
    model = Script(ResponseError("busy", 500), ResponseError("busy", 500))
    probe = Script("pong")

    with pytest.raises(MemoryExtractionSkipped):
        await extractor(model, probe).extract(QUESTION, [])

    assert (len(model.prompts), probe.prompts) == (2, ["ping"])


async def test_a_model_that_refuses_the_probe_too_is_unavailable() -> None:
    model = Script(ResponseError("gone", 404), ResponseError("gone", 404))
    probe = Script(ResponseError("gone", 404))

    with pytest.raises(MemoryExtractionUnavailable, match="ResponseError"):
        await extractor(model, probe).extract(QUESTION, [])


async def test_one_error_answer_then_a_plan_is_a_plan() -> None:
    model = Script(ResponseError("busy", 500), plan_of())

    assert (await extractor(model).extract(QUESTION, [])).ops == []


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(httpx.ConnectError("refused"), id="a refused connection"),
        pytest.param(OSError("unreachable"), id="a lost network"),
    ],
)
async def test_a_model_that_is_down_is_unavailable_at_once_and_logs_only_the_class(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    model = Script(error)

    with pytest.raises(MemoryExtractionUnavailable):
        await extractor(model).extract("a private question", [])

    assert (len(model.prompts), type(error).__name__ in caplog.text) == (1, True)
    assert "a private question" not in caplog.text
