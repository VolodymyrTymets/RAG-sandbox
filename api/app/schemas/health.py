"""The bodies of the health routes. Task: RAG-1.5 (ADR-110)."""

from typing import Literal

from pydantic import BaseModel


class LivenessResponse(BaseModel):
    status: Literal["ok"]
