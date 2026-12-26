# Taking in an upload (type, size, content, name, storage key) and reading a
# delivery file into rows.

import io
import re
from typing import BinaryIO

import pytest

from app.constants.const_files import FileType
from app.constants.const_rolls import RollNumberMode
from app.core.errors.domain import ResourceNotFound, ValidationError
from app.core.errors.http import FileTooLarge, ServiceUnavailable
from app.core.logs import getLogger
from app.pkg.excel.table_scanner import MissingColumns, TooManyRows
from app.pkg.files.file_inspector import FileInspector, InspectorLimits
from app.pkg.files.file_store import (
    BlockingStoredFile,
    FileNotStored,
    FileStore,
    FileStoreError,
    StoredFile,
)
from app.services.service_inward_reading import DeliveryFile, DeliveryReader, ReadRow
from app.services.service_uploads import (
    StoredDownload,
    UploadedFile,
    UploadKind,
    UploadService,
    UploadServiceDependencies,
    cleanFileName,
    fileTypeOf,
)

KIND = UploadKind(folder="inwards", fileTypes=(FileType.XLSX, FileType.CSV))
ACCEPTED = (FileType.XLSX, FileType.CSV)


class FakeStore(FileStore):
    def __init__(self, failing: bool = False) -> None:
        self.files: dict[str, bytes] = {}
        self.failing = failing

    async def put(self, key: str, source: BinaryIO) -> None:
        if self.failing:
            raise FileStoreError("down")
        self.files[key] = source.read()

    async def delete(self, key: str) -> None:
        if self.failing:
            raise FileStoreError("down")
        self.files.pop(key, None)

    async def open(self, key: str) -> StoredFile:
        if self.failing:
            raise FileStoreError("down")
        if key not in self.files:
            raise FileNotStored(key)
        return BlockingStoredFile(io.BytesIO(self.files[key]), 2)


def uploadService(store: FileStore, maxBytes: int = 1000) -> UploadService:
    inspector = FileInspector(InspectorLimits(maxBytes=maxBytes, chunkBytes=16, headBytes=8))
    return UploadService(
        UploadServiceDependencies(
            fileStore=store, inspector=inspector, maxUploadMb=1, logger=getLogger("test.uploads")
        )
    )


@pytest.mark.parametrize(
    ("name", "fileType"),
    [("a.xlsx", FileType.XLSX), ("A.CSV", FileType.CSV), ("C:\\docs\\slip.Xlsx", FileType.XLSX)],
)
def testTheTypeComesFromTheExtension(name: str, fileType: FileType) -> None:
    assert fileTypeOf(name, ACCEPTED) == fileType


@pytest.mark.parametrize("name", [None, "", "slip.xls", "slip.pdf", "xlsx", "slip.csv.exe"])
def testOtherTypesAreRefused(name: str | None) -> None:
    with pytest.raises(ValidationError, match=r"Upload a \.xlsx or \.csv file"):
        fileTypeOf(name, ACCEPTED)


@pytest.mark.parametrize(
    ("name", "cleaned"),
    [
        ("../../etc/slip.csv", "slip.csv"),
        ("C:\\Users\\me\\Slip 12.CSV", "Slip 12.csv"),
        ("bad\x00\x1fname.csv", "badname.csv"),
        (".csv", "upload.csv"),
        (None, "upload.csv"),
        ("x" * 300 + ".csv", "x" * 196 + ".csv"),
    ],
)
def testFileNamesAreCleaned(name: str | None, cleaned: str) -> None:
    assert cleanFileName(name, FileType.CSV) == cleaned


async def testACheckedUploadHasItsFactsAndAFreshKey() -> None:
    service = uploadService(FakeStore())
    checked = await service.check(UploadedFile("slip.csv", io.BytesIO(b"a,b\n1,2\n")), KIND)
    again = await service.check(UploadedFile("slip.csv", io.BytesIO(b"a,b\n1,2\n")), KIND)
    assert (checked.fileType, checked.name, checked.sizeBytes) == (FileType.CSV, "slip.csv", 8)
    assert re.fullmatch(r"inwards/\d{4}/\d{2}/[0-9a-f]{32}\.csv", checked.key)
    assert checked.key != again.key
    assert checked.sha256 == again.sha256


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("slip.csv", b"", "This file is empty"),
        ("slip.csv", b"a,\x00b", r"isn't really a \.csv file"),
        ("slip.xlsx", b"a,b\n1,2", r"isn't really a \.xlsx file"),
    ],
)
async def testUploadsWhoseContentDoesNotFitAreRefused(name: str, data: bytes, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        await uploadService(FakeStore()).check(UploadedFile(name, io.BytesIO(data)), KIND)


async def testABigUploadIsRefusedWithTheLimit() -> None:
    with pytest.raises(FileTooLarge) as caught:
        await uploadService(FakeStore(), maxBytes=10).check(
            UploadedFile("slip.csv", io.BytesIO(b"x" * 11)), KIND
        )
    assert caught.value.data == {"maxMb": 1}


async def testStoringRewindsAndFailuresAreUnavailable() -> None:
    store = FakeStore()
    source = io.BytesIO(b"abc")
    source.read()
    await uploadService(store).store("k.csv", source)
    assert store.files == {"k.csv": b"abc"}
    with pytest.raises(ServiceUnavailable):
        await uploadService(FakeStore(failing=True)).store("k.csv", io.BytesIO(b"abc"))


async def testRemovingReportsAFailureInsteadOfRaising() -> None:
    store = FakeStore()
    store.files["k.csv"] = b"x"
    assert await uploadService(store).remove("k.csv") is True
    assert store.files == {}
    assert await uploadService(FakeStore(failing=True)).remove("k.csv") is False


async def testOpeningStreamsTheFileTypedByItsKey() -> None:
    store = FakeStore()
    store.files["inwards/a1.xlsx"] = b"abcde"
    stream = await uploadService(store).open(StoredDownload("inwards/a1.xlsx", "slip.xlsx"))
    assert [chunk async for chunk in stream.chunks] == [b"ab", b"cd", b"e"]
    assert stream.fileName == "slip.xlsx"
    assert stream.mediaType.endswith("spreadsheetml.sheet")
    store.files["inwards/b2.CSV"] = b"x"
    csv = await uploadService(store).open(StoredDownload("inwards/b2.CSV", "b.csv"))
    assert csv.mediaType == "text/csv"


async def testOpeningAMissingOrUnreachableFileIsRefused() -> None:
    with pytest.raises(ResourceNotFound, match="no longer in storage"):
        await uploadService(FakeStore()).open(StoredDownload("gone.csv", "gone.csv"))
    with pytest.raises(ServiceUnavailable):
        await uploadService(FakeStore(failing=True)).open(StoredDownload("k.csv", "k.csv"))


def readDelivery(
    text: str, mode: RollNumberMode = RollNumberMode.MILL, maxRows: int = 100
) -> list[ReadRow]:
    source = io.BytesIO(text.encode())
    return list(DeliveryReader(maxRows).rows(DeliveryFile(source, FileType.CSV, mode)))


def testADeliveryIsReadWithDittoAndWithoutItsTotalsLine() -> None:
    rows = readDelivery(
        "Mill slip 42\n"
        "Sr,Roll No,Film,Mic,Width,Net Wt,Batch\n"
        "1,S1,BOPP,20,1000,500,B7\n"
        '2,S2,-,"""",1200,510,-\n'
        ",,,,,,\n"
        "Total,,,,,1010,\n"
    )
    assert [row.rowNo for row in rows] == [3, 4]
    assert rows[1].values["film"] == "BOPP"
    assert rows[1].values["micron"] == "20"
    assert rows[1].filled == frozenset({"film", "micron", "supplierRollNo"})


@pytest.mark.parametrize("label", ["Grand Total", "TOTAL:", "Sub-total", "Totals"])
def testTotalsLinesAreRecognised(label: str) -> None:
    rows = readDelivery(f"Roll No,Film,Mic,Width,Weight\nS1,BOPP,20,1000,5\n{label},,,,5\n")
    assert [row.values["rollNo"] for row in rows] == ["S1"]


def testARollNamedLikeATotalIsKeptWhenItHasANumber() -> None:
    rows = readDelivery("Roll No,Film,Mic,Width,Weight,Remarks\nS1,BOPP,20,1000,5,Total ok\n")
    assert len(rows) == 1


def testTheRollNumberColumnIsNeededOnlyInMillMode() -> None:
    text = "Film,Mic,Width,Weight\nBOPP,20,1000,5\n"
    with pytest.raises(MissingColumns):
        readDelivery(text)
    assert len(readDelivery(text, RollNumberMode.OWN)) == 1


def testTheRowLimitComesFromConfig() -> None:
    with pytest.raises(TooManyRows):
        readDelivery("Roll No,Film,Mic,Width,Weight\nS1,B,1,1,1\nS2,B,1,1,1\n", maxRows=1)
