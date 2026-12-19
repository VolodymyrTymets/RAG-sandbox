# RAG-6.8 — verification

## R0 — experiment before any code (2026-12-19)
Code: `main` (`977f21b`), `api` image rebuilt from it. Scripts are scratch, run with `docker compose exec -T api python -`.

- Dev database: 6489 live chunks, 107 MB.
- Cut at 300/50: **23,591 children**, median 227 characters, 886 under 40.
- Embedding 1000 of them with bge-m3 in batches of 32 took 29.9 s: about **11.7 min** for all.
- Throwaway `pgvector:0.8.7-pg16` container, 6489 parents and 23,591 random-vector children: table **133 MB**, the grouped child query
  **85 to 131 ms** (sequential scan, about 127k buffer hits and reads), the coverage query **4 ms**. Container memory 218 MB of the 7.75 GB
  Docker VM. `ollama ps` showed only `bge-m3` (664 MB) loaded.
- **The "before" for AC1:** `search(q, 5)` for 5 sample questions (not the golden dataset) in mode (vector, hybrid) x last stage (none, fake
  rerank, MMR) x planning (none, multi-query, HyDE, self-query, all fakes): 120 lists of chunk ids and distances, sha256
  `0d9da7f495669e77016dd889ed458e89135cf171b58baee715a426952d2679cd`.

Gate (build over 45 min, over 1 GB, or search over 0.5 s): **passed**.
