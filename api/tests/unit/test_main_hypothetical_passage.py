"""The passage generator on the app state: off by default, built once when on. Task: RAG-6.5 (ADR-142)."""

from app.config import Settings
from app.main import create_app
from app.services.retrievals.hyde.passage import HypotheticalPassage


def test_the_app_builds_no_passage_generator_while_hyde_is_off() -> None:
    assert create_app(Settings()).state.hypothetical_passage is None


def test_the_app_builds_one_passage_generator_when_hyde_is_on() -> None:
    app = create_app(Settings(retrieval_hyde=True))

    assert type(app.state.hypothetical_passage) is HypotheticalPassage
