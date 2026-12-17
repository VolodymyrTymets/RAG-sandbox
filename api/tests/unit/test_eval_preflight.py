"""OllamaPreflight (RAG-5.4) and RerankPreflight (RAG-6.2.a): a dead host or a missing model fails with the host named, over a fake transport."""

import httpx
import pytest
from utils.eval.preflight import (
    PINNED_RERANK_MODEL,
    OllamaPreflight,
    RerankPreflight,
)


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


# RerankPreflight (RAG-6.2.a): the reranker server is up and runs the pinned model.


def server_running(model: str) -> httpx.MockTransport:
    return httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"object": "list", "data": [{"id": model}]}
        )
    )


async def test_a_server_with_the_pinned_model_returns_its_file_name() -> None:
    name = await RerankPreflight.check(
        "http://localhost:8081", server_running(PINNED_RERANK_MODEL)
    )

    assert name == PINNED_RERANK_MODEL


async def test_a_model_reported_as_a_path_is_reduced_to_its_file_name() -> None:
    name = await RerankPreflight.check(
        "http://localhost:8081",
        server_running(f"/Users/someone/models/{PINNED_RERANK_MODEL}"),
    )

    assert name == PINNED_RERANK_MODEL
    assert "/" not in name


async def test_another_model_fails_the_run_naming_the_host_and_both_files() -> None:
    with pytest.raises(AssertionError, match="localhost:8081 runs other.gguf, not bge"):
        await RerankPreflight.check(
            "http://localhost:8081", server_running("other.gguf")
        )


async def test_a_server_that_is_down_fails_the_run_naming_the_host() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(AssertionError, match="localhost:8081 is not answering"):
        await RerankPreflight.check(
            "http://localhost:8081", httpx.MockTransport(refuse)
        )


@pytest.mark.parametrize(
    "body", [{"data": []}, {"models": []}, {"data": [{"name": "x"}]}, ["x"]]
)
async def test_a_reply_without_a_model_name_fails_the_run(body: object) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))

    with pytest.raises(AssertionError, match="did not say which model"):
        await RerankPreflight.check("http://localhost:8081", transport)
