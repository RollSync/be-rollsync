# Plain-English text helpers.


# One of two message forms by count: forms = (singular, plural), each a
# format string that may use {count} and the given values.
def pluralOf(count: int, forms: tuple[str, str], **values: object) -> str:
    singular, plural = forms
    return (singular if count == 1 else plural).format(count=count, **values)
