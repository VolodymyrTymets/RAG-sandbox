"""The prompts that draft the golden dataset, and the reasons a draft is asked again. Moved here by RAG-7.5 (ADR-154).

The dataset records its own `prompt_version` (`"v1"`, in `dataset_drafter.py`), frozen with the dataset (P2); these versions are the prompts' own.
"""

from app.prompt.prompt import Prompt

# RAG-5.1 (ADR-127).
DRAFT_ANSWERABLE = Prompt(
    "draft-answerable",
    1,
    "You write test questions for a search system over the NestJS documentation.\n"
    "Read the passage. Write ONE question that a developer could ask and that this passage answers, "
    "and its answer, using only the passage.\n"
    "Rules:\n"
    "- Use your own words: do not copy phrases of the passage into the question.\n"
    "- The question must make sense on its own. Never mention 'the passage', 'the text' or 'the document'.\n"
    "- The answer is one to three sentences.\n"
    "- kind: 'factual' (a fact or a name), 'how-to' (how to do something) or 'concept' (what something is or why).\n\n"
    "Passage (from {where}):\n{content}\n",
)
DRAFT_UNANSWERABLE = Prompt(
    "draft-unanswerable",
    1,
    "You write test questions for a search system over the NestJS documentation. "
    "Write ONE short question that a user could type about this topic: {topic}. "
    "It must make sense on its own and must not name the documentation.",
)
# The prompt again, after a draft that was rejected: temperature is 0, so the same prompt would give the same reply and the retry says what was wrong.
DRAFT_RETRY = Prompt(
    "draft-retry",
    1,
    "{prompt}\nYour last attempt was rejected because {reason}. Write a different question, in other words.\n",
)
# The reasons, in words the model can act on.
DRAFT_REASON_SCHEMA_REPLY = Prompt(
    "draft-reason-schema-reply", 1, "the reply did not match the schema"
)
DRAFT_REASON_CASE_SCHEMA = Prompt(
    "draft-reason-case-schema", 1, "the draft did not fit the case schema"
)
DRAFT_REASON_EMPTY = Prompt(
    "draft-reason-empty", 1, "the question or the answer was empty or too long"
)
DRAFT_REASON_MENTIONS_PASSAGE = Prompt(
    "draft-reason-mentions-passage",
    1,
    "the question mentioned the passage or the text",
)
DRAFT_REASON_COPIED_PASSAGE = Prompt(
    "draft-reason-copied-passage",
    1,
    "the question copied {copy_words} or more words of the passage in a row",
)
