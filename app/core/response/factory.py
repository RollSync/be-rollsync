import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import quote

from fastapi import Response
from fastapi.responses import StreamingResponse

from app.constants.const_http import CONTENT_DISPOSITION_HEADER
from app.constants.const_response import SUCCESS_CODE, SUCCESS_MESSAGE
from app.core.response.model import RestResponse

UNSAFE_FILE_NAME_CHARACTERS = re.compile(r'["\\\r\n]')
NON_ASCII_CHARACTERS = re.compile(r"[^\x20-\x7e]")
ASCII_STAND_IN = "_"


# A file sent back as a download: its bytes, the name the browser saves it
# under, and its media type.
@dataclass(frozen=True)
class FileDownload:
    content: bytes
    fileName: str
    mediaType: str


# A file sent back a chunk at a time (a stored upload, a large export), so it
# is never held in memory whole.
@dataclass(frozen=True)
class FileStream:
    chunks: AsyncIterator[bytes]
    fileName: str
    mediaType: str


# Wrap a successful result in the standard envelope.
def sendSuccessResponse[T](
    data: T | None = None, message: str = SUCCESS_MESSAGE
) -> RestResponse[T]:
    return RestResponse[T](code=SUCCESS_CODE, message=message, data=data)


# Return a file itself instead of the JSON envelope. A failed download never
# reaches here: the exception middleware answers with the error envelope.
def sendFileResponse(file: FileDownload) -> Response:
    return Response(
        content=file.content,
        media_type=file.mediaType,
        headers={CONTENT_DISPOSITION_HEADER: attachmentOf(file.fileName)},
    )


# Send a file as it is read. The file is opened before this is called, so a
# missing file is still answered with the error envelope.
def sendStreamResponse(file: FileStream) -> StreamingResponse:
    return StreamingResponse(
        file.chunks,
        media_type=file.mediaType,
        headers={CONTENT_DISPOSITION_HEADER: attachmentOf(file.fileName)},
    )


# The Content-Disposition value saving the file under fileName. Headers are
# ASCII: a name with other letters ("डिलीवरी.xlsx") also goes in filename*
# (RFC 6266), which browsers prefer, with an ASCII stand-in in filename.
def attachmentOf(fileName: str) -> str:
    safeName = UNSAFE_FILE_NAME_CHARACTERS.sub("", fileName)
    plainName = NON_ASCII_CHARACTERS.sub(ASCII_STAND_IN, safeName)
    if plainName == safeName:
        return f'attachment; filename="{plainName}"'
    return f"attachment; filename=\"{plainName}\"; filename*=UTF-8''{quote(safeName)}"
