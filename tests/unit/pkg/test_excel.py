# Reading spreadsheets: .xlsx and .csv readers, header matching, the scanner's
# limits and ditto fill-down.

import io
import tempfile
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from app.pkg.excel.csv_reader import CsvOptions, CsvReader
from app.pkg.excel.ditto import DittoFiller, DittoMarks
from app.pkg.excel.sheet_reader import CellLimits, SheetError, SheetRow
from app.pkg.excel.table_scanner import (
    ColumnSpec,
    MissingColumns,
    RepeatedColumn,
    ScanLimits,
    TableScanner,
    TooManyRows,
    headerKey,
)
from app.pkg.excel.xlsx_reader import XlsxLimits, XlsxReader, textOf
from app.pkg.excel.xlsx_writer import SheetColumn, SheetLayout, XlsxWriter

CELLS = CellLimits(maxColumns=10, maxCellChars=50)
CSV_OPTIONS = CsvOptions(
    cells=CELLS, encodings=("utf-8-sig", "cp1252"), delimiters=",;\t", sniffBytes=4096, chunkBytes=7
)
XLSX_LIMITS = XlsxLimits(cells=CELLS, maxUnzippedBytes=10_000_000, maxZipEntries=100)
COLUMNS = [
    ColumnSpec(key="rollNo", aliases=("roll no", "roll"), required=True),
    ColumnSpec(key="weight", aliases=("weight", "wt"), required=True),
    ColumnSpec(key="remarks", aliases=("remarks",), required=False),
]
LIMITS = ScanLimits(headerSearchRows=5, maxBlankRun=3, maxRows=100)


def csvRows(data: bytes) -> list[SheetRow]:
    return list(CsvReader(io.BytesIO(data), CSV_OPTIONS).rows())


def workbookBytes(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def xlsxRows(data: bytes) -> list[SheetRow]:
    return list(XlsxReader(io.BytesIO(data), XLSX_LIMITS).rows())


def scan(rows: list[SheetRow]) -> list[tuple[int, dict[str, str | None]]]:
    return [(row.number, row.values) for row in TableScanner(COLUMNS, LIMITS).scan(iter(rows))]


def sheet(*rows: tuple[str | None, ...]) -> list[SheetRow]:
    return [SheetRow(number=index, cells=cells) for index, cells in enumerate(rows, start=1)]


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"a,b\r\n1,2\r\n", [("a", "b"), ("1", "2")]),
        (b"a;b\n1;2\n", [("a", "b"), ("1", "2")]),
        (b"a\tb\n1\t2\n", [("a", "b"), ("1", "2")]),
        (b"\xef\xbb\xbfa,b\n1,2\n", [("a", "b"), ("1", "2")]),
        (b"a,b\r1,2\r", [("a", "b"), ("1", "2")]),
        (b'a,b\n"two\nlines",x\n', [("a", "b"), ("two\nlines", "x")]),
        (b"a,b\n,  \n", [("a", "b"), ()]),
        (b"a,,\n", [("a",)]),
        ("caf\u00e9,x\n".encode("cp1252"), [("caf\u00e9", "x")]),
        ("na\u00efve,\u20ac5\n".encode(), [("na\u00efve", "\u20ac5")]),
    ],
)
def testCsvReaderReadsCommonFiles(data: bytes, expected: list[tuple[str | None, ...]]) -> None:
    assert [row.cells for row in csvRows(data)] == expected


def testCsvRowsAreNumberedByRecord() -> None:
    rows = csvRows(b'h\n"a\nb"\nc\n')
    assert [row.number for row in rows] == [1, 2, 3]


def testCsvLeavesTheFileOpenForItsOwner() -> None:
    source = io.BytesIO(b"a,b\n")
    list(CsvReader(source, CSV_OPTIONS).rows())
    assert not source.closed


def testUnsupportedEncodingIsRefused() -> None:
    options = CsvOptions(
        cells=CELLS, encodings=("utf-8",), delimiters=",", sniffBytes=100, chunkBytes=100
    )
    with pytest.raises(SheetError, match="encoding"):
        list(CsvReader(io.BytesIO(b"caf\xe9\n"), options).rows())


def testCellsBeyondTheColumnLimitAreIgnored() -> None:
    row = csvRows(",".join(str(n) for n in range(15)).encode())[0]
    assert len(row.cells) == CELLS.maxColumns


def testAnOverlongCellMakesTheFileUnreadable() -> None:
    with pytest.raises(SheetError, match="Row 2"):
        csvRows(b"a\n" + b"x" * 51 + b"\n")


def testXlsxReaderGivesTextAsTheUserSeesIt() -> None:
    data = workbookBytes(
        [
            ["Roll", "Wt", "When"],
            ["S1", 12.0, datetime(2026, 12, 1)],
            [" S2 ", 1e-05, date(2026, 12, 2)],
            [None, True, Decimal("3.5")],
        ]
    )
    assert [row.cells for row in xlsxRows(data)] == [
        ("Roll", "Wt", "When"),
        ("S1", "12", "2026-12-01"),
        ("S2", "0.00001", "2026-12-02"),
        (None, "TRUE", "3.5"),
    ]


@pytest.mark.parametrize(
    ("value", "text"),
    [(None, None), (5, "5"), (12.5, "12.5"), (1.0e20, "100000000000000000000"), ("x", "x")],
)
def testCellText(value: object, text: str | None) -> None:
    assert textOf(value) == text


def testXlsxLeavesTheFileOpenForItsOwner() -> None:
    source = io.BytesIO(workbookBytes([["a"]]))
    list(XlsxReader(source, XLSX_LIMITS).rows())
    assert not source.closed


@pytest.mark.parametrize("data", [b"not a zip", b"PK\x03\x04broken"])
def testANonWorkbookIsRefused(data: bytes) -> None:
    with pytest.raises(SheetError, match="Excel"):
        xlsxRows(data)


def testAZipWithoutAWorkbookIsRefused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("readme.txt", "hello")
    with pytest.raises(SheetError, match="Excel"):
        xlsxRows(buffer.getvalue())


def testAWorkbookThatUnpacksTooBigIsRefused() -> None:
    limits = XlsxLimits(cells=CELLS, maxUnzippedBytes=1000, maxZipEntries=100)
    data = workbookBytes([["x" * 40] for _ in range(200)])
    with pytest.raises(SheetError, match="too big"):
        list(XlsxReader(io.BytesIO(data), limits).rows())


def testAWorkbookWithTooManyPartsIsRefused() -> None:
    limits = XlsxLimits(cells=CELLS, maxUnzippedBytes=10_000_000, maxZipEntries=3)
    with pytest.raises(SheetError, match="too big"):
        list(XlsxReader(io.BytesIO(workbookBytes([["a"]])), limits).rows())


@pytest.mark.parametrize(
    ("text", "key"), [("Roll No.", "rollno"), (" ROLL  no ", "rollno"), ("Wt (kg)", "wtkg")]
)
def testHeaderKeysIgnoreCaseSpacesAndPunctuation(text: str, key: str) -> None:
    assert headerKey(text) == key


def testTheHeaderIsFoundBelowTitleLines() -> None:
    rows = sheet(
        ("Delivery slip", None, None),
        (None, None, None),
        ("Remarks", "Roll No.", "WT"),
        ("ok", "S1", "10"),
    )
    assert scan(rows) == [(4, {"rollNo": "S1", "weight": "10", "remarks": "ok"})]


def testMissingRequiredColumnsAreNamed() -> None:
    with pytest.raises(MissingColumns) as caught:
        scan(sheet(("Roll", "Something"), ("S1", "x")))
    assert caught.value.missing == ("weight",)


def testAHeaderBelowTheSearchRowsIsNotFound() -> None:
    rows = sheet(*[("title", None)] * 5, ("Roll", "Wt"))
    with pytest.raises(MissingColumns):
        scan(rows)


def testTwoColumnsMeaningTheSameAreRefused() -> None:
    with pytest.raises(RepeatedColumn) as caught:
        scan(sheet(("Roll", "Wt", "Weight"), ("S1", "1", "2")))
    assert caught.value.key == "weight"


def testBlankRowsAreSkippedAndALongRunEndsTheTable() -> None:
    rows = sheet(
        ("Roll", "Wt"),
        ("S1", "1"),
        (None, None),
        ("S2", "2"),
        (None, None),
        (None, None),
        (None, None),
        ("S3", "3"),
    )
    assert [number for number, _ in scan(rows)] == [2, 4]


def testShortRowsReadMissingCellsAsEmpty() -> None:
    assert scan(sheet(("Wt", "Roll", "Remarks"), ("5",))) == [
        (2, {"rollNo": None, "weight": "5", "remarks": None})
    ]


def testTooManyRowsAreRefused() -> None:
    limits = ScanLimits(headerSearchRows=5, maxBlankRun=3, maxRows=2)
    rows = sheet(("Roll", "Wt"), ("S1", "1"), ("S2", "2"), ("S3", "3"))
    with pytest.raises(TooManyRows):
        list(TableScanner(COLUMNS, limits).scan(iter(rows)))


def testTheRowLimitIsWrittenWithThousandsSeparators() -> None:
    assert str(TooManyRows(5000)) == "The file has more than 5,000 rows"


def testDittoCopiesFromTheRowAbove() -> None:
    filler = DittoFiller(DittoMarks(["-", "do"]), ["film", "micron"])
    first = filler.fill({"film": "BOPP", "micron": "20", "rollNo": "A"})
    second = filler.fill({"film": "-", "micron": "DO", "rollNo": "-"})
    third = filler.fill({"film": "-", "micron": "25", "rollNo": "C"})
    assert (first.filled, second.filled, third.filled) == (
        frozenset(),
        frozenset({"film", "micron"}),
        frozenset({"film"}),
    )
    assert second.values == {"film": "BOPP", "micron": "20", "rollNo": "-"}
    assert third.values["film"] == "BOPP"


def testDittoWithNothingAboveStays() -> None:
    filler = DittoFiller(DittoMarks(["-"]), ["film"])
    assert filler.fill({"film": "-"}).values == {"film": "-"}
    assert filler.fill({"film": "-"}).filled == frozenset()
    filler.fill({"film": None})
    assert filler.fill({"film": "-"}).values == {"film": "-"}


LAYOUT = SheetLayout(title="Rolls", columns=(SheetColumn("Roll no.", 12), SheetColumn("Kg", 8)))


def sheetTempFiles() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("openpyxl.*"))


def testTheWriterMakesAWorkbookWithABoldFrozenHeader() -> None:
    writer = XlsxWriter(LAYOUT)
    writer.addRows([["S 1", Decimal("500.50")], ["S 2", None]])
    target = io.BytesIO()
    writer.save(target)
    sheet = load_workbook(target).active
    assert [[cell.value for cell in row] for row in sheet.iter_rows()] == [
        ["Roll no.", "Kg"],
        ["S 1", 500.5],
        ["S 2", None],
    ]
    assert sheet.freeze_panes == "A2"
    assert sheet["A1"].font.bold
    assert sheet.column_dimensions["A"].width == 12


def testADiscardedWorkbookLeavesNoTemporaryFile() -> None:
    before = sheetTempFiles()
    writer = XlsxWriter(LAYOUT)
    writer.addRows([["S 1", 1]] * 50)
    writer.discard()
    assert sheetTempFiles() <= before
