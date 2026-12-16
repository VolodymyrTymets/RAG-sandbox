"""OllamaPreflight (RAG-5.4): a dead host or a missing model fails with the host named, over a fake transport."""

import httpx
import pytest
from utils.eval.preflight import OllamaPreflight


def host_with(models: list[str]) -> httpx.MockTransport:
    return httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"models": [{"name": name} for name in models]}
        )
    )


async def test_a_host_with_the_model_is_described_for_the_progress_log() -> None:
    line = await OllamaPreflight.check(
        "http://ollama.local:11434",
        "qwen3:8b",
        host_with(["qwen3:8b", "bge-m3:latest"]),
    )

    assert line == "ollama: qwen3:8b is available at ollama.local:11434"


async def test_a_model_configured_without_a_tag_matches_the_latest_one() -> None:
    line = await OllamaPreflight.check(
        "http://localhost:11434", "bge-m3", host_with(["bge-m3:latest"])
    )

    assert "bge-m3 is available" in line


async def test_a_missing_model_says_which_host_lacks_it_and_how_to_get_it() -> None:
    with pytest.raises(
        AssertionError, match="localhost:11434 does not have.*ollama pull qwen3:8b"
    ):
        await OllamaPreflight.check(
            "http://localhost:11434", "qwen3:8b", host_with(["bge-m3:latest"])
        )


async def test_a_host_that_cannot_be_reached_is_named() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(
        AssertionError, match=r"localhost:1 is not answering \(ConnectError\)"
    ):
        await OllamaPreflight.check(
            "http://localhost:1", "qwen3:8b", httpx.MockTransport(refuse)
        )


async def test_a_host_that_answers_with_an_error_status_is_named() -> None:
    broken = httpx.MockTransport(lambda request: httpx.Response(500))

    with pytest.raises(
        AssertionError, match=r"localhost:11434 is not answering \(HTTPStatusError\)"
    ):
        await OllamaPreflight.check("http://localhost:11434", "qwen3:8b", broken)
