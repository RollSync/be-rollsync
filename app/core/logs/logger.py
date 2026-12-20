from abc import ABC, abstractmethod
from typing import Any


# The logging interface every class depends on. structlog sits behind it, so a
# class never imports structlog. Fields are keyword arguments in camelCase.
class AppLogger(ABC):
    @abstractmethod
    def debug(self, message: str, **fields: Any) -> None: ...

    @abstractmethod
    def info(self, message: str, **fields: Any) -> None: ...

    @abstractmethod
    def warning(self, message: str, **fields: Any) -> None: ...

    @abstractmethod
    def error(self, message: str, **fields: Any) -> None: ...

    # Log an error together with the traceback of the exception being handled.
    @abstractmethod
    def exception(self, message: str, **fields: Any) -> None: ...
