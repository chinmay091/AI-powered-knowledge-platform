"""
DOCX text extractor using python-docx.
Preserves headings as markdown headers and tables as markdown tables.
"""
from docx import Document as DocxDocument
from docx.table import Table as DocxTable
from .base import BaseExtractor


class DocxExtractor(BaseExtractor):

    # Map Word heading levels to markdown
    HEADING_MAP = {
        0: "#",      # Title
        1: "#",      # Heading 1
        2: "##",     # Heading 2
        3: "###",    # Heading 3
        4: "####",   # Heading 4
    }

    def extract(self, file_path: str) -> str:
        """Extract text preserving headings and tables."""
        doc = DocxDocument(file_path)
        parts = []

        # Walk through the document body in order
        # doc.element.body contains all paragraphs and tables in document order
        for element in doc.element.body:
            tag = element.tag.split('}')[-1]  # strip namespace

            if tag == 'p':
                # It's a paragraph — find the matching Paragraph object
                for para in doc.paragraphs:
                    if para._element is element:
                        text = para.text.strip()
                        if not text:
                            break

                        # Check if it's a heading
                        if para.style and para.style.name.startswith('Heading'):
                            try:
                                level = int(para.style.name.split()[-1])
                            except (ValueError, IndexError):
                                level = 1
                            prefix = self.HEADING_MAP.get(level, "#" * level)
                            parts.append(f"{prefix} {text}")
                        elif para.style and para.style.name == 'Title':
                            parts.append(f"# {text}")
                        else:
                            parts.append(text)
                        break

            elif tag == 'tbl':
                # It's a table — find the matching Table object
                for table in doc.tables:
                    if table._element is element:
                        md = self._table_to_markdown(table)
                        if md:
                            parts.append(md)
                        break

        return "\n\n".join(parts)

    def _table_to_markdown(self, table: DocxTable) -> str:
        """Convert a docx Table to markdown format."""
        rows = []
        for row in table.rows:
            cells = [cell.text.replace("\n", " ").strip() for cell in row.cells]
            rows.append(cells)

        if len(rows) < 1:
            return ""

        # First row as header
        header = "| " + " | ".join(rows[0]) + " |"
        separator = "| " + " | ".join(["---"] * len(rows[0])) + " |"
        body = [
            "| " + " | ".join(row) + " |"
            for row in rows[1:]
        ]

        return "\n".join([header, separator] + body)

    def supported_extensions(self) -> list[str]:
        return ['.docx']
