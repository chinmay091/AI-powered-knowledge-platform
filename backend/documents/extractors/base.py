"""
Base extractor interface.
"""
from abc import ABC, abstractmethod


class BaseExtractor(ABC):
    """All extractors must implement the extract method."""

    @abstractmethod
    def extract(self, file_path: str) -> str:
        """Extract text content from a file.

        Args:
            file_path: Path to the file to extract text from.

        Returns:
            Extracted text as a string.
        """
        pass

    @abstractmethod
    def supported_extensions(self) -> list[str]:
        """Return list of file extensions this extractor handles."""
        pass
