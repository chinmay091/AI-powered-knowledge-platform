"""
Keyword searcher using Postgres full-text search.
Provides BM25-style keyword matching alongside the vector search.
"""
import re

from django.contrib.postgres.search import SearchQuery, SearchRank
from documents.models import Chunk


class KeywordSearcher:
    """Searches chunks using Postgres full-text search (tsvector/tsquery)."""

    def search(self, query: str, workspace_id: str, top_k: int = 10) -> list[dict]:
        """Run a keyword search against the Chunk table.

        Args:
            query: The user's search text.
            workspace_id: Filter to this workspace.
            top_k: Number of results to return.

        Returns:
            List of dicts with keys: content, score, document_id, filename, chunk_index
        """
        # OR the query's words: websearch/plain queries AND every word, so a natural-language
        # question rarely matched any chunk. Ranking puts chunks matching more words first.
        # \w+ keeps tsquery operators out of the user's text.
        words = re.findall(r'\w+', query.lower())
        if not words:
            return []
        search_query = SearchQuery(' | '.join(words), config='english', search_type='raw')

        results = (
            Chunk.objects
            .filter(
                document__workspace_id=workspace_id,
                search_vector__isnull=False,
            )
            .filter(search_vector=search_query)
            .annotate(rank=SearchRank('search_vector', search_query))
            .order_by('-rank')
            .select_related('document')
            [:top_k]
        )

        chunks = []
        for chunk in results:
            chunks.append({
                "content": chunk.content,
                "score": float(chunk.rank),
                "document_id": str(chunk.document_id),
                "filename": chunk.document.filename,
                "chunk_index": chunk.chunk_index,
                "section_title": chunk.section_title,
            })

        return chunks
