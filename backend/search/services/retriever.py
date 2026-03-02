"""
Retriever — searches Qdrant for chunks most similar to the query.
"""
import time
from sentence_transformers import SentenceTransformer
from qdrant_client import QdrantClient
from django.conf import settings


class Retriever:
    """Embeds a query and searches Qdrant for relevant chunks."""

    _model = None

    def __init__(self):
        if Retriever._model is None:
            Retriever._model = SentenceTransformer(settings.EMBEDDING_MODEL)
        self.model = Retriever._model
        self.client = QdrantClient(host=settings.QDRANT_HOST, port=settings.QDRANT_PORT)
        self.collection = settings.QDRANT_COLLECTION

    def search(self, query: str, workspace_id: str, top_k: int = None):
        """Search for relevant chunks in a workspace.

        Args:
            query: The user's question.
            workspace_id: Filter results to this workspace.
            top_k: Number of results to return (default: settings.RAG_TOP_K).

        Returns:
            dict with keys: chunks (list of results), time_ms (int)
        """
        top_k = top_k or settings.RAG_TOP_K

        start = time.time()

        # Embed the query
        query_vector = self.model.encode(query).tolist()

        # Search Qdrant with workspace filter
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

        elapsed_ms = int((time.time() - start) * 1000)

        chunks = []
        for hit in results.points:
            chunks.append({
                "content": hit.payload.get("content", ""),
                "score": hit.score,
                "document_id": hit.payload.get("document_id", ""),
                "filename": hit.payload.get("filename", ""),
                "chunk_index": hit.payload.get("chunk_index", 0),
            })

        return {"chunks": chunks, "time_ms": elapsed_ms}
