from app.pkg.utils.text import pluralOf

FORMS = ("1 row needs fixing in {draft}", "{count} rows need fixing in {draft}")


def testOneTakesTheSingularAndEveryOtherCountThePlural() -> None:
    assert pluralOf(1, FORMS, draft="D1") == "1 row needs fixing in D1"
    assert pluralOf(3, FORMS, draft="D1") == "3 rows need fixing in D1"
    assert pluralOf(0, FORMS, draft="D1") == "0 rows need fixing in D1"
