"""What a run measured with, read from the retrieval service the eval built, and a line to print about it. Tasks: RAG-6.2.a (ADR-136), RAG-6.3 (ADR-137), RAG-6.5 (ADR-142), RAG-6.7 (ADR-144), RAG-6.8 (ADR-145), RAG-6.9 (ADR-146), RAG-6.11 (ADR-149).

The values come from the service object and not from `Settings`: a second copy of the settings is how a run could say `vector` and measure
`hybrid`, which is the bug this class exists to rule out (P2).
"""

from app.config import Settings
from app.schemas.eval.score_history import PROMPT_SETTING, RunSettings
from app.services.embedding.context_writer import (
    NUM_CTX,
    NUM_PREDICT,
    PROMPT_VERSION,
    WINDOW_SIZE,
)
from app.services.embedding.entity_extractor import NUM_PREDICT as GRAPH_NUM_PREDICT
from app.services.embedding.entity_extractor import PROMPT_VERSION as GRAPH_PROMPT
from app.services.retrievals.graph_rag.reader import (
    GRAPH_DEPTH,
    GRAPH_MAX_ENTITY_CHUNKS,
)
from app.services.retrievals.service import RetrievalService
from utils.eval.preflight import RerankPreflight
from utils.prompt_literals import PromptLiterals


class RunSettingsBuilder:
    @staticmethod
    def technique(
        service: RetrievalService, rerank_model: str | None
    ) -> dict[str, object]:
        """The settings of the techniques; a value that does not apply is left out, so it takes run 0's value."""
        values: dict[str, object] = {"retrieval_mode": service.mode}
        if service.mode == "hybrid":
            values |= {"rrf_k": service.rrf_k, "candidates": service.candidates}
        if service.reranker is not None:
            values |= {
                "rerank": True,
                "rerank_candidates": service.rerank_candidates,
                # Missing here is refused by `RunSettings` ("is required"), not guessed.
                "rerank_model": None
                if rerank_model is None
                else RerankPreflight.file_name(rerank_model),
            }
        if service.small_to_big:
            values["small_to_big"] = True
        if service.contextual:
            values |= {
                "contextual": True,
                "context_prompt": PROMPT_VERSION,
                "context_window": WINDOW_SIZE,
                "context_num_ctx": NUM_CTX,
                "context_num_predict": NUM_PREDICT,
            }
        if service.query_expander is not None:
            values |= {
                "multi_query": True,
                "multi_query_variants": service.query_expander.variants,
            }
        if service.passage_generator is not None:
            values["hyde"] = True
        if service.section_extractor is not None:
            values["self_query"] = True
        if service.graph_rag is not None:
            # The chunks the extraction left out are read from the build, which the service does not know: `build` adds `graph_failed_chunks`.
            values |= {
                "graph": True,
                "graph_prompt": GRAPH_PROMPT,
                "graph_depth": GRAPH_DEPTH,
                "graph_max_entity_chunks": GRAPH_MAX_ENTITY_CHUNKS,
                "graph_num_predict": GRAPH_NUM_PREDICT,
            }
        if service.mmr_lambda is not None:
            values |= {
                "mmr": True,
                "mmr_lambda": service.mmr_lambda,
                "mmr_candidates": service.mmr_candidates,
            }
        return values

    @staticmethod
    def build(
        settings: Settings,
        service: RetrievalService,
        *,
        k: int,
        stored_chunks: int,
        corpus_digest: str,
        ragas_version: str,
        rerank_model: str | None,
        graph_failed_chunks: int | None = None,
    ) -> RunSettings:
        values: dict[str, object] = {
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "stored_chunks": stored_chunks,
            "corpus_digest": corpus_digest,
            "embedding_model": settings.ollama_emb_model,
            "chat_model": settings.ollama_llm_model,
            "judge_model": settings.ollama_llm_model,
            "top_k": settings.retrieval_top_k,
            "max_distance": settings.retrieval_max_distance,
            "k": k,
            "ragas_version": ragas_version,
            # What the answering model and the judge were asked for (RAG-6.12): the one value every chat-model call of the run sends.
            "num_ctx": settings.chat_num_ctx,
            **RunSettingsBuilder.technique(service, rerank_model),
            # Left out without the graph; with it and no count, `RunSettings` refuses the run ("is required"), not a guess.
            **(
                {"graph_failed_chunks": graph_failed_chunks}
                if service.graph_rag is not None
                else {}
            ),
            # The grader is built from the settings (`ChunkGrader.from_settings`), so this is where the answers' loop is read from.
            **(
                {
                    "corrective": True,
                    "corrective_max_retries": settings.chat_corrective_max_retries,
                }
                if settings.chat_corrective
                else {}
            ),
            # The sizes are read when the children are built, so they come from the settings and not from the service.
            **(
                {
                    "child_chunk_size": settings.child_chunk_size,
                    "child_chunk_overlap": settings.child_chunk_overlap,
                }
                if service.small_to_big
                else {}
            ),
        }
        # RAG-7.5 (ADR-154): read from the prompts themselves, once the settings that say which of them the run used are known.
        return RunSettings.model_validate(
            {**values, "prompts": RunSettingsBuilder.prompts(values)}
        )

    @staticmethod
    def prompts(values: dict[str, object]) -> dict[str, int]:
        """The version of each prompt the run used whose wording is not run 0's: the answer prompts always, the others with their technique on."""
        return {
            prompt.name: prompt.version
            for prompt in PromptLiterals.prompts()
            if prompt.name in PROMPT_SETTING
            and prompt.version != 1
            and (
                PROMPT_SETTING[prompt.name] is None
                or values.get(PROMPT_SETTING[prompt.name] or "")
            )
        }

    @staticmethod
    def corrective_retries(settings: Settings) -> int | None:
        """The retry limit of the corrective loop while it is on, else `None`: what `describe` is told, so a run with the loop off prints as before."""
        return (
            settings.chat_corrective_max_retries if settings.chat_corrective else None
        )

    @staticmethod
    def describe(
        service: RetrievalService,
        rerank_model: str | None,
        corrective_max_retries: int | None = None,
    ) -> str:
        """The line of the report header: what the search was, in words (RAG-6.10.a: and the loop, when it is on)."""
        parts = [f"retrieval {service.mode}"]
        if service.mode == "hybrid":
            parts.append(f"rrf_k={service.rrf_k} candidates={service.candidates}")
        if service.reranker is None:
            parts.append("no reranker")
        else:
            parts.append(
                f"reranked by {rerank_model} over a pool of {service.rerank_candidates}"
            )
        if service.small_to_big:
            parts.append("small-to-big")
        if service.contextual:
            parts.append(f"contextual (prompt {PROMPT_VERSION})")
        if service.query_expander is not None:
            parts.append(f"multi-query of {service.query_expander.variants} variants")
        if service.passage_generator is not None:
            parts.append("HyDE")
        if service.section_extractor is not None:
            parts.append("self-query")
        if service.graph_rag is not None:
            parts.append(f"graph (prompt {GRAPH_PROMPT})")
        if service.mmr_lambda is not None:
            parts.append(
                f"MMR lambda={service.mmr_lambda} with {service.mmr_candidates} candidates"
            )
        if corrective_max_retries is not None:
            parts.append(f"corrective (max {corrective_max_retries} retries)")
        return " · ".join(parts)
