"""
CSV and Excel extractor.
Converts tabular data to readable text with column headers.
"""
import csv
import io
from .base import BaseExtractor


class SpreadsheetExtractor(BaseExtractor):

    def extract(self, file_path: str) -> str:
        """Extract data from CSV or Excel files as readable text."""
        ext = file_path.rsplit('.', 1)[-1].lower()

        if ext in ('xlsx', 'xls'):
            return self._extract_excel(file_path)
        else:
            return self._extract_csv(file_path)

    def _extract_csv(self, file_path: str) -> str:
        """Read a CSV and convert to markdown table + row descriptions."""
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            reader = csv.reader(f)
            rows = list(reader)

        if not rows:
            return ""

        return self._rows_to_text(rows, sheet_name=None)

    def _extract_excel(self, file_path: str) -> str:
        """Read all sheets from an Excel file."""
        import openpyxl
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        parts = []

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = []
            for row in ws.iter_rows(values_only=True):
                rows.append([str(cell) if cell is not None else "" for cell in row])

            if rows:
                parts.append(self._rows_to_text(rows, sheet_name=sheet_name))

        wb.close()
        return "\n\n".join(parts)

    def _rows_to_text(self, rows: list, sheet_name: str = None) -> str:
        """Convert rows into a markdown table."""
        if not rows:
            return ""

        parts = []
        if sheet_name:
            parts.append(f"## Sheet: {sheet_name}")

        headers = rows[0]
        header_line = "| " + " | ".join(headers) + " |"
        separator = "| " + " | ".join(["---"] * len(headers)) + " |"
        body = [
            "| " + " | ".join(row + [""] * (len(headers) - len(row))) + " |"
            for row in rows[1:]
        ]

        parts.append("\n".join([header_line, separator] + body))
        return "\n\n".join(parts)

    def supported_extensions(self) -> list[str]:
        return ['.csv', '.xlsx', '.xls']
