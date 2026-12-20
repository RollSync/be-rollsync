# Renders every failure as the standard envelope and logs it once, with where
# it was raised. Registered outermost, so it also renders errors raised by the
# other middleware. FastAPI handles request-validation and HTTP errors before
# any middleware sees them, so the same renderer is registered as their
# exception handler too.

import math
import os
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.core.errors.base import AppException
from app.core.errors.mapper import ErrorMapper
from app.core.logs import AppLogger, currentRequestId
from app.core.middleware.types import CallNext
from app.core.response.model import RestResponse


class ExceptionMiddleware:
    def __init__(self, logger: AppLogger) -> None:
        self.logger = logger
        self.mapper = ErrorMapper()

    # Attach the middleware and the exception handlers to the app.
    def install(self, app: FastAPI) -> None:
        app.middleware("http")(self.dispatch)
        app.add_exception_handler(RequestValidationError, self.handle)
        app.add_exception_handler(HTTPException, self.handle)

    # Run the request; render whatever it raises.
    async def dispatch(self, request: Request, callNext: CallNext) -> Response:
        try:
            return await callNext(request)
        except Exception as exc:
            return self.render(request, exc)

    async def handle(self, request: Request, exc: Exception) -> Response:
        return self.render(request, exc)

    # Map the exception, log it once, and build the error envelope. A server
    # error also returns the request ID, so a user can quote it.
    def render(self, request: Request, exc: Exception) -> JSONResponse:
        appException = self.mapper.toAppException(exc)
        self.logFailure(request, exc, appException)
        data = appException.data
        if appException.httpStatus >= 500:
            data = {**(data or {}), "requestId": currentRequestId()}
        body = RestResponse[Any](code=appException.code, message=appException.message, data=data)
        return JSONResponse(
            status_code=appException.httpStatus, content=self.sanitizeNan(body.model_dump())
        )

    # Server errors are logged with their traceback; client errors as a warning.
    def logFailure(self, request: Request, exc: Exception, appException: AppException) -> None:
        fields = {
            "path": request.url.path,
            "method": request.method,
            "errorCode": appException.code,
            "status": appException.httpStatus,
            **self.extractOrigin(exc),
        }
        if appException.httpStatus >= 500:
            self.logger.exception("request failed", **fields)
        else:
            self.logger.warning("request refused", **fields)

    # The file, line and function where the exception was raised (the last
    # frame of its traceback), plus its type and text.
    def extractOrigin(self, exc: Exception) -> dict[str, Any]:
        origin: dict[str, Any] = {"errorType": type(exc).__name__, "errorMessage": str(exc)}
        frame = exc.__traceback__
        if frame is None:
            return origin
        while frame.tb_next is not None:
            frame = frame.tb_next
        code = frame.tb_frame.f_code
        return {
            **origin,
            "raisedAt": f"{os.path.basename(code.co_filename)}:{frame.tb_lineno}",
            "function": code.co_name,
        }

    # Replace NaN and infinity with None, which JSON can't carry.
    def sanitizeNan(self, value: Any) -> Any:
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        if isinstance(value, dict):
            return {key: self.sanitizeNan(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.sanitizeNan(item) for item in value]
        return value
