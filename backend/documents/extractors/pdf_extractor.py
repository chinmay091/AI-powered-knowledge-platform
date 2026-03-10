"""
PDF text extractor using pdfplumber.
Preserves tables as markdown and retains page structure.
"""
import pdfplumber
from .base import BaseExtractor


class PDFExtractor(BaseExtractor):

    def extract(self, file_path: str) -> str:
        """Extract text from a PDF, preserving tables as markdown."""
        pages_text = []

        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages, 1):
                parts = []

                # Extract tables on this page
                tables = page.extract_tables()
                table_bboxes = []

                if tables:
                    # Get bounding boxes of tables so we can exclude them from text extraction
                    for table_settings in page.find_tables():
                        table_bboxes.append(table_settings.bbox)

                    for table in tables:
                        md_table = self._table_to_markdown(table)
                        if md_table:
                            parts.append(md_table)

                # Extract text outside of tables
                if table_bboxes:
                    # Crop page to exclude table regions and extract remaining text
                    text = page.filter(
                        lambda obj: not any(
                            bbox[0] <= obj.get("x0", 0) <= bbox[2] and
                            bbox[1] <= obj.get("top", 0) <= bbox[3]
                            for bbox in table_bboxes
                        )
                    ).extract_text(x_tolerance=2, y_tolerance=2)
                else:
                    text = page.extract_text(x_tolerance=2, y_tolerance=2)

                if text and text.strip():
                    parts.insert(0, text.strip())

                if parts:
                    pages_text.append(f"[Page {page_num}]\n" + "\n\n".join(parts))

        return "\n\n".join(pages_text)

    def _table_to_markdown(self, table: list) -> str:
        """Convert a pdfplumber table (list of rows) into a markdown table."""
        if not table or len(table) < 2:
            return ""

        cleaned = []
        for row in table:
            if row is None:
                continue
            cleaned.append([
                (cell or "").replace("\n", " ").strip() for cell in row
            ])

        # Build markdown
        header = "| " + " | ".join(cleaned[0]) + " |"
        separator = "| " + " | ".join(["---"] * len(cleaned[0])) + " |"
        # Normalize row lengths to match header
        col_count = len(cleaned[0])
        rows = [
            "| " + " | ".join((row + [""] * col_count)[:col_count]) + " |"
            for row in cleaned[1:]
        ]

        return "\n".join([header, separator] + rows)

    def supported_extensions(self) -> list[str]:
        return ['.pdf']
