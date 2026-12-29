import dataclasses

import pytest

from app.prompt.prompt import Prompt


def test_format_fills_the_placeholders_like_str_format() -> None:
    prompt = Prompt("greeting", 1, "Hello {name}, you asked: {question}")

    assert prompt.format(name="Ada", question="Why?") == "Hello Ada, you asked: Why?"


def test_format_with_a_missing_value_is_a_key_error() -> None:
    prompt = Prompt("greeting", 1, "Hello {name}")

    with pytest.raises(KeyError, match="name"):
        prompt.format()


def test_a_template_with_no_placeholder_is_returned_as_it_is() -> None:
    assert Prompt("rules", 3, "Answer {{like this}}.").format() == "Answer {like this}."


@pytest.mark.parametrize(
    "name",
    [
        "",
        "Chunk-Grader",
        "chunk_grader",
        "-grader",
        "grader-",
        "a--b",
        "1grader",
        "chunk grader",
    ],
)
def test_a_name_that_is_not_kebab_case_is_refused(name: str) -> None:
    with pytest.raises(ValueError, match="kebab-case"):
        Prompt(name, 1, "text")


@pytest.mark.parametrize(
    "name", ["grader", "chunk-grader", "rewrite-memories-block", "v2-prompt"]
)
def test_a_kebab_case_name_is_accepted(name: str) -> None:
    assert Prompt(name, 1, "text").name == name


@pytest.mark.parametrize("version", [0, -1])
def test_a_version_below_one_is_refused(version: int) -> None:
    with pytest.raises(ValueError, match="starts at 1"):
        Prompt("grader", version, "text")


@pytest.mark.parametrize("field", ["name", "version", "template"])
def test_a_prompt_cannot_be_changed(field: str) -> None:
    prompt = Prompt("grader", 1, "text")

    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(prompt, field, "other")
