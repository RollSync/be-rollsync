from typing import Any


# Base of every error the API returns on purpose. A subclass sets its code,
# HTTP status and default message; data carries details for the client.
class AppException(Exception):
    code = "APP_ERROR"
    httpStatus = 500
    defaultMessage = "Application error"

    def __init__(self, message: str | None = None, data: dict[str, Any] | None = None) -> None:
        self.message = message or self.defaultMessage
        self.data = data
        super().__init__(self.message)
