"""Models: SQLAlchemy tables, built on the declarative base from core/db.py. Tasks: 2.2 (documents, chunks), 2.3 (chat), 5.1."""

# Importing the modules registers their tables on Base.metadata, which Alembic (2.4) reads.
from app.models.auth.account import Account, AccountIdentity
from app.models.auth.account_profile import AccountProfile
from app.models.auth.account_role import AccountOnRole, AccountRole, AccountRoleType
from app.models.chat.chat_message import ChatMessage, ChatMessageRole, ChatMessageSource
from app.models.chat.chat_session import ChatSession
from app.models.embedding.chunk import Chunk
from app.models.embedding.chunk_child import ChunkChild
from app.models.embedding.chunk_context import ChunkContext
from app.models.embedding.document import Document
from app.models.files.file import File, FileType
from app.models.system import SeedHistory

__all__ = [
    "Account",
    "AccountIdentity",
    "AccountOnRole",
    "AccountProfile",
    "AccountRole",
    "AccountRoleType",
    "ChatMessage",
    "ChatMessageRole",
    "ChatMessageSource",
    "ChatSession",
    "Chunk",
    "ChunkChild",
    "ChunkContext",
    "Document",
    "File",
    "FileType",
    "SeedHistory",
]
