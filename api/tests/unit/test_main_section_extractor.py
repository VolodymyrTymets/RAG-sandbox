"""The section extractor on the app state: off by default, built once when on. Task: RAG-6.6 (ADR-143)."""

from app.config import Settings
from app.main import create_app
from app.services.retrievals.self_query.extractor import SectionExtractor


def test_the_app_builds_no_section_extractor_while_self_query_is_off() -> None:
    assert create_app(Settings()).state.section_extractor is None


def test_the_app_builds_one_section_extractor_when_self_query_is_on() -> None:
    app = create_app(Settings(retrieval_self_query=True))

    assert type(app.state.section_extractor) is SectionExtractor
