# Refuses a request body bigger than the server accepts, before it is read:
# a declared Content-Length over the limit is refused at once, and a body sent
# without one is counted as it streams in and cut off at the limit. Without
# this, an upload would be spooled to disk in full before any check ran.
#
# Starlette's own RequestBodyLimitMiddleware is not used: for an over-long
# declared Content-Length it replaces the app's response with plain text,
# which would break the standard error envelope.

from fastapi import FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.constants.const_files import BYTES_PER_MB, MULTIPART_OVERHEAD_BYTES
from app.constants.const_http import CONTENT_LENGTH_HEADER
from app.core.errors.http import BodyTooLarge


# maxMb is the largest upload (MAX_UPLOAD_MB); the body may also carry the
# multipart wrapping and the form fields.
class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, maxMb: int) -> None:
        self.app = app
        self.maxMb = maxMb
        self.maxBytes = maxMb * BYTES_PER_MB + MULTIPART_OVERHEAD_BYTES

    # Install it before any other middleware so it runs innermost, right
    # around the routes: the routes then call its receive directly, and the
    # 413 reaches the exception handlers as itself rather than wrapped in the
    # exception group of a BaseHTTPMiddleware's task group.
    @classmethod
    def install(cls, app: FastAPI, maxMb: int) -> None:
        app.add_middleware(cls, maxMb=maxMb)

    # Raises BodyTooLarge (413 FILE_TOO_LARGE) when the body is, or grows, too big.
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = declaredLength(scope)
        if declared is not None and declared > self.maxBytes:
            raise BodyTooLarge(self.maxMb)
        received = 0

        async def countingReceive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.maxBytes:
                    raise BodyTooLarge(self.maxMb)
            return message

        await self.app(scope, countingReceive, send)


# The Content-Length the client declared, or None when it sent none or nonsense.
def declaredLength(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name.decode("latin-1").lower() == CONTENT_LENGTH_HEADER:
            text = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else None
    return None
