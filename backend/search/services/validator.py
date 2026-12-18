"""
Response validator — checks if LLM answers are grounded in the retrieved context.
Uses a second Gemini call for groundedness verification and validates cited filenames.
"""
import re
import logging
from google import genai
from google.genai import types
from django.conf import settings

from documents.models import Document

logger = logging.getLogger(__name__)


class ResponseValidator:
    """Validates LLM responses for groundedness and citation accuracy."""

    GROUNDING_PROMPT = (
        "You are a fact-checker. You will be given a CONTEXT (retrieved document chunks) "
        "and an ANSWER that was generated from that context.\n\n"
        "Your job is to evaluate whether the ANSWER is faithfully supported by the CONTEXT.\n\n"
        "Respond with ONLY a JSON object in this exact format:\n"
        '{"grounded": true/false, "confidence": 0.0-1.0, "issues": ["issue1", ...]}\n\n'
        "Rules:\n"
        "- grounded = true if all claims in the answer come from the context\n"
        "- grounded = false if the answer contains information NOT in the context\n"
        "- confidence = how confident you are (1.0 = perfectly supported, 0.0 = no support)\n"
        "- issues = list of specific problems found (empty list if none)\n"
        "- If the answer says it couldn't find information, that's grounded (confidence 0.8+)\n"
    )

    def __init__(self):
        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model = settings.GEMINI_MODEL

    def validate(self, answer: str, context_chunks: list[dict], workspace_id: str = None) -> dict:
        """Run all validation checks on an LLM response.

        Args:
            answer: The generated answer text.
            context_chunks: List of chunk dicts used as context.
            workspace_id: Optional, for verifying cited filenames exist.

        Returns:
            dict with keys: confidence (float, or None if the check could not run),
            grounded (bool, or None if the check could not run), issues (list[str])
        """
        result = {
            "confidence": 1.0,
            "grounded": True,
            "issues": [],
        }

        # Skip validation if no context was used (direct answer)
        if not context_chunks:
            result["confidence"] = 0.5
            result["issues"].append("No context was used — answer may be from model's training data")
            return result

        # Check 1: Groundedness via Gemini
        grounding = self._check_groundedness(answer, context_chunks)
        result["grounded"] = grounding["grounded"]
        result["confidence"] = grounding["confidence"]
        result["issues"].extend(grounding["issues"])

        # Check 2: Verify cited filenames exist in the workspace
        if workspace_id:
            citation_issues = self._verify_citations(answer, workspace_id)
            result["issues"].extend(citation_issues)
            if citation_issues and result["confidence"] is not None:
                result["confidence"] = max(0.0, result["confidence"] - 0.2)

        return result

    def _check_groundedness(self, answer: str, context_chunks: list[dict]) -> dict:
        """Use Gemini to check if the answer is supported by the context."""
        # Build context text
        context_text = "\n\n---\n\n".join([
            f"[{c.get('filename', 'unknown')}, chunk {c.get('chunk_index', 0)}]: {c.get('content', '')}"
            for c in context_chunks
        ])

        prompt = (
            f"CONTEXT:\n{context_text}\n\n"
            f"---\n\n"
            f"ANSWER:\n{answer}\n\n"
            f"Evaluate the answer against the context."
        )

        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=self.GROUNDING_PROMPT,
                    temperature=0.1,
                    max_output_tokens=256,
                ),
            )

            return self._parse_grounding_response(response.text)

        except Exception as e:
            logger.warning(f"Groundedness check failed: {e}")
            # The check did not run: report unknown rather than grounded
            return {
                "grounded": None,
                "confidence": None,
                "issues": [f"Groundedness check unavailable: {str(e)}"],
            }

    def _parse_grounding_response(self, text: str) -> dict:
        """Parse the JSON response from the grounding check."""
        import json

        # Try to extract JSON from the response
        try:
            # Sometimes the model wraps JSON in markdown code blocks
            json_match = re.search(r'\{.*?\}', text, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group())
                return {
                    "grounded": bool(data.get("grounded", True)),
                    "confidence": float(data.get("confidence", 0.5)),
                    "issues": list(data.get("issues", [])),
                }
        except (json.JSONDecodeError, ValueError, KeyError):
            pass

        # Fallback: couldn't parse, so the answer is unverified
        return {
            "grounded": None,
            "confidence": None,
            "issues": ["Could not parse groundedness check result"],
        }

    def _verify_citations(self, answer: str, workspace_id: str) -> list[str]:
        """Check if filenames mentioned in the answer actually exist in the workspace."""
        issues = []

        # Get all filenames in this workspace
        workspace_files = set(
            Document.objects.filter(workspace_id=workspace_id)
            .values_list('filename', flat=True)
        )

        if not workspace_files:
            return issues

        # Look for quoted filenames or common citation patterns in the answer
        # Patterns: "filename.pdf", [filename.pdf], Source: filename.pdf
        cited_files = set()
        patterns = [
            r'"([^"]+\.\w{2,4})"',             # "report.pdf"
            r'\[([^\]]+\.\w{2,4})\]',           # [report.pdf]
            r'(?:source|file|document):\s*(\S+\.\w{2,4})',  # Source: report.pdf
        ]

        for pattern in patterns:
            matches = re.findall(pattern, answer, re.IGNORECASE)
            cited_files.update(matches)

        # Check each cited file
        for cited in cited_files:
            if cited not in workspace_files:
                # Check case-insensitive
                if not any(f.lower() == cited.lower() for f in workspace_files):
                    issues.append(f"Cited file '{cited}' not found in workspace")

        return issues
