"""The text every prompt sends to a model stays as it was. Task: RAG-7.5 (ADR-154); non-negotiable P2.

Each case of `RenderedPrompts` is compared with its file in `golden_prompts/`, which was written from the app's own strings before RAG-7.5
moved them to `app/prompt/` and was not changed by that move. A reworded prompt, or a changed label in the code that assembles one, fails here
and names the case. Never re-record a file to make this pass (B3): a new wording is a new prompt version and its own evaluation run (P2).
"""

import pathlib

import pytest
from utils.rendered_prompts import RenderedPrompts

GOLDEN = pathlib.Path(__file__).parent / "golden_prompts"


@pytest.mark.parametrize("case", RenderedPrompts.CASES)
async def test_a_prompt_is_the_text_it_was_before_the_move(case: str) -> None:
    golden = (GOLDEN / f"{case}.txt").read_text(encoding="utf-8")

    assert await RenderedPrompts.render(case) == golden


def test_every_golden_file_has_a_case_and_every_case_a_file() -> None:
    files = {path.stem for path in GOLDEN.glob("*.txt")}

    assert files == set(RenderedPrompts.CASES)
