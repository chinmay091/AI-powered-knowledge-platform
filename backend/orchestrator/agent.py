"""
RAG Agent — uses Gemini tool-calling to decide when to search documents.
The agent can either answer directly or search the knowledge base first.
"""
import logging
from google import genai
from google.genai import types
from django.conf import settings

from search.services.retriever import Retriever
from search.services.validator import ResponseValidator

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
    """Conversational RAG agent with tool-calling."""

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

    def run(self, messages: list[dict], workspace_id: str) -> dict:
        """Run the agent for one turn.

        Args:
            messages: Conversation history as [{"role": "user/assistant", "content": "..."}]
            workspace_id: The workspace to search in.

        Returns:
            dict with keys: content (str), sources (list), tool_used (bool)
        """
        # Build Gemini content from conversation history
        contents = []
        for msg in messages:
            role = "user" if msg["role"] == "user" else "model"
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg["content"])]))

        # Call Gemini with tool definitions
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
            return {"content": f"Sorry, I couldn't process your request. Error: {e}", "sources": [], "tool_used": False}

        # Check if the model wants to use a tool
        candidate = response.candidates[0]
        part = candidate.content.parts[0]

        if part.function_call:
            # Model wants to search documents
            func = part.function_call
            search_query = func.args.get("query", "")
            logger.info(f"Agent tool call: search_documents('{search_query}')")

            # Execute the search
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

            # Send tool result back to Gemini for final answer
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

            # Deduplicate sources
            seen = set()
            unique_sources = []
            for s in sources:
                if s["document_id"] not in seen:
                    unique_sources.append(s)
                    seen.add(s["document_id"])

            # Validate the response
            validation = self.validator.validate(
                answer=answer,
                context_chunks=chunks,
                workspace_id=workspace_id,
            )

            # Add disclaimer if confidence is low
            if validation['confidence'] < 0.4:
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

        else:
            # Model answered directly without tools
            return {
                "content": response.text,
                "sources": [],
                "tool_used": False,
                "confidence": 1.0,
                "validation": {"grounded": True, "issues": []},
            }
