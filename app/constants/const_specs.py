# How a roll spec reads in messages, lists, documents and the audit log, the
# same as on the screens: "BOPP · Gloss · 20 mic · 1,000 mm".

SPEC_MICRON_UNIT = "mic"
SPEC_WIDTH_UNIT = "mm"
SPEC_SEPARATOR = " · "
# Postgres to_char picture for a micron or width ("1,000." before the
# trailing point is trimmed); widths stay under 100,000 mm.
SPEC_SQL_NUMBER_FORMAT = "FM999,990.999"
