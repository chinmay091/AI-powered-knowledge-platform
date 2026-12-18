"""
Recursive character text splitter.
Splits text into chunks with configurable size and overlap.
"""


class RecursiveCharacterChunker:
    """Splits text into overlapping chunks using a hierarchy of separators."""

    def __init__(self, chunk_size=1000, chunk_overlap=200):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = ["\n\n", "\n", ". ", " ", ""]

    def chunk(self, text: str) -> list[dict]:
        """Split text into chunks with metadata.

        Returns:
            List of dicts: [{"content": str, "char_start": int, "char_end": int}, ...]
        """
        chunks = self._split_text(text)
        result = []
        current_pos = 0

        for i, chunk_text in enumerate(chunks):
            # Find the actual position of this chunk in the original text
            start = text.find(chunk_text, current_pos)
            if start == -1:
                start = current_pos
            end = start + len(chunk_text)

            result.append({
                "content": chunk_text,
                "chunk_index": i,
                "char_start": start,
                "char_end": end,
            })
            # Move forward but account for overlap
            current_pos = max(start + 1, end - self.chunk_overlap)

        return result

    def _split_text(self, text: str, separators: list[str] = None) -> list[str]:
        """Recursively split text using separator hierarchy."""
        separators = self.separators if separators is None else separators
        final_chunks = []
        separator, finer = separators[-1], []

        # Find the best separator that exists in the text
        for i, sep in enumerate(separators):
            if sep in text:
                separator, finer = sep, separators[i + 1:]
                break

        splits = text.split(separator) if separator else list(text)
        current_chunk = []
        current_length = 0

        for split in splits:
            piece = split + separator if separator else split
            piece_length = len(piece)

            # A piece longer than the limit on its own: split it with the finer separators
            if piece_length > self.chunk_size and finer:
                chunk_text = "".join(current_chunk).strip()
                if chunk_text:
                    final_chunks.append(chunk_text)
                final_chunks.extend(self._split_text(piece, finer))
                current_chunk, current_length = [], 0
                continue

            if current_length + piece_length > self.chunk_size and current_chunk:
                chunk_text = "".join(current_chunk).strip()
                if chunk_text:
                    final_chunks.append(chunk_text)

                # Keep overlap by retaining end of current chunk
                overlap_text = "".join(current_chunk)
                while (len(overlap_text) > self.chunk_overlap
                       or len(overlap_text) + piece_length > self.chunk_size) and current_chunk:
                    current_chunk.pop(0)
                    overlap_text = "".join(current_chunk)
                current_length = len(overlap_text)

            current_chunk.append(piece)
            current_length += piece_length

        # Add the last chunk
        last_chunk = "".join(current_chunk).strip()
        if last_chunk:
            final_chunks.append(last_chunk)

        return final_chunks
