"""Models: SQLAlchemy tables, built on the declarative base from core/db.py. Tasks: 2.2 (documents, chunks), 2.3 (chat), 5.1."""

# Importing the modules registers their tables on Base.metadata, which Alembic (2.4) reads.
from app.models.account import Account, AccountIdentity
from app.models.account_profile import AccountProfile
from app.models.account_role import AccountOnRole, AccountRole, AccountRoleType
from app.models.chat_message import ChatMessage, ChatMessageRole, ChatMessageSource
from app.models.chat_session import ChatSession
from app.models.chunk import Chunk
from app.models.document import Document
from app.models.file import File, FileType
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
    "Document",
    "File",
    "FileType",
    "SeedHistory",
]
