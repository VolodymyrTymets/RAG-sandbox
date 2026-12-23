"""The written contexts on disk (RAG-6.9, ADR-146)."""

from pathlib import Path

from app.services.embedding.context_cache import ContextCache


def key(
    *,
    model: str = "m",
    prompt_version: int = 1,
    window_size: int = 10,
    window_start: int = 0,
    num_ctx: int = 100,
    num_predict: int = 10,
    content_hash: str = "h",
    chunk: str = "c",
) -> str:
    return ContextCache.key(
        model=model,
        prompt_version=prompt_version,
        window_size=window_size,
        window_start=window_start,
        num_ctx=num_ctx,
        num_predict=num_predict,
        content_hash=content_hash,
        chunk=chunk,
    )


def test_every_part_of_the_key_changes_it() -> None:
    changed = [
        key(model="other"),
        key(prompt_version=2),
        key(window_size=11),
        key(window_start=10),
        key(num_ctx=101),
        key(num_predict=11),
        key(content_hash="i"),
        key(chunk="d"),
    ]

    assert len({key(), *changed}) == 9


def test_what_was_put_is_read_by_a_new_cache(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "contexts.jsonl"
    ContextCache(path).put("k", "about guards")

    assert ContextCache(path).get("k") == "about guards"
    assert ContextCache(path).get("other") is None


def test_half_a_line_is_ignored_and_the_next_one_is_not_glued_to_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "contexts.jsonl"
    ContextCache(path).put("k", "one")
    with path.open("a") as file:
        file.write('{"key": "half')

    ContextCache(path).put("next", "two")

    cache = ContextCache(path)
    assert (cache.get("k"), cache.get("next")) == ("one", "two")
