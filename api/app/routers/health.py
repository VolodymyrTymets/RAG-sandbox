"""The health routes. Task: RAG-1.5 (ADR-110)."""

from fastapi import APIRouter

from app.schemas.health import LivenessResponse

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def health() -> LivenessResponse:
    return LivenessResponse(status="ok")


@router.get("/live")
async def live() -> LivenessResponse:
    """Whether the process is up. It looks at no dependency."""
    return LivenessResponse(status="ok")
