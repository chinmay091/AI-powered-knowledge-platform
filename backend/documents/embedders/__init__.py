"""
Embedding generator using Sentence Transformers (local, no API key needed).
"""
from sentence_transformers import SentenceTransformer
from django.conf import settings


class EmbeddingGenerator:
    """Generates vector embeddings locally using Sentence Transformers."""

    _model = None  # class-level cache so model loads only once

    def __init__(self):
        if EmbeddingGenerator._model is None:
            EmbeddingGenerator._model = SentenceTransformer(settings.EMBEDDING_MODEL)
        self.model = EmbeddingGenerator._model

    def embed(self, text: str) -> list[float]:
        """Generate embedding for a single text string."""
        return self.model.encode(text).tolist()

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings for multiple texts at once."""
        if not texts:
            return []
        embeddings = self.model.encode(texts)
        return embeddings.tolist()
