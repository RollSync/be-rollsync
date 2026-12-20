from dataclasses import dataclass


# The defaults and ceiling a PageLimitResolver applies.
@dataclass(frozen=True)
class PageLimitDefaults:
    page: int
    limit: int
    maxLimit: int


# Turns the raw ?page= and ?limit= strings into numbers. A blank, unreadable or
# non-positive value falls back to its default, and limit never passes the
# ceiling, so a bad query string pages normally instead of failing.
class PageLimitResolver:
    def __init__(self, defaults: PageLimitDefaults) -> None:
        self.defaults = defaults

    def resolve(self, page: str, limit: str) -> tuple[int, int]:
        return self.resolvePage(page), self.resolveLimit(limit)

    def resolvePage(self, page: str) -> int:
        return self.positiveOr(page, self.defaults.page)

    def resolveLimit(self, limit: str) -> int:
        return min(self.positiveOr(limit, self.defaults.limit), self.defaults.maxLimit)

    # The value as a positive integer, or the default.
    def positiveOr(self, raw: str, default: int) -> int:
        parsed = self.parseInt(raw)
        return parsed if parsed is not None and parsed > 0 else default

    def parseInt(self, raw: str) -> int | None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
