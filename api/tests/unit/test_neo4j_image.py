"""The Neo4j image is named in two places that must stay equal: `docker-compose.yml` and `tests/utils/neo4j.py` (RAG-6.11)."""

from pathlib import Path

from utils.neo4j import NEO4J_IMAGE

COMPOSE_FILE = Path(__file__).resolve().parents[3] / "docker-compose.yml"


def test_the_tests_run_the_image_of_the_compose_file() -> None:
    assert f"image: {NEO4J_IMAGE}" in COMPOSE_FILE.read_text()
