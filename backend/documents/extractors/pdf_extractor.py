"""
PDF text extractor using PyMuPDF (fitz).
"""
import fitz  # PyMuPDF
from .base import BaseExtractor


class PDFExtractor(BaseExtractor):

    def extract(self, file_path: str) -> str:
        """Extract text from all pages of a PDF."""
        text_parts = []
        doc = fitz.open(file_path)
        for page in doc:
            text_parts.append(page.get_text())
        doc.close()
        return "\n".join(text_parts)

    def supported_extensions(self) -> list[str]:
        return ['.pdf']
