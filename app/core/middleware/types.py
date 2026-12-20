from collections.abc import Awaitable, Callable

from fastapi import Request, Response

# The next step of the middleware chain, as Starlette passes it.
CallNext = Callable[[Request], Awaitable[Response]]
