"""The health routes. Task: RAG-1.5 (ADR-110)."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.errors import ErrorResponse
from app.dependencies import get_health_service
from app.schemas.health import HealthResponse, LivenessResponse
from app.services.health import HealthService

router = APIRouter(prefix="/health", tags=["health"])


@router.get(
    "",
    responses={503: {"model": ErrorResponse, "description": "A dependency is down"}},
)
async def health(
    service: Annotated[HealthService, Depends(get_health_service)],
) -> HealthResponse:
    """Whether Postgres, Redis, Kafka and Ollama answer."""
    return await service.check()


@router.get("/live")
async def live() -> LivenessResponse:
    """Whether the process is up. It looks at no dependency."""
    return LivenessResponse(status="ok")
