import re
from dataclasses import dataclass

from fastapi import Response

from app.constants.const_http import CONTENT_DISPOSITION_HEADER
from app.constants.const_response import SUCCESS_CODE, SUCCESS_MESSAGE
from app.core.response.model import RestResponse

UNSAFE_FILE_NAME_CHARACTERS = re.compile(r'["\\\r\n]')


# A file sent back as a download: its bytes, the name the browser saves it
# under, and its media type.
@dataclass(frozen=True)
class FileDownload:
    content: bytes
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
    safeName = UNSAFE_FILE_NAME_CHARACTERS.sub("", file.fileName)
    return Response(
        content=file.content,
        media_type=file.mediaType,
        headers={CONTENT_DISPOSITION_HEADER: f'attachment; filename="{safeName}"'},
    )
