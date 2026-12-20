# Logging set-up: which library loggers are routed through ours.

UVICORN_LOGGERS = ("uvicorn", "uvicorn.error")
# Requests are logged by our own middleware, with the request ID.
UVICORN_ACCESS_LOGGER = "uvicorn.access"
# Our logging adapter; skipped when finding which file and line logged.
LOG_ADAPTER_MODULE = "app.core.logs"
