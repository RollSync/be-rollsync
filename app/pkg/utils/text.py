# Plain-English text helpers.

from collections.abc import Sequence


# One of two message forms by count: forms = (singular, plural), each a
# format string that may use {count} and the given values.
def pluralOf(count: int, forms: tuple[str, str], **values: object) -> str:
    singular, plural = forms
    return (singular if count == 1 else plural).format(count=count, **values)


# "a", "a or b", "a, b or c": choices as a sentence reads them.
def orList(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} or {items[-1]}"
