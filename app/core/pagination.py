# Paging for list endpoints: ?page=&limit= in, {items, total, page, pages} out
# (inside the envelope's data).

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil
from typing import Self

from pydantic import BaseModel

from app.constants.const_pagination import DEFAULT_LIMIT, DEFAULT_PAGE, MAX_LIMIT
from app.pkg.utils.page_limit import PageLimitDefaults, PageLimitResolver


class PageParams(BaseModel):
    page: int
    limit: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


# One page of rows and the count of all matching rows, as a repository returns it.
@dataclass(frozen=True)
class PageResult[T]:
    items: Sequence[T]
    total: int


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    pages: int

    @classmethod
    def build(cls, result: PageResult[T], params: PageParams) -> Self:
        return cls(
            items=list(result.items),
            total=result.total,
            page=params.page,
            pages=max(1, ceil(result.total / params.limit)),
        )


# FastAPI dependency reading ?page= and ?limit= with safe defaults.
def pageParams(page: str = "", limit: str = "") -> PageParams:
    resolver = PageLimitResolver(
        PageLimitDefaults(page=DEFAULT_PAGE, limit=DEFAULT_LIMIT, maxLimit=MAX_LIMIT)
    )
    resolvedPage, resolvedLimit = resolver.resolve(page, limit)
    return PageParams(page=resolvedPage, limit=resolvedLimit)
