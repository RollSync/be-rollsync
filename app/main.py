# Builds the FastAPI app: logging, the database, the middleware chain and the
# /api/v1 routes. Run with: uvicorn app.main:createApp --factory

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import apiRouter
from app.constants.const_app import APP_TITLE, APP_VERSION, DOCS_URL, OPENAPI_URL
from app.constants.const_auth import LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW_SECONDS
from app.core.config import Settings, getSettings
from app.core.database import Database
from app.core.logs import AppLogger, LogOptions, getLogger, initLogger
from app.core.middleware.body_limit import BodySizeLimitMiddleware
from app.core.middleware.exception_middleware import ExceptionMiddleware
from app.core.middleware.origin_check import OriginCheckMiddleware
from app.core.middleware.request_context import RequestContextMiddleware
from app.core.ratelimit import SlidingWindowLimiter
from app.dependencies.deps_files import buildFileStore


# Build the app. settings is given by tests; the server reads the environment.
def createApp(settings: Settings | None = None) -> FastAPI:
    settings = settings or getSettings()
    initLogger(LogOptions.fromSettings(settings))
    logger = getLogger("app.main")
    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        lifespan=buildLifespan(settings, logger),
        openapi_url=OPENAPI_URL,
        docs_url=None if settings.isDeployed else DOCS_URL,
        redoc_url=None,
    )
    app.state.loginLimiter = SlidingWindowLimiter(LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW_SECONDS)
    app.state.fileStore = buildFileStore(settings)
    installMiddleware(app, settings)
    app.include_router(apiRouter)
    return app


# Open the database pool at start-up (waiting for the database if needed) and
# close it at shutdown.
def buildLifespan(
    settings: Settings, logger: AppLogger
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        database = Database(settings, getLogger("app.database"))
        await database.connectWithRetry()
        app.state.settings = settings
        app.state.database = database
        logger.info("api started", env=settings.env)
        yield
        await database.dispose()
        logger.info("api stopped")

    return lifespan


# Starlette runs the last-added middleware first, so the order below runs
# request context -> exception rendering -> origin check -> (CORS) -> body
# size limit -> routes.
# The request ID therefore reaches every log line, including error logs.
def installMiddleware(app: FastAPI, settings: Settings) -> None:
    BodySizeLimitMiddleware.install(app, settings.maxUploadMb)
    if settings.corsOrigins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.corsOrigins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    OriginCheckMiddleware(settings.allowedOrigins).install(app)
    ExceptionMiddleware(getLogger("app.errors")).install(app)
    RequestContextMiddleware(getLogger("app.request")).install(app)
