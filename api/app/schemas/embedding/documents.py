"""Response model of `POST /api/v1/documents`. Task: RAG-7.1 (ADR-152)."""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class DocumentUploadResponse(BaseModel):
    """What an admin's upload became: the path it will be searched under and the hash its event carries.

    202, not 201: the chunks are written later by the `ingest` service, so nothing here says they exist yet.
    """

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, from_attributes=True
    )

    source_path: str
    content_hash: str
    size: int
