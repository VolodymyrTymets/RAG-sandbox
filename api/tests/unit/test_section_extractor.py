"""The section extractor with a fake chat model (the Ollama boundary). Task: RAG-6.6."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException

from app.config import Settings
from app.services.retrievals.self_query.extractor import (
    SectionExtractionUnavailable,
    SectionExtractor,
)

QUESTION = "a question that must stay out of the logs"
SECTIONS = {"websockets": ["gateways", "pipes"], "": ["guards"], "cli": ["usages"]}


class FakeModel:
    """Answers with `reply` or raises `error`; keeps the schema it was wrapped with and the prompts it was asked."""

    def __init__(self, reply: object = None, error: Exception | None = None) -> None:
        self._reply = reply
        self._error = error
        self.schemas: list[dict[str, object]] = []
        self.prompts: list[str] = []

    def structured(self, schema: dict[str, object]) -> FakeModel:
        self.schemas.append(schema)
        return self

    async def ainvoke(self, prompt: str) -> object:
        self.prompts.append(prompt)
        if self._error is not None:
            raise self._error
        return self._reply


async def test_a_listed_section_is_returned() -> None:
    model = FakeModel({"section": "websockets"})

    found = await SectionExtractor(model.structured).extract(QUESTION, SECTIONS)

    assert found == "websockets"


async def test_none_means_no_section() -> None:
    model = FakeModel({"section": "none"})

    assert await SectionExtractor(model.structured).extract(QUESTION, SECTIONS) is None


async def test_the_reply_may_only_name_a_section_or_none() -> None:
    model = FakeModel({"section": "none"})

    await SectionExtractor(model.structured).extract(QUESTION, SECTIONS)

    assert model.schemas == [SectionExtractor.schema(["cli", "websockets"])]
    assert model.schemas[0]["properties"] == {
        "section": {"type": "string", "enum": ["none", "cli", "websockets"]}
    }


async def test_the_prompt_holds_the_question_and_each_section_with_its_pages() -> None:
    model = FakeModel({"section": "none"})

    await SectionExtractor(model.structured).extract(QUESTION, SECTIONS)

    (prompt,) = model.prompts
    assert QUESTION in prompt
    assert "- websockets: gateways, pipes" in prompt
    assert "- none: guards" in prompt


@pytest.mark.parametrize("sections", [{}, {"": ["guards"]}])
async def test_with_no_section_to_choose_from_the_model_is_not_asked(
    sections: dict[str, list[str]],
) -> None:
    model = FakeModel({"section": "none"})

    assert await SectionExtractor(model.structured).extract(QUESTION, sections) is None
    assert model.prompts == []


@pytest.mark.parametrize(
    "model",
    [
        FakeModel(error=httpx.ConnectError("refused")),
        FakeModel(error=OutputParserException("raw reply about the question")),
        FakeModel({"section": "guards"}),
        FakeModel({"section": 3}),
        FakeModel({}),
        FakeModel("websockets"),
    ],
    ids=["down", "unparsable", "unlisted", "not-text", "no-key", "not-an-object"],
)
async def test_an_unusable_answer_is_unavailable_and_nothing_of_it_is_logged(
    model: FakeModel, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(SectionExtractionUnavailable),
    ):
        await SectionExtractor(model.structured).extract(QUESTION, SECTIONS)

    assert "self-query" in caplog.text
    assert QUESTION not in caplog.text
    assert "raw reply" not in caplog.text


def test_there_is_no_extractor_while_the_setting_is_off() -> None:
    assert SectionExtractor.from_settings(Settings()) is None


def test_the_setting_builds_an_extractor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RETRIEVAL_SELF_QUERY", "true")

    assert SectionExtractor.from_settings(Settings()) is not None


async def test_a_folder_called_none_is_not_offered_as_a_section() -> None:
    model = FakeModel({"section": "none"})

    await SectionExtractor(model.structured).extract(
        QUESTION, {"none": ["a"], "cli": ["b"]}
    )

    assert model.schemas == [SectionExtractor.schema(["cli"])]
