"""The token budget of the chat's model prompts. Task: RAG-6.12 (ADR-150, section 5 of the maintainer's LLM guide).

Ollama gives a model `num_ctx` tokens and, when a prompt is longer, cuts it from the start, the instructions first and without an error. Two prompts are kept
inside it. The answering prompt (rules, chunks, question) never holds earlier turns (P3), so it is only checked: it plus the room kept for the answer must fit.
The rewrite prompt (instructions, a summary, the earlier turns, the question) is built to fit: the turns are trimmed from the oldest, whole turns only.

Counts are estimates (`count_tokens_approximately`: 4 characters and 3 more tokens per message). They read high for English text (R0 of RAG-6.12: about 1,380
estimated against 1,150 real), which is the safe side.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    trim_messages,
)
from langchain_core.messages.utils import count_tokens_approximately

from app.config import Settings
from app.services.chat.chat_history.chat_memory import StoredTurn

logger = logging.getLogger(__name__)

# Tokens kept free for the model's reply to the rewrite: one line, a question.
REWRITE_REPLY_TOKENS = 200
# Tokens the memory extractor may write and `num_ctx` keeps free for them (RAG-6.13): one number for the model's cap and the budget.
EXTRACT_PLAN_TOKENS = 400


@dataclass(frozen=True)
class PromptBudget:
    num_ctx: int
    answer_reserve: int
    history_budget: int
    summary_max_tokens: int

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        return cls(
            num_ctx=settings.chat_num_ctx,
            answer_reserve=settings.chat_answer_reserve,
            history_budget=settings.chat_history_budget,
            summary_max_tokens=settings.chat_summary_max_tokens,
        )

    @staticmethod
    def count(messages: Sequence[BaseMessage]) -> int:
        """The estimated tokens of these messages."""
        return count_tokens_approximately(messages)

    @staticmethod
    def count_text(text: str) -> int:
        """The estimated tokens of one text, as one message."""
        return count_tokens_approximately([HumanMessage(text)])

    def history_allowance(self, fixed_prompt: str) -> int:
        """Tokens the earlier turns of the rewrite prompt may take: `history_budget`, or what is left of the context.

        `fixed_prompt` is the rewrite prompt with no turns in it (its instructions, the summary and the question); the reply is kept free too.
        """
        left = self.num_ctx - self.count_text(fixed_prompt) - REWRITE_REPLY_TOKENS
        return max(0, min(self.history_budget, left))

    def summary_allowance(self, instructions: str, old_summary: str) -> int:
        """Tokens of older turns one summary call may be given: the context less its instructions, the summary it extends and the summary it writes."""
        used = (
            self.count_text(instructions)
            + self.count_text(old_summary)
            + self.summary_max_tokens
        )
        return max(0, self.num_ctx - used)

    def extractor_allowance(self, fixed_prompt: str) -> int:
        """Tokens the existing memories of the extractor's prompt may take: what is left of the context after the prompt without them and the plan it writes.

        `fixed_prompt` holds the instructions, the exchange and the empty list; the rules are never cut, so what does not fit is left out here (RAG-6.13).
        """
        left = self.num_ctx - self.count_text(fixed_prompt) - EXTRACT_PLAN_TOKENS
        return max(0, left)

    @staticmethod
    def trim_turns(
        turns: Sequence[StoredTurn], allowance: int, answer_limit: int | None = None
    ) -> list[StoredTurn]:
        """The newest whole turns that fit `allowance`, oldest first; a turn that does not fit is dropped, never cut.

        The answers are counted as `answer_limit` characters of each, as the prompt shows them, and the turns returned are the stored ones.
        """
        messages: list[BaseMessage] = []
        for turn in turns:
            answer = turn.answer if answer_limit is None else turn.answer[:answer_limit]
            messages += [HumanMessage(turn.question), AIMessage(answer)]
        # `start_on="human"` keeps a pair whole: the oldest messages go first, and what is left never opens with an answer.
        kept = trim_messages(
            messages,
            max_tokens=allowance,
            token_counter=count_tokens_approximately,
            strategy="last",
            start_on="human",
            allow_partial=False,
        )
        count = len(kept) // 2
        return list(turns[len(turns) - count :])

    @staticmethod
    def take_oldest(
        turns: Sequence[StoredTurn], allowance: int, answer_limit: int | None = None
    ) -> int:
        """How many of the oldest whole turns fit `allowance`: the batch a summary call is given; 0 when even the first does not.

        The count is made as `trim_turns` counts, so a turn is never split and the answers are counted at `answer_limit`.
        """
        taken = 0
        used = 0
        for turn in turns:
            answer = turn.answer if answer_limit is None else turn.answer[:answer_limit]
            cost = PromptBudget.count([HumanMessage(turn.question), AIMessage(answer)])
            if used + cost > allowance:
                break
            used += cost
            taken += 1
        return taken

    def check_answer(self, messages: Sequence[BaseMessage]) -> bool:
        """Whether the answering prompt and the room kept for the answer fit `num_ctx`; when not, a warning with the numbers and never the text (D8)."""
        used = self.count(messages)
        if used + self.answer_reserve <= self.num_ctx:
            return True
        logger.warning(
            "the chat prompt is about %d tokens and %d are kept for the answer, which does not fit the context of %d: Ollama would cut its start",
            used,
            self.answer_reserve,
            self.num_ctx,
        )
        return False
