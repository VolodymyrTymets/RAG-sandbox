"""The bodies of the health routes. Task: RAG-1.5 (ADR-110)."""

from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    status: Literal["ok"]


class HealthResponse(BaseModel):
    """Sent only when every check passed; a failed one is an `ErrorResponse` with status 503."""

    status: Literal["ok"]
    checks: dict[str, Literal["ok"]]
