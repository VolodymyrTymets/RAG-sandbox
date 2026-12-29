"""The baseline chat prompt. Task: RAG-4.2."""

import inspect

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from app.prompt.chat import NOT_FOUND_TEXT
from app.services.chat.chat_prompt import build_messages
from app.services.retrievals.chunks import RetrievedChunk


def chunk(number: int, headings: tuple[str, ...] = ()) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=f"c{number}",
        source_path=f"guards/file{number}.md",
        headings=headings,
        content=f"text of chunk {number}",
        distance=0.1 * number,
    )


def test_the_question_is_the_last_message_and_a_human_one() -> None:
    messages = build_messages("What is a guard?", [chunk(1)])

    assert [type(message) for message in messages] == [SystemMessage, HumanMessage]
    assert messages[-1].content == "What is a guard?"


def test_the_system_message_tells_the_model_to_use_only_the_context() -> None:
    system = str(build_messages("q", [chunk(1)])[0].content)

    assert "Use only the context" in system
    assert f"reply exactly: {NOT_FOUND_TEXT}" in system


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        pytest.param(
            [chunk(1)],
            "[1] guards/file1.md\ntext of chunk 1",
            id="one chunk, no headings",
        ),
        pytest.param(
            [chunk(1, ("Guards", "Binding guards"))],
            "[1] guards/file1.md > Guards > Binding guards\ntext of chunk 1",
            id="heading path shown",
        ),
        pytest.param(
            [chunk(1), chunk(2)],
            "[1] guards/file1.md\ntext of chunk 1\n\n[2] guards/file2.md\ntext of chunk 2",
            id="chunks numbered in the given order",
        ),
    ],
)
def test_the_context_lists_each_chunk_with_its_place(
    chunks: list[RetrievedChunk], expected: str
) -> None:
    system = str(build_messages("q", chunks)[0].content)

    assert system.endswith(f"Context:\n{expected}")


def test_the_answering_prompt_has_no_place_for_history_or_a_summary() -> None:
    # RAG-6.12, P3: earlier turns feed the search only. With a history in the prompt qwen3:8b answered from it in 6 of 6 probe runs
    # instead of "not found in the docs", so the function that builds the prompt must not be able to take one.
    assert list(inspect.signature(build_messages).parameters) == ["question", "chunks"]
