"""
Hybrid Retriever — combines Qdrant vector search with Postgres keyword search
using Reciprocal Rank Fusion (RRF) for result merging.
"""
import time
import logging
from concurrent.futures import ThreadPoolExecutor
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from django.conf import settings

from .keyword_searcher import KeywordSearcher

logger = logging.getLogger(__name__)


class Retriever:
    """Runs both semantic (Qdrant) and keyword (Postgres) search, then merges results via RRF."""

    _model = None
    RRF_K = 60  # standard RRF constant

    def __init__(self):
        if Retriever._model is None:
            Retriever._model = SentenceTransformer(settings.EMBEDDING_MODEL)
        self.model = Retriever._model
        self.client = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)
        self.collection = settings.QDRANT_COLLECTION
        self.keyword_searcher = KeywordSearcher()

    def search(self, query: str, workspace_id: str, top_k: int = None):
        """Hybrid search: vector + keyword, merged via Reciprocal Rank Fusion.

        Args:
            query: The user's question.
            workspace_id: Filter results to this workspace.
            top_k: Number of final results to return.

        Returns:
            dict with keys: chunks (list), time_ms (int), search_type (str)
        """
        top_k = top_k or settings.RAG_TOP_K
        start = time.time()

        # Run both searches in parallel
        # Fetch more candidates than top_k so RRF has good coverage
        candidate_k = top_k * 3

        # Vector search runs in a worker thread; keyword search (Django ORM) stays on
        # this thread so it reuses this thread's DB connection.
        with ThreadPoolExecutor(max_workers=1) as executor:
            vector_future = executor.submit(self._vector_search, query, workspace_id, candidate_k)
            keyword_chunks = self._keyword_search(query, workspace_id, candidate_k)
            vector_chunks = vector_future.result()

        # Determine search type for logging
        if vector_chunks and keyword_chunks:
            search_type = "hybrid"
        elif vector_chunks:
            search_type = "vector_only"
        elif keyword_chunks:
            search_type = "keyword_only"
        else:
            search_type = "no_results"

        # Merge via Reciprocal Rank Fusion
        merged = self._reciprocal_rank_fusion(vector_chunks, keyword_chunks, top_k)

        elapsed_ms = int((time.time() - start) * 1000)

        logger.info(
            f"Hybrid search: {len(vector_chunks)} vector + {len(keyword_chunks)} keyword "
            f"-> {len(merged)} merged results ({search_type}, {elapsed_ms}ms)"
        )

        return {"chunks": merged, "time_ms": elapsed_ms, "search_type": search_type}

    def _vector_search(self, query: str, workspace_id: str, top_k: int) -> list[dict]:
        """Semantic search via Qdrant."""
        try:
            query_vector = self.model.encode(query).tolist()

            from qdrant_client.models import models
            results = self.client.query_points(
                collection_name=self.collection,
                query=query_vector,
                query_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="workspace_id",
                            match=models.MatchValue(value=workspace_id),
                        )
                    ]
                ),
                limit=top_k,
                score_threshold=settings.RAG_SCORE_THRESHOLD,
            )

            chunks = []
            for hit in results.points:
                chunks.append({
                    "content": hit.payload.get("content", ""),
                    "score": hit.score,
                    "document_id": hit.payload.get("document_id", ""),
                    "filename": hit.payload.get("filename", ""),
                    "chunk_index": hit.payload.get("chunk_index", 0),
                    "section_title": hit.payload.get("section_title", ""),
                })
            return chunks

        except Exception as e:
            logger.warning(f"Vector search failed: {e}")
            return []

    def _keyword_search(self, query: str, workspace_id: str, top_k: int) -> list[dict]:
        """Keyword search via Postgres full-text search."""
        try:
            return self.keyword_searcher.search(query, workspace_id, top_k)
        except Exception as e:
            logger.warning(f"Keyword search failed: {e}")
            return []

    def _reciprocal_rank_fusion(
        self, vector_results: list[dict], keyword_results: list[dict], top_k: int
    ) -> list[dict]:
        """Merge two ranked lists using Reciprocal Rank Fusion.

        RRF score = sum(1 / (k + rank)) across all lists where the item appears.
        k is a constant (typically 60) that reduces the impact of high rankings.
        """
        # Build a map of unique chunks by (document_id, chunk_index)
        chunk_map = {}  # key -> {"chunk": dict, "rrf_score": float}

        for rank, chunk in enumerate(vector_results):
            key = (chunk["document_id"], chunk["chunk_index"])
            if key not in chunk_map:
                chunk_map[key] = {"chunk": chunk, "rrf_score": 0.0}
            chunk_map[key]["rrf_score"] += 1.0 / (self.RRF_K + rank + 1)

        for rank, chunk in enumerate(keyword_results):
            key = (chunk["document_id"], chunk["chunk_index"])
            if key not in chunk_map:
                chunk_map[key] = {"chunk": chunk, "rrf_score": 0.0}
            chunk_map[key]["rrf_score"] += 1.0 / (self.RRF_K + rank + 1)

        # Sort by RRF score descending
        sorted_items = sorted(chunk_map.values(), key=lambda x: x["rrf_score"], reverse=True)

        # Return top_k with RRF score as the final score
        results = []
        for item in sorted_items[:top_k]:
            chunk = item["chunk"]
            chunk["score"] = round(item["rrf_score"], 4)
            results.append(chunk)

        return results
