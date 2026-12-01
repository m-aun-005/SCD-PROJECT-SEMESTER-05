# ADR-0002: Hybrid Search with Reranking for Knowledge Base (M6)

- **Title**: Hybrid Search with Reciprocal Rank Fusion and Reranking
- **Status**: Accepted
- **Context**: Pure vector similarity misses exact product and tool names (e.g., `LogSniff`, `PromptGuard`, `PgExplain`), while pure keyword matching misses paraphrased pain points.
- **Options**:
  1. Dense vector search only.
  2. Keyword / BM25 search only.
  3. Hybrid search (BM25 + dense vector similarity combined via Reciprocal Rank Fusion) with metadata filters and exact-phrase/niche/freshness reranking.
- **Decision**: Option 3 — Hybrid search with RRF and feature reranking.
- **Why**: Achieves >= 0.75 Recall@5 and >= 0.70 MRR across the 20-query evaluation suite (`eval/retrieval/queries.yaml`) while keeping RAM minimal on an 8 GB laptop.
- **Cost**: Slightly higher per-query CPU work (~2–10 ms on 4,400 chunks), zero extra external GPU/RAM overhead locally, and optional Qdrant sync in Docker/K8s.
- **AI use**: Drafted by AI, verified with the 20-query automated retrieval quality gate.
