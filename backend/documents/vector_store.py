"""
Qdrant vector database client for storing and searching embeddings.
"""
import uuid
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from django.conf import settings


class VectorStore:
    """Handles vector storage and retrieval with Qdrant."""

    def __init__(self):
        self.client = QdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
        )
        self.collection = settings.QDRANT_COLLECTION
        self.dimensions = settings.EMBEDDING_DIMENSIONS
        self._ensure_collection()

    def _ensure_collection(self):
        """Create the collection if it doesn't exist."""
        collections = [c.name for c in self.client.get_collections().collections]
        if self.collection not in collections:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(
                    size=self.dimensions,
                    distance=Distance.COSINE,
                ),
            )

    def upsert_vectors(self, points: list[dict]):
        """Store vectors with metadata in Qdrant.

        Args:
            points: List of dicts with keys: id, vector, payload
                payload should include: document_id, workspace_id, chunk_index, content
        """
        qdrant_points = [
            PointStruct(
                id=str(p['id']),
                vector=p['vector'],
                payload=p['payload'],
            )
            for p in points
        ]
        self.client.upsert(
            collection_name=self.collection,
            points=qdrant_points,
        )

    def delete_by_document(self, document_id: str):
        """Delete all vectors for a specific document."""
        self.client.delete(
            collection_name=self.collection,
            points_selector={
                "filter": {
                    "must": [
                        {"key": "document_id", "match": {"value": document_id}}
                    ]
                }
            },
        )
