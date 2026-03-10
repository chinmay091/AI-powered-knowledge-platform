"""
Query Planner — classifies, decomposes, and caches queries before execution.

Classifies queries into types:
- SIMPLE: direct lookup, single search needed
- MULTI_PART: needs decomposition into sub-queries
- CONVERSATIONAL: follow-up or greeting, no search needed

For MULTI_PART queries, decomposes into sub-queries, searches each, and merges context.
Caches answers per (workspace_id, query) to skip LLM calls for repeated questions.
"""
import hashlib
import json
import logging
import re
from google import genai
from google.genai import types
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class QueryType:
    SIMPLE = "simple"
    MULTI_PART = "multi_part"
    CONVERSATIONAL = "conversational"


class QueryPlanner:
    """Plans query execution: classify, decompose, cache."""

    CLASSIFICATION_PROMPT = (
        "You are a query classifier. Given a user's message, classify it into ONE of these types:\n\n"
        "1. CONVERSATIONAL — greetings, thanks, follow-ups referencing prior chat, or general knowledge "
        "questions that don't need document search (e.g. 'hi', 'thanks', 'what is python?')\n"
        "2. SIMPLE — a straightforward question that can be answered with a single search "
        "(e.g. 'What is the leave policy?', 'Find the expenses for Q3')\n"
        "3. MULTI_PART — a complex question that involves comparison, multiple topics, or needs "
        "information from different sections (e.g. 'Compare the leave policy with the expense policy', "
        "'What are the requirements for both frontend and backend roles?')\n\n"
        "Respond with ONLY a JSON object:\n"
        '{"type": "simple|multi_part|conversational", '
        '"sub_queries": ["query1", "query2"]}\n\n'
        "Rules:\n"
        "- sub_queries should be an empty list for SIMPLE and CONVERSATIONAL\n"
        "- For MULTI_PART, decompose into 2-4 focused sub-queries\n"
        "- Each sub-query should be a self-contained search question\n"
    )

    def __init__(self):
        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model = settings.GEMINI_MODEL
        self.cache_ttl = getattr(settings, 'QUERY_CACHE_TTL', 3600)

    def plan(self, query: str, workspace_id: str, conversation_history: list = None) -> dict:
        """Plan how to handle a query.

        Args:
            query: The user's question.
            workspace_id: Current workspace.
            conversation_history: Previous messages for context.

        Returns:
            dict with keys:
                query_type (str), sub_queries (list[str]),
                cached_result (dict|None), cache_key (str)
        """
        cache_key = self._make_cache_key(query, workspace_id)

        # Check cache first
        cached = cache.get(cache_key)
        if cached:
            logger.info(f"Cache hit for query: {query[:50]}...")
            return {
                "query_type": QueryType.SIMPLE,
                "sub_queries": [],
                "cached_result": cached,
                "cache_key": cache_key,
            }

        # Classify the query
        classification = self._classify(query, conversation_history)

        return {
            "query_type": classification["type"],
            "sub_queries": classification.get("sub_queries", []),
            "cached_result": None,
            "cache_key": cache_key,
        }

    def cache_result(self, cache_key: str, result: dict):
        """Store a query result in cache."""
        try:
            # Only cache the essential fields to save memory
            cacheable = {
                "content": result.get("content", ""),
                "sources": result.get("sources", []),
                "confidence": result.get("confidence", 1.0),
            }
            cache.set(cache_key, cacheable, self.cache_ttl)
            logger.info(f"Cached query result (TTL={self.cache_ttl}s)")
        except Exception as e:
            logger.warning(f"Failed to cache result: {e}")

    def _classify(self, query: str, conversation_history: list = None) -> dict:
        """Classify a query using Gemini."""
        # Quick heuristics first to avoid an LLM call for obvious cases
        quick = self._quick_classify(query)
        if quick:
            return quick

        # Use Gemini for ambiguous cases
        prompt = f"User message: {query}"

        if conversation_history and len(conversation_history) > 1:
            recent = conversation_history[-3:]  # last 3 messages for context
            history_text = "\n".join([f"{m['role']}: {m['content']}" for m in recent])
            prompt = f"Recent conversation:\n{history_text}\n\nCurrent message: {query}"

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=self.CLASSIFICATION_PROMPT,
                    temperature=0.1,
                    max_output_tokens=256,
                ),
            )
            return self._parse_classification(response.text)

        except Exception as e:
            logger.warning(f"Query classification failed: {e}")
            # Default to SIMPLE on failure
            return {"type": QueryType.SIMPLE, "sub_queries": []}

    def _quick_classify(self, query: str) -> dict | None:
        """Heuristic-based classification for obvious cases (avoids LLM call)."""
        q = query.strip().lower()

        # Conversational patterns
        conversational_patterns = [
            r'^(hi|hello|hey|thanks|thank you|bye|goodbye)\b',
            r'^(how are you|what\'s up|good morning|good evening)',
            r'^(yes|no|ok|okay|sure|got it|understood)\b',
        ]
        for pattern in conversational_patterns:
            if re.match(pattern, q):
                return {"type": QueryType.CONVERSATIONAL, "sub_queries": []}

        # Multi-part indicators
        multi_part_indicators = [
            'compare', 'versus', ' vs ', 'difference between',
            'both', 'each', 'respectively', ' and also ',
            'on one hand', 'in contrast',
        ]
        if any(indicator in q for indicator in multi_part_indicators):
            return None  # need Gemini to decompose

        # Default: don't classify heuristically, let Gemini decide
        return None

    def _parse_classification(self, text: str) -> dict:
        """Parse the classification JSON from Gemini."""
        try:
            json_match = re.search(r'\{.*?\}', text, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
                query_type = data.get("type", "simple").lower()
                if query_type not in (QueryType.SIMPLE, QueryType.MULTI_PART, QueryType.CONVERSATIONAL):
                    query_type = QueryType.SIMPLE

                sub_queries = data.get("sub_queries", [])
                if not isinstance(sub_queries, list):
                    sub_queries = []

                return {"type": query_type, "sub_queries": sub_queries}
        except (json.JSONDecodeError, ValueError):
            pass

        return {"type": QueryType.SIMPLE, "sub_queries": []}

    def _make_cache_key(self, query: str, workspace_id: str) -> str:
        """Generate a cache key from query + workspace."""
        normalized = query.strip().lower()
        content = f"{workspace_id}:{normalized}"
        return f"query:{hashlib.sha256(content.encode()).hexdigest()[:16]}"
