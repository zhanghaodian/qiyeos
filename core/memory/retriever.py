"""
HybridRetriever — BM25 + Embedding cosine similarity for memory retrieval.

Replaces the naive substring matching with a proper hybrid search:
  1. BM25 for keyword-level relevance (good for exact terms)
  2. Cosine similarity on embeddings for semantic relevance (good for synonyms)
  3. Weighted combination → ranked results
"""

import numpy as np
import jieba
from rank_bm25 import BM25Okapi

from .store import MemoryStore, MemoryEntry


class HybridRetriever:
    """BM25 + vector cosine hybrid search over shared memories."""

    def __init__(self, store: MemoryStore, llm_client,
                 bm25_weight: float = 0.3, vec_weight: float = 0.7):
        self._store = store
        self._llm = llm_client
        self.bm25_weight = bm25_weight
        self.vec_weight = vec_weight

    # ── Embedding helpers ──

    async def compute_embedding(self, text: str) -> bytes:
        """Get embedding from API and return as bytes for SQLite storage."""
        vec = await self._llm.embedding(text[:512])  # truncate long text
        return np.array(vec, dtype=np.float32).tobytes()

    @staticmethod
    def _bytes_to_vec(data: bytes) -> np.ndarray:
        return np.frombuffer(data, dtype=np.float32)

    @staticmethod
    def _cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
        dot = np.dot(a, b)
        norm = np.linalg.norm(a) * np.linalg.norm(b)
        if norm == 0:
            return 0.0
        return float(dot / norm)

    # ── Index: compute & store embedding for a memory entry ──

    async def index_entry(self, entry: MemoryEntry) -> None:
        """Compute embedding for a memory entry and persist it."""
        text = f"{entry.key} {entry.value}"
        entry.embedding = await self.compute_embedding(text)
        self._store.put(entry)

    async def backfill_embeddings(self) -> int:
        """Compute embeddings for all shared memories that don't have one yet."""
        all_shared = self._store.query_shared()
        to_fill = [e for e in all_shared if not e.embedding]
        if not to_fill:
            return 0

        # Batch embed for efficiency
        texts = [f"{e.key} {e.value}"[:512] for e in to_fill]
        try:
            vectors = await self._llm.embeddings_batch(texts)
            for entry, vec in zip(to_fill, vectors):
                entry.embedding = np.array(vec, dtype=np.float32).tobytes()
                self._store.put(entry)
            return len(to_fill)
        except Exception:
            # Fallback: embed one by one
            count = 0
            for entry in to_fill:
                try:
                    await self.index_entry(entry)
                    count += 1
                except Exception:
                    pass
            return count

    # ── Search ──

    async def search(self, query: str, top_k: int = 5) -> list[MemoryEntry]:
        """Hybrid search: BM25 + cosine similarity."""
        all_shared = self._store.query_shared()
        if not all_shared:
            return []

        # ── BM25 scoring ──
        tokenized_docs = [list(jieba.cut(f"{e.key} {e.value}")) for e in all_shared]
        query_tokens = list(jieba.cut(query))

        bm25 = BM25Okapi(tokenized_docs)
        bm25_scores = bm25.get_scores(query_tokens)

        # Normalize BM25 scores to [0, 1]
        bm25_max = max(bm25_scores) if max(bm25_scores) > 0 else 1.0
        bm25_norm = bm25_scores / bm25_max

        # ── Cosine similarity scoring ──
        vec_scores = np.zeros(len(all_shared))
        try:
            query_embedding = await self._llm.embedding(query[:512])
            query_vec = np.array(query_embedding, dtype=np.float32)

            for i, entry in enumerate(all_shared):
                if entry.embedding:
                    doc_vec = self._bytes_to_vec(entry.embedding)
                    vec_scores[i] = self._cosine_sim(query_vec, doc_vec)
        except Exception:
            # If embedding API fails, fall back to BM25 only
            self.bm25_weight = 1.0
            self.vec_weight = 0.0

        # Normalize cosine scores to [0, 1]
        vec_max = max(vec_scores) if max(vec_scores) > 0 else 1.0
        vec_norm = vec_scores / vec_max

        # ── Hybrid score ──
        combined = self.bm25_weight * bm25_norm + self.vec_weight * vec_norm

        # Rank and return top_k
        ranked_indices = np.argsort(combined)[::-1][:top_k]

        results = []
        for idx in ranked_indices:
            if combined[idx] > 0.05:  # filter out near-zero relevance
                results.append(all_shared[idx])

        return results
