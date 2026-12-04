"""Runs the dependency probes and reports them together. Task: RAG-1.5 (ADR-110).

Unlike the other services it holds no `AsyncSession`: the database is one of the things being asked about.
"""

import asyncio
import logging
from collections.abc import Sequence

from app.core.errors import ErrorDetail, ServiceUnavailableError
from app.core.health import CHECK_TIMEOUT_SECONDS, DEPENDENCY_ERRORS, Probe
from app.schemas.health import HealthResponse

logger = logging.getLogger(__name__)


class HealthService:
    def __init__(
        self, probes: Sequence[Probe], *, timeout: float = CHECK_TIMEOUT_SECONDS
    ) -> None:
        self._probes = tuple(probes)
        self._timeout = timeout

    async def check(self) -> HealthResponse:
        """Every probe at once; raises `ServiceUnavailableError` naming each one that failed or timed out."""
        up = await asyncio.gather(*(self._is_up(probe) for probe in self._probes))
        down: list[ErrorDetail] = [
            {"check": probe.name, "status": "down"}
            for probe, is_up in zip(self._probes, up, strict=True)
            if not is_up
        ]
        if down:
            raise ServiceUnavailableError(details=down)
        return HealthResponse(
            status="ok", checks={probe.name: "ok" for probe in self._probes}
        )

    async def _is_up(self, probe: Probe) -> bool:
        try:
            async with asyncio.timeout(self._timeout):
                await probe.check()
        # `asyncio.timeout` raises TimeoutError, which is an OSError.
        except DEPENDENCY_ERRORS as error:
            # The type only: the text of a connection error can carry an address or a password (rule D8).
            logger.warning(
                "health check %s failed: %s", probe.name, type(error).__name__
            )
            return False
        return True
