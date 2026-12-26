# Fixtures shared by the API tests of stock: the master lists rolls refer to.

import pytest

from tests.support.accounts import DbProbe


# Films BOPP (with a density) and PET, treatment Corona, suppliers Mill A and
# Mill B, and an inactive supplier: their ids by "mill", "other" and "closed".
@pytest.fixture
async def masters(db: DbProbe) -> dict[str, int]:
    await db.execute(
        "INSERT INTO films (name, density_g_cm3) VALUES ('BOPP', 0.905), ('PET', NULL)"
    )
    await db.execute("INSERT INTO treatments (name) VALUES ('Corona')")
    mill = await db.fetchval("INSERT INTO suppliers (name) VALUES ('Mill A') RETURNING id")
    other = await db.fetchval("INSERT INTO suppliers (name) VALUES ('Mill B') RETURNING id")
    closed = await db.fetchval(
        "INSERT INTO suppliers (name, is_active) VALUES ('Old Mill', false) RETURNING id"
    )
    return {"mill": mill, "other": other, "closed": closed}
