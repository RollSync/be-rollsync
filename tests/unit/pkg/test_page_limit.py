import pytest

from app.pkg.utils.page_limit import PageLimitDefaults, PageLimitResolver

RESOLVER = PageLimitResolver(PageLimitDefaults(page=1, limit=50, maxLimit=200))


@pytest.mark.parametrize(
    ("page", "limit", "expected"),
    [
        ("", "", (1, 50)),
        ("3", "20", (3, 20)),
        ("abc", "-5", (1, 50)),
        ("0", "0", (1, 50)),
        ("2", "5000", (2, 200)),
    ],
)
def testResolvesWithSafeDefaults(page: str, limit: str, expected: tuple[int, int]) -> None:
    assert RESOLVER.resolve(page, limit) == expected
