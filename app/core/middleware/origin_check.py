from fastapi import FastAPI, Request, Response

from app.constants.const_http import (
    ORIGIN_HEADER,
    SEC_FETCH_CROSS_SITE,
    SEC_FETCH_SITE_HEADER,
    UNSAFE_METHODS,
)
from app.core.errors.http import Forbidden
from app.core.middleware.types import CallNext


# Requests that change data must come from our own site (system design §11).
# A browser always sends Origin on such requests; tools that send none pass.
class OriginCheckMiddleware:
    def __init__(self, allowedOrigins: frozenset[str]) -> None:
        self.allowedOrigins = allowedOrigins

    def install(self, app: FastAPI) -> None:
        app.middleware("http")(self.dispatch)

    # Raises Forbidden for a data-changing request from another site.
    async def dispatch(self, request: Request, callNext: CallNext) -> Response:
        if request.method in UNSAFE_METHODS and self.isForeign(request):
            raise Forbidden("Request did not come from this site")
        return await callNext(request)

    def isForeign(self, request: Request) -> bool:
        origin = request.headers.get(ORIGIN_HEADER)
        if origin is not None:
            return origin not in self.allowedOrigins
        return request.headers.get(SEC_FETCH_SITE_HEADER) == SEC_FETCH_CROSS_SITE
