from collections.abc import AsyncIterator

from app.core.response.factory import (
    FileDownload,
    FileStream,
    sendFileResponse,
    sendStreamResponse,
    sendSuccessResponse,
)


def testSuccessUsesCodeZeros() -> None:
    assert sendSuccessResponse({"a": 1}).model_dump() == {
        "code": "00000",
        "message": "Success",
        "data": {"a": 1},
    }


def testFileDownloadSetsTheSafeFileName() -> None:
    response = sendFileResponse(
        FileDownload(
            content=b"x", fileName='stock "31 Mar".xlsx', mediaType="application/vnd.ms-excel"
        )
    )
    assert response.headers["content-disposition"] == 'attachment; filename="stock 31 Mar.xlsx"'
    assert response.body == b"x"


def testANonAsciiFileNameKeepsItsCharactersForBrowsers() -> None:
    response = sendFileResponse(
        FileDownload(content=b"x", fileName="स्टॉक ₹.csv", mediaType="text/csv")
    )
    assert response.headers["content-disposition"] == (
        'attachment; filename="_____ _.csv"; '
        "filename*=UTF-8''%E0%A4%B8%E0%A5%8D%E0%A4%9F%E0%A5%89%E0%A4%95%20%E2%82%B9.csv"
    )


async def testAStreamSendsEveryChunkAsAnAttachment() -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"ab"
        yield b"c"

    response = sendStreamResponse(
        FileStream(chunks=chunks(), fileName="a.csv", mediaType="text/csv")
    )
    assert response.headers["content-disposition"] == 'attachment; filename="a.csv"'
    assert response.media_type == "text/csv"
    assert [chunk async for chunk in response.body_iterator] == [b"ab", b"c"]
