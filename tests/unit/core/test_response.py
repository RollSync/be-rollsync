from app.core.response.factory import FileDownload, sendFileResponse, sendSuccessResponse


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
