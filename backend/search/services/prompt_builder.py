"""
Prompt builder — constructs the LLM prompt from retrieved context + user query.
"""


class PromptBuilder:
    """Builds a structured prompt for the LLM with retrieved context."""

    SYSTEM_PROMPT = (
        "You are a helpful assistant that answers questions based on the provided context. "
        "Use ONLY the information from the context below to answer. "
        "If the context doesn't contain enough information to answer, say so clearly. "
        "Cite your sources by referencing the document filename and chunk number."
    )

    def build(self, question: str, chunks: list[dict]) -> str:
        """Build the full prompt.

        Args:
            question: The user's question.
            chunks: List of dicts with 'content', 'filename', 'chunk_index', 'score'.

        Returns:
            Formatted prompt string.
        """
        context_parts = []
        for i, chunk in enumerate(chunks, 1):
            filename = chunk.get('filename', 'unknown')
            idx = chunk.get('chunk_index', 0)
            score = chunk.get('score', 0)
            content = chunk.get('content', '')
            context_parts.append(
                f"[Source {i}: {filename}, chunk {idx}, relevance: {score:.2f}]\n{content}"
            )

        context = "\n\n---\n\n".join(context_parts)

        prompt = (
            f"Context:\n{context}\n\n"
            f"---\n\n"
            f"Question: {question}\n\n"
            f"Answer based on the context above:"
        )

        return prompt

    def get_system_prompt(self) -> str:
        return self.SYSTEM_PROMPT
