"""
RAG Agent — uses query planning, Gemini tool-calling, and response validation.

Flow:
1. QueryPlanner checks cache and classifies the query
2. If cached, return immediately
3. If conversational, skip tools and answer directly
4. If multi-part, decompose and search each sub-query
5. If simple, let Gemini decide via tool-calling
6. Validate the response for groundedness
7. Cache the result
"""
import logging
from google import genai
from google.genai import types
from django.conf import settings

from search.services.retriever import Retriever
from search.services.validator import ResponseValidator
from .planner import QueryPlanner, QueryType

logger = logging.getLogger(__name__)

# Tool definition for Gemini
SEARCH_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="search_documents",
            description="Search the workspace's knowledge base for relevant information. Use this when the user asks about specific documents, facts, or information that might be stored in their uploaded documents.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "query": types.Schema(
                        type=types.Type.STRING,
                        description="The search query to find relevant document chunks"
                    ),
                },
                required=["query"],
            ),
        )
    ]
)


class Agent:
    """Conversational RAG agent with query planning, tool-calling, and validation."""

    SYSTEM_PROMPT = (
        "You are a helpful knowledge assistant for a workspace. "
        "You have access to a tool called 'search_documents' that searches the user's uploaded documents. "
        "Use this tool when the user asks about information that might be in their documents. "
        "For general questions (greetings, math, common knowledge), answer directly without using tools. "
        "When you use search results, cite the source document filenames. "
        "Be concise and helpful."
    )

    def __init__(self):
        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model = settings.GEMINI_MODEL
        self.retriever = Retriever()
        self.validator = ResponseValidator()
        self.planner = QueryPlanner()

    def run(self, messages: list[dict], workspace_id: str) -> dict:
        """Run the agent for one turn.

        Args:
            messages: Conversation history as [{"role": "user/assistant", "content": "..."}]
            workspace_id: The workspace to search in.

        Returns:
            dict with keys: content, sources, tool_used, confidence, validation
        """
        current_query = messages[-1]["content"] if messages else ""

        # Step 1: Plan the query
        plan = self.planner.plan(current_query, workspace_id, messages)

        # Step 2: Check cache
        if plan["cached_result"]:
            cached = plan["cached_result"]
            return {
                "content": cached["content"],
                "sources": cached.get("sources", []),
                "tool_used": False,
                "confidence": cached.get("confidence", 1.0),
                "validation": {"grounded": True, "issues": []},
                "from_cache": True,
            }

        # Step 3: Handle based on query type
        if plan["query_type"] == QueryType.MULTI_PART and plan["sub_queries"]:
            result = self._handle_multi_part(messages, workspace_id, plan["sub_queries"])
        else:
            # SIMPLE and CONVERSATIONAL both go through Gemini (it decides whether to use tools)
            result = self._handle_single_query(messages, workspace_id)

        # Step 4: Cache the result (only for tool-based answers)
        if result.get("tool_used"):
            self.planner.cache_result(plan["cache_key"], result)

        return result

    def _handle_single_query(self, messages: list[dict], workspace_id: str) -> dict:
        """Handle a single query through Gemini with tool-calling."""
        contents = self._build_contents(messages)

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=self.SYSTEM_PROMPT,
                    tools=[SEARCH_TOOL],
                    temperature=0.4,
                    max_output_tokens=1024,
                ),
            )
        except Exception as e:
            logger.error(f"Gemini call failed: {e}")
            return self._error_result(str(e))

        candidate = response.candidates[0]
        part = candidate.content.parts[0]

        if part.function_call:
            return self._handle_tool_call(contents, candidate, workspace_id)
        else:
            return {
                "content": response.text,
                "sources": [],
                "tool_used": False,
                "confidence": 1.0,
                "validation": {"grounded": True, "issues": []},
            }

    def _handle_multi_part(self, messages: list[dict], workspace_id: str, sub_queries: list[str]) -> dict:
        """Handle multi-part queries by searching each sub-query and merging context."""
        logger.info(f"Multi-part query decomposed into {len(sub_queries)} sub-queries")

        # Search for each sub-query and collect all chunks
        all_chunks = []
        seen_keys = set()

        for sq in sub_queries:
            search_result = self.retriever.search(sq, workspace_id)
            for chunk in search_result["chunks"]:
                key = (chunk["document_id"], chunk["chunk_index"])
                if key not in seen_keys:
                    all_chunks.append(chunk)
                    seen_keys.add(key)

        if not all_chunks:
            return {
                "content": "I searched for relevant information across your documents but couldn't find anything matching your question.",
                "sources": [],
                "tool_used": True,
                "confidence": 0.5,
                "validation": {"grounded": True, "issues": []},
            }

        # Build combined context and ask Gemini to answer
        context = "\n\n---\n\n".join([
            f"[{c['filename']}, chunk {c['chunk_index']}]: {c['content']}"
            for c in all_chunks
        ])

        contents = self._build_contents(messages)
        # Inject the combined search results as a system-level context
        prompt_with_context = (
            f"The following information was retrieved from the user's documents by searching "
            f"for multiple aspects of their question:\n\n{context}\n\n"
            f"Use this information to provide a comprehensive answer. Cite source filenames."
        )
        contents.append(types.Content(
            role="user",
            parts=[types.Part.from_text(text=prompt_with_context)],
        ))

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=self.SYSTEM_PROMPT,
                    temperature=0.3,
                    max_output_tokens=1024,
                ),
            )
            answer = response.text
        except Exception as e:
            answer = f"I found relevant documents but couldn't generate a response. Error: {e}"

        # Build sources
        sources = self._deduplicate_sources(all_chunks)

        # Validate
        validation = self.validator.validate(answer, all_chunks, workspace_id)

        if validation['confidence'] is None:
            answer += "\n\n*Note: This answer could not be verified against the available documents.*"
        elif validation['confidence'] < 0.4:
            answer += "\n\n*Note: This answer may not be fully supported by the available documents.*"

        return {
            "content": answer,
            "sources": sources,
            "tool_used": True,
            "confidence": validation['confidence'],
            "validation": {
                "grounded": validation['grounded'],
                "issues": validation['issues'],
            },
        }

    def _handle_tool_call(self, contents: list, candidate, workspace_id: str) -> dict:
        """Handle a tool call from Gemini."""
        func = candidate.content.parts[0].function_call
        search_query = func.args.get("query", "")
        logger.info(f"Agent tool call: search_documents('{search_query}')")

        search_result = self.retriever.search(search_query, workspace_id)
        chunks = search_result["chunks"]

        if not chunks:
            tool_response = "No relevant documents found for this query."
            sources = []
        else:
            tool_response = "\n\n---\n\n".join([
                f"[{c['filename']}, chunk {c['chunk_index']}]: {c['content']}"
                for c in chunks
            ])
            sources = [{"filename": c["filename"], "document_id": c["document_id"], "relevance": round(c["score"], 3)} for c in chunks]

        # Send tool result back to Gemini
        contents.append(candidate.content)
        contents.append(types.Content(
            role="user",
            parts=[types.Part.from_function_response(
                name="search_documents",
                response={"result": tool_response},
            )],
        ))

        try:
            final_response = self.client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=self.SYSTEM_PROMPT,
                    temperature=0.3,
                    max_output_tokens=1024,
                ),
            )
            answer = final_response.text
        except Exception as e:
            answer = f"I found relevant documents but couldn't generate a response. Error: {e}"

        unique_sources = self._deduplicate_sources(
            [{"document_id": s["document_id"], "filename": s["filename"]} for s in sources]
        ) if sources else []

        # Validate
        validation = self.validator.validate(answer, chunks, workspace_id)

        if validation['confidence'] is None:
            answer += "\n\n*Note: This answer could not be verified against the available documents.*"
        elif validation['confidence'] < 0.4:
            answer += "\n\n*Note: This answer may not be fully supported by the available documents.*"

        return {
            "content": answer,
            "sources": unique_sources,
            "tool_used": True,
            "confidence": validation['confidence'],
            "validation": {
                "grounded": validation['grounded'],
                "issues": validation['issues'],
            },
        }

    def _build_contents(self, messages: list[dict]) -> list:
        """Convert message dicts to Gemini Content objects."""
        contents = []
        for msg in messages:
            role = "user" if msg["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))
        return contents

    def _deduplicate_sources(self, chunks: list[dict]) -> list[dict]:
        """Remove duplicate sources by document_id."""
        seen = set()
        unique = []
        for c in chunks:
            doc_id = c.get("document_id", "")
            if doc_id and doc_id not in seen:
                unique.append({
                    "document_id": doc_id,
                    "filename": c.get("filename", ""),
                    "relevance": round(c.get("score", 0), 3) if "score" in c else None,
                })
                seen.add(doc_id)
        return unique

    def _error_result(self, error: str) -> dict:
        return {
            "content": f"Sorry, I couldn't process your request. Error: {error}",
            "sources": [],
            "tool_used": False,
            "confidence": 0.0,
            "validation": {"grounded": False, "issues": [error]},
        }
