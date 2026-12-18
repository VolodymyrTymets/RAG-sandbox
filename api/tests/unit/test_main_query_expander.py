"""The query expander on the app state: off by default, built once when on. Task: RAG-6.3 (ADR-137)."""

from app.config import Settings
from app.main import create_app
from app.services.retrievals.multi_query.query_expander import QueryExpander


def test_the_app_builds_no_expander_while_multi_query_is_off() -> None:
    assert create_app(Settings()).state.query_expander is None


def test_the_app_builds_one_expander_with_the_variant_count_when_multi_query_is_on() -> (
    None
):
    app = create_app(
        Settings(retrieval_multi_query=True, retrieval_multi_query_variants=2)
    )

    assert type(app.state.query_expander) is QueryExpander
    assert app.state.query_expander.variants == 2
