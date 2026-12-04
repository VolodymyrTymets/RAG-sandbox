"""`HealthService` and the probe rules that need no server. Task: RAG-1.5 (ADR-110)."""

import logging

import pytest
from utils.health import FakeProbe

from app.core.errors import ServiceUnavailableError
from app.core.health import (
    ModelNotPulledError,
    OllamaProbe,
    PostgresProbe,
)
from app.services.health import HealthService

CONNECTION_ERROR_TEXT = "password=hunter2 host=10.1.2.3"


async def failed_checks(service: HealthService) -> list[object]:
    with pytest.raises(ServiceUnavailableError) as raised:
        await service.check()
    return list(raised.value.details)


async def test_every_probe_up_is_reported_ok() -> None:
    service = HealthService([FakeProbe("postgres"), FakeProbe("redis")])

    report = await service.check()

    assert report.model_dump() == {
        "status": "ok",
        "checks": {"postgres": "ok", "redis": "ok"},
    }


async def test_one_probe_down_is_the_only_one_named() -> None:
    service = HealthService(
        [FakeProbe("postgres"), FakeProbe("kafka", error=OSError())]
    )

    assert await failed_checks(service) == [{"check": "kafka", "status": "down"}]


async def test_every_probe_down_is_named_in_order() -> None:
    service = HealthService(
        [FakeProbe("postgres", error=OSError()), FakeProbe("redis", error=OSError())]
    )

    assert await failed_checks(service) == [
        {"check": "postgres", "status": "down"},
        {"check": "redis", "status": "down"},
    ]


async def test_a_hanging_probe_is_cut_off_and_the_others_still_report() -> None:
    service = HealthService(
        [FakeProbe("postgres"), FakeProbe("ollama", hangs=True)], timeout=0.05
    )

    assert await failed_checks(service) == [{"check": "ollama", "status": "down"}]


async def test_the_exception_text_reaches_neither_the_body_nor_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = HealthService([FakeProbe("redis", error=OSError(CONNECTION_ERROR_TEXT))])

    with caplog.at_level(logging.WARNING, logger="app.services.health"):
        details = await failed_checks(service)

    assert CONNECTION_ERROR_TEXT not in str(details)
    assert [record.getMessage() for record in caplog.records] == [
        "health check redis failed: OSError"
    ]
    assert caplog.records[0].exc_info is None


async def test_without_an_engine_postgres_is_down() -> None:
    service = HealthService([PostgresProbe(None)])

    assert await failed_checks(service) == [{"check": "postgres", "status": "down"}]


async def test_two_ollama_servers_are_both_asked_under_one_check() -> None:
    asked: list[str] = []

    async def list_models(base_url: str) -> set[str]:
        asked.append(base_url)
        return {"qwen3:8b", "bge-m3:latest"}

    probe = OllamaProbe(
        [("http://llm.test", "qwen3:8b"), ("http://emb.test", "bge-m3")],
        list_models=list_models,
    )

    report = await HealthService([probe]).check()

    assert asked == ["http://llm.test", "http://emb.test"]
    assert report.checks == {"ollama": "ok"}


@pytest.mark.parametrize(
    ("model", "pulled"),
    [("bge-m3", {"bge-m3-large:latest"}), ("qwen3:8b", {"qwen3:4b"})],
    ids=["other-name", "other-tag"],
)
async def test_a_model_that_is_not_pulled_fails_the_probe(
    model: str, pulled: set[str]
) -> None:
    async def list_models(base_url: str) -> set[str]:
        return pulled

    probe = OllamaProbe([("http://llm.test", model)], list_models=list_models)

    with pytest.raises(ModelNotPulledError):
        await probe.check()


async def test_an_error_that_is_not_a_dependency_failure_is_not_hidden() -> None:
    service = HealthService([FakeProbe("redis", error=KeyError("bug"))])

    with pytest.raises(KeyError):
        await service.check()
