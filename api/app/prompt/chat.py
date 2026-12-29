"""The prompt of the baseline chat: the rules, the context block and each numbered chunk. Task: RAG-4.2 (ADR-117), moved here by RAG-7.5 (ADR-154).

The wording is a frozen baseline setting (non-negotiable P2): change it only as its own evaluation run, with a new version.
"""

from app.prompt.prompt import Prompt

# What the chat says when the docs give nothing to answer from (non-negotiable P3).
NOT_FOUND_TEXT = "not found in the docs"

CHAT_ANSWER_RULES = Prompt(
    "chat-answer-rules",
    1,
    "You answer questions about the NestJS documentation. "
    "Use only the context below. "
    f"If the context does not contain the answer, reply exactly: {NOT_FOUND_TEXT}. "
    "Never answer from memory and never guess.",
)
# Once per message, after the rules.
CHAT_ANSWER_CONTEXT = Prompt("chat-answer-context", 1, "\n\nContext:\n{context}")
# Once per chunk of the context.
CHAT_ANSWER_CHUNK = Prompt("chat-answer-chunk", 1, "[{number}] {where}\n{content}")
