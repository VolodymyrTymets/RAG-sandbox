"""`EntityExtractor`: what one chunk's reply becomes, and what a bad reply does (RAG-6.11, AC5, AC12)."""

import logging

import httpx
import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage

from app.schemas.embedding.graph_entities import RawChunkGraph, Relation
from app.services.embedding.entity_extractor import (
    EntityExtractionUnavailable,
    EntityExtractor,
    ExtractionFailed,
)

RAW_TEXT = "the model's raw words hunter2"


def complete(parsed: object, done_reason: str = "stop") -> dict[str, object]:
    """What `with_structured_output(include_raw=True)` returns: the raw message, the parsed reply and the parser's error."""
    return {
        "raw": AIMessage(content="", response_metadata={"done_reason": done_reason}),
        "parsed": parsed,
        "parsing_error": None,
    }


class FakeStructured:
    """The structured model of `ChatOllama`: gives its replies one by one; an exception in the list is raised."""

    def __init__(self, *replies: object) -> None:
        self._replies = list(replies)
        self.prompts: list[str] = []

    async def ainvoke(self, prompt: str, /) -> object:
        self.prompts.append(prompt)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        # A reply that looks like a graph is wrapped as the model client wraps it; anything else is handed over as it is.
        if isinstance(reply, dict) and "entities" in reply:
            return complete(reply)
        return reply


def graph(
    entities: list[str], relations: list[dict[str, str]] | None = None
) -> dict[str, object]:
    return {"entities": entities, "relations": relations or []}


def raw(
    entities: list[str], relations: list[dict[str, str]] | None = None
) -> RawChunkGraph:
    return RawChunkGraph.model_validate(graph(entities, relations))


def test_a_name_is_lower_cased_trimmed_and_one_spaced() -> None:
    assert EntityExtractor.name("  Exception   Filter\n") == "exception filter"


def test_guards_and_guard_stay_two_names() -> None:
    result = EntityExtractor.normalise(raw(["Guards", "guard"]))

    assert result.entities == ("guards", "guard")


def test_a_repeated_entity_is_kept_once_in_its_first_place() -> None:
    result = EntityExtractor.normalise(raw(["Pipe", "Guard", " pipe "]))

    assert result.entities == ("pipe", "guard")


def test_a_blank_entity_and_a_sentence_are_dropped() -> None:
    result = EntityExtractor.normalise(raw(["  ", "x" * 81, "Guard"]))

    assert result.entities == ("guard",)


def test_the_entities_are_cut_to_the_prompts_cap() -> None:
    names = [f"entity {number}" for number in range(12)]

    result = EntityExtractor.normalise(raw(names))

    assert result.entities == tuple(names[:8])


def test_a_relation_is_kept_between_two_listed_entities() -> None:
    result = EntityExtractor.normalise(
        raw(
            ["Guard", "Controller"],
            [{"source": "GUARD", "target": "controller", "label": "Protects "}],
        )
    )

    assert result.relations == (
        Relation(source="guard", target="controller", label="protects"),
    )


@pytest.mark.parametrize(
    "relation",
    [
        {"source": "guard", "target": "interceptor", "label": "wraps"},
        {"source": "guard", "target": "guard", "label": "is"},
        {"source": "guard", "target": "controller", "label": "  "},
    ],
    ids=["an entity the chunk did not list", "a loop", "no label"],
)
def test_a_relation_that_is_not_usable_is_dropped_and_the_chunk_stays(
    relation: dict[str, str],
) -> None:
    result = EntityExtractor.normalise(raw(["Guard", "Controller"], [relation]))

    assert result.relations == ()
    assert result.entities == ("guard", "controller")


async def test_a_valid_reply_with_no_entity_is_an_empty_chunk_not_a_failure() -> None:
    extractor = EntityExtractor(FakeStructured(graph([])), FakeStructured())

    result = await extractor.extract("a.md", "text")

    assert result.is_empty


async def test_the_prompt_holds_the_file_the_text_and_the_caps() -> None:
    first = FakeStructured(graph(["a"]))

    await EntityExtractor(first, FakeStructured()).extract(
        "security/cors.md", "some chunk text"
    )

    assert "security/cors.md" in first.prompts[0]
    assert "some chunk text" in first.prompts[0]
    assert "at most 8 entities" in first.prompts[0]
    assert "at most 5 relations" in first.prompts[0]


async def test_a_reply_cut_off_at_the_cap_is_unreadable_even_when_it_parses() -> None:
    # LangChain repairs cut-off JSON, so the parsed reply looks valid; only `done_reason` says the model stopped at `num_predict`.
    cut = complete(graph(["Guard", "Control"]), done_reason="length")
    retry = FakeStructured(graph(["Guard", "Controller"]))

    result = await EntityExtractor(FakeStructured(cut), retry).extract("a.md", "text")

    assert result.entities == ("guard", "controller")


async def test_two_cut_off_replies_fail_the_chunk() -> None:
    cut = complete(graph(["Guard"]), done_reason="length")

    with pytest.raises(ExtractionFailed):
        await EntityExtractor(FakeStructured(cut), FakeStructured(cut)).extract(
            "a.md", "text"
        )


async def test_a_parser_error_in_the_envelope_is_unreadable_and_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    broken = {
        "raw": AIMessage(content=RAW_TEXT, response_metadata={"done_reason": "stop"}),
        "parsed": None,
        "parsing_error": OutputParserException(RAW_TEXT),
    }

    with caplog.at_level(logging.DEBUG), pytest.raises(ExtractionFailed):
        await EntityExtractor(FakeStructured(broken), FakeStructured(broken)).extract(
            "a.md", "text"
        )

    assert "hunter2" not in caplog.text


async def test_an_unreadable_first_reply_is_tried_once_more_with_the_retry_model() -> (
    None
):
    first = FakeStructured(OutputParserException(RAW_TEXT))
    retry = FakeStructured(graph(["Guard"]))

    result = await EntityExtractor(first, retry).extract("a.md", "text")

    assert result.entities == ("guard",)
    assert len(first.prompts) == len(retry.prompts) == 1


@pytest.mark.parametrize(
    "bad",
    [
        OutputParserException(RAW_TEXT),
        {"entities": "not a list", "relations": []},
        {"relations": []},
        None,
    ],
    ids=["cut off", "wrong type", "missing field", "blank"],
)
async def test_two_unreadable_replies_fail_the_chunk(
    bad: object, caplog: pytest.LogCaptureFixture
) -> None:
    extractor = EntityExtractor(FakeStructured(bad), FakeStructured(bad))

    with caplog.at_level(logging.DEBUG), pytest.raises(ExtractionFailed):
        await extractor.extract("a.md", "text")

    assert "hunter2" not in caplog.text
    assert "not a list" not in caplog.text


async def test_the_parser_error_is_not_chained_to_the_failure() -> None:
    extractor = EntityExtractor(
        FakeStructured(OutputParserException(RAW_TEXT)),
        FakeStructured(OutputParserException(RAW_TEXT)),
    )

    with pytest.raises(ExtractionFailed) as caught:
        await extractor.extract("a.md", "text")

    assert caught.value.__cause__ is None
    assert RAW_TEXT not in repr(caught.value)


async def test_a_model_that_is_down_is_not_retried() -> None:
    retry = FakeStructured()
    extractor = EntityExtractor(
        FakeStructured(httpx.ConnectError("refused hunter2")), retry
    )

    with pytest.raises(EntityExtractionUnavailable):
        await extractor.extract("a.md", "text")

    assert retry.prompts == []


async def test_an_error_that_is_not_the_models_is_not_hidden() -> None:
    extractor = EntityExtractor(FakeStructured(KeyError("a bug")), FakeStructured())

    with pytest.raises(KeyError):
        await extractor.extract("a.md", "text")
