# Reads a downloaded Excel sheet's label and value rows ("Customer", "Prime
# Flexipack") that stand above its table.

import io

from openpyxl import load_workbook


def sheetFacts(content: bytes) -> dict[object, object]:
    sheet = load_workbook(io.BytesIO(content)).active
    return {row[0]: row[1] for row in sheet.iter_rows(max_col=2, values_only=True)}
