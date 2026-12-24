# Header names and request rules used by the HTTP middleware.

REQUEST_ID_HEADER = "X-Request-ID"
# A request ID sent by the caller is kept only when it looks like one of ours.
REQUEST_ID_PATTERN = r"^[A-Za-z0-9-]{8,64}$"

ORIGIN_HEADER = "origin"
SEC_FETCH_SITE_HEADER = "sec-fetch-site"
SEC_FETCH_CROSS_SITE = "cross-site"

# Methods that change data; only these get the Origin check.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

CONTENT_DISPOSITION_HEADER = "Content-Disposition"
# Lower-case, as ASGI gives header names.
CONTENT_LENGTH_HEADER = "content-length"
