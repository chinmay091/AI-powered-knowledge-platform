"""
Plain text / markdown extractor.
"""
from .base import BaseExtractor


class TextExtractor(BaseExtractor):

    def extract(self, file_path: str) -> str:
        """Read plain text file contents."""
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read()

    def supported_extensions(self) -> list[str]:
        return ['.txt', '.md']
