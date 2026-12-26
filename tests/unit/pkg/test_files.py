# File storage (a local folder and S3) and the upload inspector.

import hashlib
import io
from decimal import Decimal
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from app.pkg.files.file_inspector import FileInspector, FileTooBig, InspectorLimits
from app.pkg.files.file_store import FileNotStored, FileStoreError, StoredFile
from app.pkg.files.local_file_store import LocalFileStore
from app.pkg.files.s3_file_store import S3FileStore, S3Options
from app.pkg.utils.numbers import plainDecimal

MB = 1024 * 1024


def s3Client() -> Any:
    return boto3.client(
        "s3", region_name="ap-south-1", aws_access_key_id="test", aws_secret_access_key="test"
    )


def s3Store(client: Any, prefix: str) -> S3FileStore:
    options = S3Options(bucket="rolls", prefix=prefix, chunkBytes=8 * MB, maxConcurrency=2)
    return S3FileStore(client, options)


async def testLocalStoreSavesReplacesAndDeletes(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path, chunkBytes=4)
    await store.put("inwards/2026/12/a.csv", io.BytesIO(b"first version"))
    await store.put("inwards/2026/12/a.csv", io.BytesIO(b"second"))
    saved = tmp_path / "inwards" / "2026" / "12" / "a.csv"
    assert saved.read_bytes() == b"second"
    assert [path.name for path in saved.parent.iterdir()] == ["a.csv"]
    await store.delete("inwards/2026/12/a.csv")
    await store.delete("inwards/2026/12/a.csv")
    assert not saved.exists()


async def testLocalStoreReadsFromTheCurrentPosition(tmp_path: Path) -> None:
    source = io.BytesIO(b"skip-keep")
    source.seek(5)
    await LocalFileStore(tmp_path, chunkBytes=2).put("k.csv", source)
    assert (tmp_path / "k.csv").read_bytes() == b"keep"


@pytest.mark.parametrize("key", ["../escape.csv", "/etc/passwd", "a/../../b.csv", "", "."])
async def testLocalStoreRefusesKeysOutsideItsFolder(tmp_path: Path, key: str) -> None:
    store = LocalFileStore(tmp_path / "files", chunkBytes=4)
    with pytest.raises(FileStoreError, match="Unsafe"):
        await store.put(key, io.BytesIO(b"x"))


async def testLocalStoreLeavesNoPartialFileWhenWritingFails(tmp_path: Path) -> None:
    class Broken(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            raise OSError("disk gone")

    store = LocalFileStore(tmp_path, chunkBytes=4)
    with pytest.raises(FileStoreError):
        await store.put("x/y.csv", Broken())
    assert list((tmp_path / "x").iterdir()) == []


async def testS3StoreUploadsUnderThePrefix() -> None:
    client = s3Client()
    with Stubber(client) as stub:
        stub.add_response(
            "put_object",
            {},
            {
                "Bucket": "rolls",
                "Key": "rollsync/inwards/a.csv",
                "Body": ANY,
                "ChecksumAlgorithm": ANY,
            },
        )
        stub.add_response("delete_object", {}, {"Bucket": "rolls", "Key": "rollsync/inwards/a.csv"})
        store = s3Store(client, "/rollsync/")
        await store.put("inwards/a.csv", io.BytesIO(b"data"))
        await store.delete("inwards/a.csv")
        stub.assert_no_pending_responses()


async def testS3StoreWithoutAPrefixUsesTheKey() -> None:
    client = s3Client()
    with Stubber(client) as stub:
        stub.add_response("delete_object", {}, {"Bucket": "rolls", "Key": "a.csv"})
        await s3Store(client, "").delete("a.csv")


async def testS3FailuresBecomeFileStoreErrors() -> None:
    client = s3Client()
    with Stubber(client) as stub:
        stub.add_client_error("delete_object", "AccessDenied")
        with pytest.raises(FileStoreError, match="AccessDenied"):
            await s3Store(client, "").delete("a.csv")


async def readAll(stored: StoredFile) -> list[bytes]:
    return [chunk async for chunk in stored.chunks()]


async def testLocalStoreOpensAFileInChunks(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path, chunkBytes=4)
    await store.put("in/a.csv", io.BytesIO(b"0123456789"))
    assert await readAll(await store.open("in/a.csv")) == [b"0123", b"4567", b"89"]
    with pytest.raises(FileNotStored):
        await store.open("in/gone.csv")
    with pytest.raises(FileStoreError, match="Unsafe"):
        await store.open("../a.csv")


async def testS3StoreOpensAnObjectUnderThePrefix() -> None:
    client = s3Client()
    with Stubber(client) as stub:
        body = StreamingBody(io.BytesIO(b"hello"), 5)
        stub.add_response(
            "get_object", {"Body": body}, {"Bucket": "rolls", "Key": "rollsync/inwards/a.csv"}
        )
        stored = await s3Store(client, "rollsync").open("inwards/a.csv")
        assert b"".join(await readAll(stored)) == b"hello"


@pytest.mark.parametrize(
    ("code", "error"),
    [("NoSuchKey", FileNotStored), ("404", FileNotStored), ("AccessDenied", FileStoreError)],
)
async def testS3OpenFailures(code: str, error: type[Exception]) -> None:
    client = s3Client()
    with Stubber(client) as stub:
        stub.add_client_error("get_object", code)
        with pytest.raises(error):
            await s3Store(client, "").open("a.csv")


def testInspectorMeasuresHashesAndRewinds() -> None:
    data = b"0123456789" * 3
    source = io.BytesIO(data)
    facts = FileInspector(InspectorLimits(maxBytes=100, chunkBytes=7, headBytes=4)).inspect(source)
    assert (facts.sizeBytes, facts.sha256, facts.head) == (
        30,
        hashlib.sha256(data).hexdigest(),
        b"0123",
    )
    assert source.tell() == 0


@pytest.mark.parametrize(("size", "headBytes"), [(11, 4), (11, 64)])
def testInspectorRefusesAFileOverTheLimit(size: int, headBytes: int) -> None:
    inspector = FileInspector(InspectorLimits(maxBytes=10, chunkBytes=3, headBytes=headBytes))
    with pytest.raises(FileTooBig):
        inspector.inspect(io.BytesIO(b"x" * size))


def testInspectorAcceptsAFileExactlyAtTheLimit() -> None:
    inspector = FileInspector(InspectorLimits(maxBytes=10, chunkBytes=3, headBytes=4))
    assert inspector.inspect(io.BytesIO(b"x" * 10)).sizeBytes == 10


@pytest.mark.parametrize(
    ("value", "text"),
    [("12.50", "12.5"), ("20.0", "20"), ("1E+3", "1000"), ("0.000", "0"), ("-0.0", "0")],
)
def testPlainDecimal(value: str, text: str) -> None:
    assert plainDecimal(Decimal(value)) == text
