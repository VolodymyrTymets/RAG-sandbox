# RAG-5.5 memory measurements (R1, 2026-12-16)

16 GB Mac, Docker VM 7.75 GiB, Langfuse 4.99.0, `qwen3:8b` and `bge-m3` loaded in Ollama.

## Container memory
| State | Langfuse (6 containers) | ClickHouse alone |
|-------|-------------------------|------------------|
| idle, just started | about 2.4 GiB | 784 MiB |
| after the chats below | about 3.1 GiB | 1.9 GiB |

The app's 7 containers used about 1.15 GiB after the chats. No container was OOM-killed.

## Model speed, Langfuse running against stopped
The same prompt sent straight to Ollama: `qwen3:8b`, temperature 0, seed 1, 300 tokens, one `bge-m3` embedding before each run, one warm-up not counted, three runs.

| State | tokens/s | total per run |
|-------|----------|---------------|
| stopped | 18.3, 18.2, 17.9 | 16.5 to 16.8 s |
| running | 17.5, 17.5, 17.7 | 17.0 to 17.2 s |

About 3% slower with Langfuse running, far from the plan's stop rule (more than twice as slow). The app containers ran in both states, with no chat traffic.

## Host
macOS reported 18 to 20% of memory free and about 9.5 of 10 GB of swap in use, with Langfuse running and also just after it was stopped. How much of the swap Langfuse caused is not known.

## Chats
Nine turns through the web client while the corpus was still being ingested: model calls took 6 to 32 s. Not a comparison, because ingestion was competing for Ollama.
