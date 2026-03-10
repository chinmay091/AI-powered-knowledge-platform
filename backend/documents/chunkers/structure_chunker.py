"""
Structure-aware text chunker.
Splits on markdown headings first, then falls back to size-based splitting
for sections that exceed the max chunk size. Tables and code blocks are kept intact.
"""
import re
from .recursive_chunker import RecursiveCharacterChunker


class StructureAwareChunker:
    """Chunks text by document structure (headings, tables, code blocks) before size."""

    def __init__(self, max_chunk_size=1500, chunk_overlap=200):
        self.max_chunk_size = max_chunk_size
        self.chunk_overlap = chunk_overlap
        self.fallback = RecursiveCharacterChunker(
            chunk_size=max_chunk_size,
            chunk_overlap=chunk_overlap,
        )

    def chunk(self, text: str) -> list[dict]:
        """Split text into structure-aware chunks with metadata.

        Returns:
            List of dicts with keys: content, chunk_index, char_start, char_end, section_title
        """
        # Step 1: Split into sections by headings
        sections = self._split_by_headings(text)

        # Step 2: Process each section
        result = []
        chunk_index = 0

        for section in sections:
            section_text = section["content"].strip()
            section_title = section["title"]

            if not section_text:
                continue

            # If the section is small enough, keep it as a single chunk
            if len(section_text) <= self.max_chunk_size:
                char_start = text.find(section_text)
                result.append({
                    "content": section_text,
                    "chunk_index": chunk_index,
                    "char_start": max(char_start, 0),
                    "char_end": max(char_start, 0) + len(section_text),
                    "section_title": section_title,
                })
                chunk_index += 1
            else:
                # Section too large — protect tables and code blocks, then split the rest
                sub_chunks = self._split_large_section(section_text)
                for sub in sub_chunks:
                    char_start = text.find(sub, max(result[-1]["char_end"] - self.chunk_overlap, 0) if result else 0)
                    result.append({
                        "content": sub,
                        "chunk_index": chunk_index,
                        "char_start": max(char_start, 0),
                        "char_end": max(char_start, 0) + len(sub),
                        "section_title": section_title,
                    })
                    chunk_index += 1

        return result

    def _split_by_headings(self, text: str) -> list[dict]:
        """Split text into sections based on markdown headings (# , ## , etc.)."""
        # Match lines that start with one or more # followed by a space
        heading_pattern = re.compile(r'^(#{1,4})\s+(.+)$', re.MULTILINE)

        sections = []
        last_end = 0
        last_title = ""

        for match in heading_pattern.finditer(text):
            # Everything before this heading belongs to the previous section
            if match.start() > last_end:
                content = text[last_end:match.start()]
                if content.strip():
                    sections.append({
                        "title": last_title,
                        "content": content,
                    })

            last_title = match.group(2).strip()
            last_end = match.start()

        # Don't forget the last section
        if last_end < len(text):
            content = text[last_end:]
            if content.strip():
                sections.append({
                    "title": last_title,
                    "content": content,
                })

        # If no headings found at all, return the whole text as one section
        if not sections:
            sections.append({
                "title": "",
                "content": text,
            })

        return sections

    def _split_large_section(self, text: str) -> list[str]:
        """Split a large section while keeping tables and code blocks intact."""
        # Extract protected blocks (tables and fenced code)
        protected = []
        remaining = text

        # Protect fenced code blocks
        code_pattern = re.compile(r'```.*?```', re.DOTALL)
        for match in code_pattern.finditer(text):
            protected.append(("code", match.start(), match.end(), match.group()))

        # Protect markdown tables (consecutive lines starting with |)
        table_pattern = re.compile(r'(?:^\|.+\|$\n?)+', re.MULTILINE)
        for match in table_pattern.finditer(text):
            protected.append(("table", match.start(), match.end(), match.group()))

        # If there are protected blocks that fit within chunk size, keep them whole
        # For now, use the fallback recursive chunker but try to respect block boundaries
        chunks = []
        # Split on double newlines first to get natural paragraphs
        paragraphs = re.split(r'\n\n+', text)
        current = []
        current_len = 0

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue

            # Check if this paragraph is a table or code block — keep intact
            is_protected = (
                para.startswith('|') and para.endswith('|') or
                para.startswith('```')
            )

            if is_protected:
                # Flush what we have so far
                if current:
                    chunks.append("\n\n".join(current))
                    current = []
                    current_len = 0
                # Add the protected block as its own chunk
                chunks.append(para)
                continue

            if current_len + len(para) + 2 > self.max_chunk_size and current:
                chunks.append("\n\n".join(current))
                # Keep overlap by retaining some context
                overlap_text = current[-1] if current else ""
                current = [overlap_text] if len(overlap_text) < self.chunk_overlap else []
                current_len = sum(len(c) for c in current)

            current.append(para)
            current_len += len(para) + 2

        if current:
            chunks.append("\n\n".join(current))

        return chunks
