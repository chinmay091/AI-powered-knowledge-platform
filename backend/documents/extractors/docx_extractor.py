"""
DOCX text extractor using python-docx.
"""
from docx import Document as DocxDocument
from .base import BaseExtractor


class DocxExtractor(BaseExtractor):

    def extract(self, file_path: str) -> str:
        """Extract text from all paragraphs of a DOCX file."""
        doc = DocxDocument(file_path)
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n".join(paragraphs)

    def supported_extensions(self) -> list[str]:
        return ['.docx']
