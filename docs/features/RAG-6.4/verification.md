# RAG-6.4 — verification

## R0 — experiment before code (2026-12-18)
Host: Ollama with `qwen3:8b` and `bge-m3`; `create_chat_model(settings, temperature=0).with_structured_output(<pydantic: question: str>)`; 5 hand-made two-turn conversations (not the golden dataset), each follow-up run twice;
the vector search (`RetrievalService` defaults, top 3) of the raw follow-up and of its rewrite. Run in the `api` container; the script is below (scratch, not committed).

| Check | Result |
|-------|--------|
| unusable replies in 10 calls | 0 of 10 |
| time of one call | 1.1 to 1.8 s warm; 9.3 s for the first call (model load) |
| repeatable at temperature 0 | the two calls of each follow-up gave the same text, 5 of 5 |
| copies of the model in memory (`ollama ps`) | one `qwen3:8b` (5.6 GB, 100% GPU) next to `bge-m3` (689 MB): no extra memory (P4) |
| the rewrite names the subject | 5 of 5 ("it" became "a guard", "interceptors", "a pipe"; "of them" became "injection scope") |
| expected file in the top 3, raw follow-up | 1 of 5 (`exception-filters.md`) |
| expected file in the top 3, rewrite | 4 of 5 (`guards.md`, `exception-filters.md`, `provider-scopes.md`, `interceptors.md`); the pipes case found `application/validation.md`, not `pipes.md` |

Read by a person, not a result: 5 cases say nothing about the score (6.4.a measures it). The gate (more than 2 unusable in 10, or a second model copy) did not trip.
Finding for R2: the prompt says the question is about the NestJS framework documentation and asks to keep the meaning and to return a standalone question unchanged.

Script:

```python
"""RAG-6.4 R0: does qwen3:8b rewrite a follow-up into a standalone question? Scratch, not committed."""
import asyncio, time
from pydantic import BaseModel
from app.config import Settings
from app.core.db import create_engine, create_session_factory
from app.core.llm import create_chat_model, create_embeddings
from app.services.chat.retrieval.service import RetrievalService

class Reply(BaseModel):
    question: str

PROMPT = (
    "Rewrite the follow-up question below into one standalone question about the NestJS framework documentation, using the conversation "
    "to say what it refers to. Keep its meaning. If it already stands alone, return it unchanged.\n"
    "Conversation:\n{history}\nFollow-up question: {question}"
)
CASES = [
    ("What is a guard in NestJS?", "A guard is a class annotated with @Injectable() that implements CanActivate and decides whether a request is handled by the route handler.", "How do I apply it to a single controller?", "guards.md"),
    ("What are exception filters?", "Exception filters catch exceptions thrown by handlers and build the error response sent to the client.", "Can I make one catch only HttpException?", "exception-filters.md"),
    ("What injection scopes can a provider have?", "A provider can be DEFAULT (a singleton), REQUEST (one instance per request) or TRANSIENT (one per consumer).", "Which of them creates a new instance for every request?", "provider-scopes.md"),
    ("What is a pipe?", "A pipe is a class that transforms or validates the input of a route handler before it runs.", "How do I make it validate a DTO?", "pipes.md"),
    ("How do interceptors work?", "An interceptor wraps the handler call and can run logic before and after it, using RxJS on the response stream.", "Can it change the response before it is sent?", "interceptors.md"),
]

async def main():
    settings = Settings()
    model = create_chat_model(settings, temperature=0).with_structured_output(Reply)
    engine = create_engine(settings); factory = create_session_factory(engine)
    service = RetrievalService(factory, create_embeddings(settings), settings.vector_dimension)
    bad = 0
    for q0, a0, q1, expected in CASES:
        history = f"User: {q0}\nAssistant: {a0}"
        for attempt in (1, 2):
            t = time.time()
            try:
                r = await model.ainvoke(PROMPT.format(history=history, question=q1))
                text = (r.question if isinstance(r, Reply) else r["question"]).strip()
                ok = bool(text)
            except Exception as e:
                text, ok = f"<{type(e).__name__}>", False
            bad += 0 if ok else 1
            print(f"[{attempt}] {time.time()-t:.1f}s ok={ok} | {q1!r} -> {text!r}")
        raw = [c.source_path for c in await service.search(q1, 3)]
        new = [c.source_path for c in await service.search(text, 3)] if ok else []
        print(f"   expected {expected}: raw {raw} | rewritten {new}")
    print("unusable replies:", bad, "of 10")
    await engine.dispose()
asyncio.run(main())
```
