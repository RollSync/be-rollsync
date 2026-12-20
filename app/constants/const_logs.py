# Logging set-up: which library loggers are routed through ours.

UVICORN_LOGGERS = ("uvicorn", "uvicorn.error")
# Requests are logged by our own middleware, with the request ID.
UVICORN_ACCESS_LOGGER = "uvicorn.access"
# Our logging adapter; skipped when finding which file and line logged.
LOG_ADAPTER_MODULE = "app.core.logs"

# Log fields that are always blanked before a line is written (compared without
# case). Any field whose name contains one of the fragments is blanked too.
LOG_REDACTED_FIELDS = frozenset({"code", "recoverycode", "otp", "cookie", "authorization"})
LOG_REDACTED_FRAGMENTS = ("password", "token", "secret")
LOG_REDACTED_VALUE = "[redacted]"
