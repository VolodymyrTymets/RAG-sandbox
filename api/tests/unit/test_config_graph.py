"""The settings of the knowledge graph (RAG-6.11): local only, needed when the search is on, never with another planning."""

import pytest
from pydantic import ValidationError

from app.config import Settings

GRAPH_LOGIN = "a-neo4j-secret-value"


def test_the_graph_is_off_and_unconfigured_by_default() -> None:
    settings = Settings()

    assert (settings.retrieval_graph, settings.neo4j_uri, settings.neo4j_password) == (
        False,
        None,
        None,
    )
    assert settings.neo4j_user == "neo4j"


@pytest.mark.parametrize(
    "uri",
    [
        "bolt://localhost:7687",
        "bolt://127.0.0.1:7687",
        "bolt://host.docker.internal:7687",
        "bolt://neo4j:7687",
        "neo4j://localhost:7687",
    ],
)
def test_a_neo4j_on_this_machine_is_accepted(
    monkeypatch: pytest.MonkeyPatch, uri: str
) -> None:
    monkeypatch.setenv("NEO4J_URI", uri)

    assert Settings().neo4j_uri == uri


@pytest.mark.parametrize(
    "uri",
    [
        "bolt://graph.example.com:7687",
        "bolt://192.168.1.20:7687",
        "neo4j+s://localhost:7687",
        "http://localhost:7474",
        "localhost:7687",
        "bolt://user:secret@localhost:7687",
    ],
)
def test_a_neo4j_off_this_machine_is_refused_without_echoing_it(
    monkeypatch: pytest.MonkeyPatch, uri: str
) -> None:
    monkeypatch.setenv("NEO4J_URI", uri)

    with pytest.raises(ValidationError, match="neo4j_uri") as caught:
        Settings()

    assert "secret" not in str(caught.value)
    assert "example.com" not in str(caught.value)


def test_the_address_is_checked_even_with_the_search_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # `--build-graph` writes corpus entities to it whatever RETRIEVAL_GRAPH says (P1).
    monkeypatch.setenv("RETRIEVAL_GRAPH", "false")
    monkeypatch.setenv("NEO4J_URI", "bolt://graph.example.com:7687")

    with pytest.raises(ValidationError, match="neo4j_uri"):
        Settings()


def test_a_blank_address_means_no_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEO4J_URI", "  ")

    assert Settings().neo4j_uri is None


@pytest.mark.parametrize(
    "present",
    [{}, {"NEO4J_URI": "bolt://localhost:7687"}, {"NEO4J_PASSWORD": GRAPH_LOGIN}],
    ids=["neither", "only the address", "only the password"],
)
def test_the_search_needs_the_address_and_the_password(
    monkeypatch: pytest.MonkeyPatch, present: dict[str, str]
) -> None:
    monkeypatch.setenv("RETRIEVAL_GRAPH", "true")
    for name, value in present.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match="neo4j_uri and neo4j_password"):
        Settings()


def test_the_search_with_the_address_and_the_password_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RETRIEVAL_GRAPH", "true")
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_PASSWORD", GRAPH_LOGIN)

    settings = Settings()

    assert settings.retrieval_graph is True
    assert settings.neo4j_password is not None
    assert GRAPH_LOGIN not in repr(settings.neo4j_password)


@pytest.mark.parametrize(
    "other", ["RETRIEVAL_MULTI_QUERY", "RETRIEVAL_HYDE", "RETRIEVAL_SELF_QUERY"]
)
def test_the_graph_is_refused_with_another_query_planning(
    monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    monkeypatch.setenv("RETRIEVAL_GRAPH", "true")
    monkeypatch.setenv("NEO4J_URI", "bolt://localhost:7687")
    monkeypatch.setenv("NEO4J_PASSWORD", GRAPH_LOGIN)
    monkeypatch.setenv(other, "true")

    with pytest.raises(ValidationError, match="cannot both be on"):
        Settings()
