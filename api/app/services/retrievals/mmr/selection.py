"""The MMR pick itself, on plain numbers. Task: RAG-6.7 (ADR-144).

Chunks are picked one at a time: the one with the highest `lam · relevance − (1 − lam) · (its highest similarity to a chunk already picked)`.
Relevance is the chunk's place in the pool, `1 − position / pool size`, and not its cosine similarity to the question: that would drop the
keyword ranking of hybrid and the fusion of a planning step.
"""

import math
from collections.abc import Sequence


class MmrSelection:
    @staticmethod
    def similarities(vectors: Sequence[Sequence[float]]) -> list[list[float]]:
        """The cosine similarity of every pair of vectors."""
        units = []
        for vector in vectors:
            length = math.sqrt(math.sumprod(vector, vector))
            units.append([value / length for value in vector])
        return [[math.sumprod(first, second) for second in units] for first in units]

    @staticmethod
    def order(similarity: Sequence[Sequence[float]], lam: float, k: int) -> list[int]:
        """The positions of the `k` picked chunks, in the order of picking; equal scores keep the order of the pool.

        `similarity` is square and in pool order. With `lam` 1 the result is the pool order; the first pick is always position 0.
        """
        size = len(similarity)
        picked: list[int] = []
        left = list(range(size))
        # The highest similarity of each position to what is picked; 0 while nothing is.
        closest = [0.0] * size
        while left and len(picked) < k:
            # `max` keeps the first of equals, and `left` stays in pool order.
            best = max(
                left,
                key=lambda index: lam * (1 - index / size) - (1 - lam) * closest[index],
            )
            left.remove(best)
            for index in left:
                value = similarity[index][best]
                closest[index] = value if not picked else max(closest[index], value)
            picked.append(best)
        return picked
