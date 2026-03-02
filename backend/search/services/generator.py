"""
LLM Generator — calls Gemini to generate answers from context.
"""
import time
import logging
from google import genai
from django.conf import settings

logger = logging.getLogger(__name__)


class Generator:
    """Generates answers using Google Gemini."""

    def __init__(self):
        self.client = genai.Client(api_key=settings.GEMINI_API_KEY)
        self.model = settings.GEMINI_MODEL

    def generate(self, prompt: str, system_prompt: str = "") -> dict:
        """Generate an answer from the prompt.

        Args:
            prompt: The formatted prompt with context and question.
            system_prompt: System-level instructions for the LLM.

        Returns:
            dict with keys: answer (str), time_ms (int)
        """
        start = time.time()

        # Retry up to 3 times for transient errors (rate limits, etc.)
        last_error = None
        for attempt in range(3):
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config={
                        "system_instruction": system_prompt,
                        "temperature": 0.3,
                        "max_output_tokens": 1024,
                    },
                )

                elapsed_ms = int((time.time() - start) * 1000)
                return {
                    "answer": response.text,
                    "time_ms": elapsed_ms,
                }

            except Exception as e:
                last_error = e
                logger.warning(f"Gemini attempt {attempt + 1} failed: {e}")
                if attempt < 2:
                    time.sleep(10)  # wait before retry

        elapsed_ms = int((time.time() - start) * 1000)
        return {
            "answer": f"Sorry, I couldn't generate an answer. Error: {last_error}",
            "time_ms": elapsed_ms,
        }
