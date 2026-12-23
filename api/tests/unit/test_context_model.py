"""The call that writes a context, with the network replaced, and what the writer does with the reply (RAG-6.9, ADR-146)."""

import json

import httpx
import pytest

from app.core.context_model import (
    ContextModel,
    ContextModelError,
    ContextModelUnavailable,
    ContextPromptTooLong,
)
from app.services.embedding.context_writer import (
    BlankContextError,
    ContextWriter,
    Window,
)


def model(handler: httpx.MockTransport) -> ContextModel:
    return ContextModel(
        "http://ollama.test", "m", num_ctx=100, num_predict=10, transport=handler
    )


def replying(status: int, body: object) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _request: httpx.Response(status, json=body))


async def test_the_request_refuses_truncation_and_thinking() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "about guards"}})

    reply = await model(httpx.MockTransport(handler)).complete("the prompt")

    assert reply == "about guards"
    assert sent == [
        {
            "model": "m",
            "stream": False,
            "think": False,
            "truncate": False,
            "options": {"temperature": 0, "num_ctx": 100, "num_predict": 10},
            "messages": [{"role": "user", "content": "the prompt"}],
        }
    ]


async def test_unloading_asks_ollama_to_keep_the_model_for_no_time() -> None:
    sent: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"done": True})

    await model(httpx.MockTransport(handler)).unload()

    assert sent == [("/api/generate", {"model": "m", "keep_alive": 0})]


async def test_a_refused_prompt_is_its_own_error_and_keeps_the_text_out() -> None:
    client = model(replying(400, {"error": "request exceeds the context: secret"}))

    with pytest.raises(ContextPromptTooLong) as raised:
        await client.complete("secret prompt")

    assert "num_ctx=100" in str(raised.value)
    assert "secret" not in str(raised.value)


async def test_a_refused_unload_is_not_read_as_a_long_prompt() -> None:
    with pytest.raises(ContextModelUnavailable, match="HTTP 400"):
        await model(replying(400, {})).unload()


async def test_a_server_error_or_no_connection_is_unavailable() -> None:
    def refused(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no")

    for transport in (replying(500, {}), httpx.MockTransport(refused)):
        with pytest.raises(ContextModelUnavailable, match="OLLAMA_LLM"):
            await model(transport).complete("p")


async def test_a_reply_that_is_no_chat_reply_is_an_error() -> None:
    with pytest.raises(ContextModelError):
        await model(replying(200, {"done": True})).complete("p")


class Replies:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    async def unload(self) -> None:
        raise AssertionError("the writer does not unload while it writes")

    async def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


async def test_the_writer_shows_the_window_and_the_chunk() -> None:
    replies = Replies("  about guards \n")

    context = await ContextWriter(replies).write(Window(0, "THE FILE"), "THE CHUNK")

    assert context == "about guards"
    assert "<document>\nTHE FILE\n</document>" in replies.prompts[0]
    assert "<chunk>\nTHE CHUNK\n</chunk>" in replies.prompts[0]


async def test_a_blank_reply_is_asked_again_once() -> None:
    assert await ContextWriter(Replies(" ", "ok")).write(Window(0, "f"), "c") == "ok"

    replies = Replies("", "\n", "never asked")
    with pytest.raises(BlankContextError):
        await ContextWriter(replies).write(Window(0, "f"), "c")
    assert len(replies.prompts) == 2
