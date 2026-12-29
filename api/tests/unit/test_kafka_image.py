"""The Kafka image is named in two places that must stay equal: `docker-compose.yml` and `tests/utils/kafka.py` (RAG-7.4)."""

from pathlib import Path

from utils.kafka import KAFKA_IMAGE

COMPOSE_FILE = Path(__file__).resolve().parents[3] / "docker-compose.yml"


def test_the_tests_run_the_image_of_the_compose_file() -> None:
    assert f"image: {KAFKA_IMAGE}" in COMPOSE_FILE.read_text()
