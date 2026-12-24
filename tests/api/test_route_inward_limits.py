# Upload size limits (MAX_UPLOAD_MB, here 1 MB) and the removal of drafts
# left behind (the staleDrafts job's work).

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.config import Settings
from app.core.database import Database
from app.dependencies.deps_files import buildFileStore
from app.dependencies.deps_inwards import ReceivingKit, buildInwardDraftService
from tests.api.test_route_inwards import API, GOOD_ROWS, csvOf, draftOf, upload
from tests.support.accounts import DbProbe

MB = 1024 * 1024


@pytest.fixture
def settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"maxUploadMb": 1})


@pytest.fixture
async def masters(db: DbProbe) -> dict[str, int]:
    await db.execute("INSERT INTO films (name) VALUES ('BOPP'), ('PET')")
    await db.execute("INSERT INTO treatments (name) VALUES ('Corona')")
    mill = await db.fetchval("INSERT INTO suppliers (name) VALUES ('Mill A') RETURNING id")
    return {"mill": mill}


def storedFiles(settings: Settings) -> list[Path]:
    root = Path(settings.localFilesDir)
    return [path for path in root.rglob("*") if path.is_file()] if root.exists() else []


async def testADeclaredBodyOverTheLimitIsRefusedBeforeReading(staffClient: AsyncClient) -> None:
    response = await staffClient.post(
        f"{API}/inwards/drafts",
        content=b"x" * 10,
        headers={"content-length": str(2 * MB), "content-type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413
    assert response.json() == {
        "code": "FILE_TOO_LARGE",
        "message": "This file is larger than 1 MB",
        "data": {"maxMb": 1},
    }


# A well-formed upload sent without a Content-Length is counted as it
# streams in and cut off at the limit.
async def testABodyStreamedPastTheLimitIsCutOff(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int]
) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield (
            b'--b\r\nContent-Disposition: form-data; name="file"; filename="slip.csv"\r\n'
            b"Content-Type: text/csv\r\n\r\n"
        )
        for _ in range(3):
            yield b"x" * MB
        yield b"\r\n--b--\r\n"

    response = await staffClient.post(
        f"{API}/inwards/drafts",
        content=chunks(),
        headers={"content-type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413
    assert response.json() == {
        "code": "FILE_TOO_LARGE",
        "message": "This file is larger than 1 MB",
        "data": {"maxMb": 1},
    }
    assert await db.fetchval("SELECT count(*) FROM inward_drafts") == 0


async def testAFileJustOverTheLimitIsRefusedWithTheLimit(
    staffClient: AsyncClient, db: DbProbe, masters: dict[str, int], settings: Settings
) -> None:
    content = csvOf(*GOOD_ROWS) + b"," * (MB + 10)
    response = await upload(staffClient, masters["mill"], content)
    assert response.status_code == 413
    assert response.json()["message"] == "This file is larger than 1 MB"
    assert response.json()["data"] == {"maxMb": 1}
    assert await db.fetchval("SELECT count(*) FROM inward_drafts") == 0
    assert storedFiles(settings) == []


async def testTheLimitIsShownOnTheUploadScreen(staffClient: AsyncClient) -> None:
    rules = (await staffClient.get(f"{API}/inwards/upload-rules")).json()["data"]
    assert rules["maxUploadMb"] == 1


async def testStaleDraftsAreRemovedWithTheirFiles(
    staffClient: AsyncClient,
    db: DbProbe,
    masters: dict[str, int],
    settings: Settings,
    database: Database,
) -> None:
    fresh = await draftOf(staffClient, masters["mill"], csvOf(*GOOD_ROWS))
    old = await draftOf(staffClient, masters["mill"], csvOf("S9,BOPP,,20,1000,,5,,,"))
    cutOff = await draftOf(staffClient, masters["mill"], csvOf("S8,BOPP,,20,1000,,5,,,"))
    await db.execute(
        "UPDATE inward_drafts SET updated_at = now() - interval '25 hours' WHERE id = $1", old["id"]
    )
    await db.execute(
        "UPDATE inward_drafts SET status = 'reading', updated_at = now() - interval '20 minutes' "
        "WHERE id = $1",
        cutOff["id"],
    )
    assert len(storedFiles(settings)) == 3
    kit = ReceivingKit(settings=settings, fileStore=buildFileStore(settings))
    async with database.sessionFactory() as session:
        removed = await buildInwardDraftService(session, kit).removeStaleDrafts()
    assert removed == 2
    left = await db.fetch("SELECT id FROM inward_drafts")
    assert [row["id"] for row in left] == [fresh["id"]]
    assert len(storedFiles(settings)) == 1
    async with database.sessionFactory() as session:
        assert await buildInwardDraftService(session, kit).removeStaleDrafts() == 0
