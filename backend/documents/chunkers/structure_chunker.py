"""
Structure-aware text chunker.
Splits on markdown headings first, then falls back to size-based splitting
for sections that exceed the max chunk size. Tables and code blocks are kept intact
unless they exceed the max chunk size: tables are then split by rows (header repeated),
code blocks by lines.
"""
import re

from .recursive_chunker import RecursiveCharacterChunker


class StructureAwareChunker:
    """Chunks text by document structure (headings, tables, code blocks) before size."""

    def __init__(self, max_chunk_size=1500, chunk_overlap=200):
        self.max_chunk_size = max_chunk_size
        self.chunk_overlap = chunk_overlap
        self._splitter = RecursiveCharacterChunker(chunk_size=max_chunk_size, chunk_overlap=chunk_overlap)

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
                    search_from = max(result[-1]["char_end"] - self.chunk_overlap, 0) if result else 0
                    char_start = text.find(sub, search_from)
                    if char_start == -1:
                        # Table piece with its header repeated: not contiguous in the source, so
                        # anchor the span on its last row instead
                        last_line = sub.rsplit("\n", 1)[-1]
                        char_start = text.find(last_line, search_from) + len(last_line) - len(sub)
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
        chunks = []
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
                # Add the protected block as its own chunk(s)
                chunks.extend(self._split_protected(para))
                continue

            if len(para) > self.max_chunk_size:
                # One paragraph longer than the limit: split it at line, sentence or word boundaries
                if current:
                    chunks.append("\n\n".join(current))
                    current = []
                    current_len = 0
                chunks.extend(c["content"] for c in self._splitter.chunk(para))
                continue

            if current_len + len(para) + 2 > self.max_chunk_size and current:
                chunks.append("\n\n".join(current))
                # Keep overlap by retaining some context
                overlap_text = current[-1] if current else ""
                keep = (len(overlap_text) < self.chunk_overlap
                        and len(overlap_text) + 2 + len(para) <= self.max_chunk_size)
                current = [overlap_text] if keep else []
                current_len = sum(len(c) for c in current)

            current.append(para)
            current_len += len(para) + 2

        if current:
            chunks.append("\n\n".join(current))

        return chunks

    def _split_protected(self, block: str) -> list[str]:
        """Keep a table or code block whole if it fits; otherwise split tables by rows,
        repeating the header in every piece, and code blocks by lines."""
        if len(block) <= self.max_chunk_size:
            return [block]
        if not block.startswith('|'):
            return [c["content"] for c in self._splitter.chunk(block)]

        lines = block.split('\n')
        has_separator = len(lines) > 1 and re.fullmatch(r'\|[\s\-:|]*\|', lines[1].strip())
        header = '\n'.join(lines[:2] if has_separator else lines[:1])
        rows = lines[2:] if has_separator else lines[1:]
        budget = self.max_chunk_size - len(header) - 1
        if budget < self.max_chunk_size // 3:  # header too large to repeat
            header, budget = '', self.max_chunk_size

        pieces, current = [], []
        for row in rows:
            row_parts = [row] if len(row) <= budget else [c["content"] for c in
                         RecursiveCharacterChunker(chunk_size=budget, chunk_overlap=0).chunk(row)]
            for part in row_parts:
                if current and len('\n'.join(current)) + 1 + len(part) > budget:
                    pieces.append(current)
                    current = []
                current.append(part)
        if current:
            pieces.append(current)
        return ['\n'.join(([header] if header else []) + p) for p in pieces]
