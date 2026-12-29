"""What a prompt's version is part of: the cache keys of ingestion and the token allowance of the summary. Task: RAG-7.5 (ADR-154).

The literals were computed from the code before the prompts moved to `app/prompt/` (the allowance from `main`'s own `SummaryWriter.INSTRUCTIONS`), so a git-ignored
cache written before the move stays valid after it (AC5).
"""

from app.graph.memory.summarize.utils.token_budget import PromptBudget
from app.prompt.embedding import CONTEXT_WRITE, ENTITY_EXTRACT
from app.prompt.memory import SUMMARY_INSTRUCTIONS
from app.services.embedding.context_cache import ContextCache
from app.services.embedding.context_writer import PROMPT_VERSION as CONTEXT_VERSION
from app.services.embedding.entity_cache import EntityCache
from app.services.embedding.entity_extractor import PROMPT_VERSION as ENTITY_VERSION


def test_the_versions_in_the_cache_keys_are_the_versions_of_the_prompts() -> None:
    assert (CONTEXT_VERSION, ENTITY_VERSION) == (1, 1)
    assert CONTEXT_VERSION == CONTEXT_WRITE.version
    assert ENTITY_VERSION == ENTITY_EXTRACT.version


def test_a_context_cache_key_is_what_it_was_before_the_move() -> None:
    key = ContextCache.key(
        model="qwen3:8b",
        prompt_version=CONTEXT_VERSION,
        window_size=40000,
        window_start=0,
        num_ctx=16384,
        num_predict=150,
        content_hash="abc",
        chunk="Guards decide.",
    )

    assert key == "977cd30c1ec19c276106789993126d99bdb6468df75d57516444ecf725e98d38"


def test_an_entity_cache_key_is_what_it_was_before_the_move() -> None:
    key = EntityCache.key(
        model="qwen3:8b",
        prompt_version=ENTITY_VERSION,
        num_predict=350,
        retry_temperature=0.3,
        retry_seed=7,
        source_path="guards.md",
        chunk="Guards decide.",
    )

    assert key == "3e25e3ea472bf9246a0c0a2073de85b23f8f8ae3905ed408583af8c7d5b9a25c"


def test_the_summary_allowance_counts_the_instructions_it_counted_before_the_move() -> (
    None
):
    budget = PromptBudget(
        num_ctx=4096, answer_reserve=1000, history_budget=1500, summary_max_tokens=300
    )

    allowance = budget.summary_allowance(
        SUMMARY_INSTRUCTIONS.template, "Earlier: pipes."
    )

    assert allowance == 3687
