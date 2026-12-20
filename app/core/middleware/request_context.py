import re
import time
import uuid

from fastapi import FastAPI, Request, Response

from app.constants.const_http import REQUEST_ID_HEADER, REQUEST_ID_PATTERN
from app.core.logs import AppLogger, requestLogContext
from app.core.middleware.types import CallNext


# Gives every request an ID (the caller's X-Request-ID when it looks valid),
# binds it to every log line of the request, returns it as a header, and logs
# one line per request with its status and duration.
class RequestContextMiddleware:
    def __init__(self, logger: AppLogger) -> None:
        self.logger = logger
        self.requestIdPattern = re.compile(REQUEST_ID_PATTERN)

    def install(self, app: FastAPI) -> None:
        app.middleware("http")(self.dispatch)

    async def dispatch(self, request: Request, callNext: CallNext) -> Response:
        requestId = self.resolveRequestId(request)
        started = time.perf_counter()
        with requestLogContext(requestId):
            response = await callNext(request)
            response.headers[REQUEST_ID_HEADER] = requestId
            self.logger.info(
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                durationMs=round((time.perf_counter() - started) * 1000, 1),
            )
        return response

    # Keep the caller's request ID when it looks like one, otherwise make one.
    def resolveRequestId(self, request: Request) -> str:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        return incoming if self.requestIdPattern.match(incoming) else uuid.uuid4().hex
