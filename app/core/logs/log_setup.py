# Configures structlog once per process: JSON lines to stdout when deployed,
# coloured console lines locally. Every line carries the service, env, host,
# pid, level, logger, file:line:function, a UTC timestamp and, inside a
# request, its request ID. Library logs (uvicorn, SQLAlchemy, APScheduler) are
# rendered the same way.

import logging
import os
import socket
import sys
from collections.abc import Iterator, Mapping, MutableMapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import structlog
from structlog.typing import Processor

from app.constants.const_app import SERVICE_NAME
from app.constants.const_logs import (
    LOG_ADAPTER_MODULE,
    LOG_REDACTED_FIELDS,
    LOG_REDACTED_FRAGMENTS,
    LOG_REDACTED_VALUE,
    UVICORN_ACCESS_LOGGER,
    UVICORN_LOGGERS,
)
from app.core.config import Settings
from app.core.logs.logger import AppLogger
from app.core.logs.structlog_adapter import StructlogAdapter


# What the log set-up needs from the settings.
@dataclass(frozen=True)
class LogOptions:
    serviceName: str
    env: str
    level: str
    jsonOutput: bool

    # Build the options from the app settings.
    @classmethod
    def fromSettings(cls, settings: Settings) -> "LogOptions":
        return cls(
            serviceName=SERVICE_NAME,
            env=settings.env,
            level=settings.logLevel,
            jsonOutput=settings.logFormat == "json",
        )


# structlog processor stamping every line with the fields that never change
# while the process runs.
class StaticFieldsProcessor:
    def __init__(self, fields: Mapping[str, Any]) -> None:
        self.fields = dict(fields)

    def __call__(
        self, logger: Any, methodName: str, eventDict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        return {**self.fields, **eventDict}


# Configure structlog and the standard logging root for this process. Safe to
# call again (tests build several apps); the last call wins.
def initLogger(options: LogOptions) -> None:
    sharedProcessors = buildSharedProcessors(options)
    structlog.configure(
        processors=[*sharedProcessors, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    routeStandardLogging(options, sharedProcessors)


# Processors run on every line, ours and the libraries'.
# Blanks passwords, tokens, 2FA codes, secrets and cookies before a line is
# written, wherever they come from (system design §11).
class RedactSecretsProcessor:
    def __call__(
        self, logger: Any, methodName: str, eventDict: MutableMapping[str, Any]
    ) -> MutableMapping[str, Any]:
        for key in eventDict:
            if self.isSecret(key):
                eventDict[key] = LOG_REDACTED_VALUE
        return eventDict

    def isSecret(self, key: str) -> bool:
        lowered = key.lower()
        return lowered in LOG_REDACTED_FIELDS or any(
            fragment in lowered for fragment in LOG_REDACTED_FRAGMENTS
        )


def buildSharedProcessors(options: LogOptions) -> list[Processor]:
    staticFields = {
        "service": options.serviceName,
        "env": options.env,
        "host": socket.gethostname(),
        "pid": os.getpid(),
    }
    callsite = structlog.processors.CallsiteParameter
    return [
        structlog.contextvars.merge_contextvars,
        StaticFieldsProcessor(staticFields),
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.CallsiteParameterAdder(
            {callsite.FILENAME, callsite.LINENO, callsite.FUNC_NAME},
            additional_ignores=[LOG_ADAPTER_MODULE],
        ),
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        RedactSecretsProcessor(),
    ]


# Send the standard logging root (and uvicorn's loggers) through structlog's
# renderer, so every line in the output has one format.
def routeStandardLogging(options: LogOptions, sharedProcessors: list[Processor]) -> None:
    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if options.jsonOutput
        else structlog.dev.ConsoleRenderer(colors=True)
    )
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=sharedProcessors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            renderer,
        ],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(options.level.upper())
    for name in UVICORN_LOGGERS:
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger(UVICORN_ACCESS_LOGGER).disabled = True


# Return the logger for a module or class. initLogger must have run first.
def getLogger(name: str) -> AppLogger:
    return StructlogAdapter(structlog.stdlib.get_logger(name))


# Bind the request ID to every line logged while the request is handled.
@contextmanager
def requestLogContext(requestId: str) -> Iterator[None]:
    with structlog.contextvars.bound_contextvars(requestId=requestId):
        yield


# The request ID of the request being handled, or None outside a request.
def currentRequestId() -> str | None:
    requestId = structlog.contextvars.get_contextvars().get("requestId")
    return requestId if isinstance(requestId, str) else None
