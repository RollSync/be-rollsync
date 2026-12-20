from typing import Any

from structlog.stdlib import BoundLogger

from app.core.logs.logger import AppLogger


# AppLogger backed by a structlog logger.
class StructlogAdapter(AppLogger):
    def __init__(self, logger: BoundLogger) -> None:
        self.logger = logger

    def debug(self, message: str, **fields: Any) -> None:
        self.logger.debug(message, **fields)

    def info(self, message: str, **fields: Any) -> None:
        self.logger.info(message, **fields)

    def warning(self, message: str, **fields: Any) -> None:
        self.logger.warning(message, **fields)

    def error(self, message: str, **fields: Any) -> None:
        self.logger.error(message, **fields)

    def exception(self, message: str, **fields: Any) -> None:
        self.logger.exception(message, **fields)
