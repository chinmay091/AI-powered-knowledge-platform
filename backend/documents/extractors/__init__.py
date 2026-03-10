"""
Extractor registry — maps file extensions to the right extractor.
"""
from .pdf_extractor import PDFExtractor
from .docx_extractor import DocxExtractor
from .text_extractor import TextExtractor
from .csv_extractor import SpreadsheetExtractor


EXTRACTORS = {
    '.pdf': PDFExtractor(),
    '.docx': DocxExtractor(),
    '.txt': TextExtractor(),
    '.md': TextExtractor(),
    '.csv': SpreadsheetExtractor(),
    '.xlsx': SpreadsheetExtractor(),
    '.xls': SpreadsheetExtractor(),
}


def get_extractor(file_extension: str):
    """Get the appropriate extractor for a file extension.

    Args:
        file_extension: e.g. '.pdf', '.docx', '.txt'

    Returns:
        An extractor instance or None if unsupported.
    """
    return EXTRACTORS.get(file_extension.lower())
