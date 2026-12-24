"""What the app builds for GraphRAG at startup (RAG-6.11): nothing while the setting is off."""

from pydantic import SecretStr

from app.config import Settings
from app.main import create_app
from app.services.retrievals.graph_rag.planning import GraphRag

GRAPH_LOGIN = "test-graph-login"


def test_the_app_builds_no_driver_and_no_graph_while_the_setting_is_off() -> None:
    state = create_app(Settings()).state

    assert (state.graph_driver, state.graph_rag) == (None, None)


def test_the_app_builds_a_driver_and_a_graph_when_the_setting_is_on() -> None:
    app = create_app(
        Settings(
            retrieval_graph=True,
            neo4j_uri="bolt://localhost:7687",
            neo4j_password=SecretStr(GRAPH_LOGIN),
        )
    )

    assert app.state.graph_driver is not None
    assert type(app.state.graph_rag) is GraphRag
