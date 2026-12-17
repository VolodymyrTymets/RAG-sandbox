"""The reranker on the app state: off by default, built once when on, closed at shutdown. Task: RAG-6.2 (ADR-135)."""

from app.config import Settings
from app.core.rerank import RerankerClient
from app.main import create_app


class ClosingSpy(RerankerClient):
    """The real client that also counts how often it was closed."""

    closed = 0

    async def aclose(self) -> None:
        type(self).closed += 1
        await super().aclose()


def test_the_app_builds_no_reranker_while_reranking_is_off() -> None:
    assert create_app(Settings()).state.reranker is None


async def test_the_app_builds_one_reranker_when_reranking_is_on() -> None:
    app = create_app(Settings(retrieval_rerank=True))

    assert isinstance(app.state.reranker, RerankerClient)
    await app.state.reranker.aclose()


async def test_the_reranker_is_closed_when_the_app_shuts_down() -> None:
    app = create_app(Settings(retrieval_rerank=True))
    await app.state.reranker.aclose()
    app.state.reranker = ClosingSpy("http://localhost:8081", 5)
    ClosingSpy.closed = 0

    async with app.router.lifespan_context(app):
        assert ClosingSpy.closed == 0

    assert ClosingSpy.closed == 1


async def test_the_app_boots_and_stops_with_the_reranker_down() -> None:
    # Nothing listens on this port: building the client opened no connection, so startup and shutdown do not fail.
    app = create_app(Settings(retrieval_rerank=True, rerank_url="http://localhost:9"))

    async with app.router.lifespan_context(app):
        pass
