from httpx import AsyncClient


async def testLiveAnswersInTheEnvelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"code": "00000", "message": "Success", "data": {"status": "ok"}}
    assert response.headers["x-request-id"]


async def testReadyReachesTheDatabase(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health/ready")
    assert response.status_code == 200
    assert response.json()["data"] == {"status": "ok"}


async def testCallerRequestIdIsKept(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={"x-request-id": "abcd-1234-efgh"})
    assert response.headers["x-request-id"] == "abcd-1234-efgh"


async def testUnknownRouteUsesTheErrorEnvelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/nope")
    assert response.status_code == 404
    assert response.json() == {"code": "RESOURCE_NOT_FOUND", "message": "Not found", "data": None}


async def testWrongMethodUsesTheErrorEnvelope(client: AsyncClient) -> None:
    response = await client.post("/api/v1/health", headers={"origin": "http://testserver"})
    assert response.status_code == 405
    assert response.json()["code"] == "METHOD_NOT_ALLOWED"


async def testWritesFromAnotherSiteAreRefused(client: AsyncClient) -> None:
    response = await client.post("/api/v1/health", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"
    assert response.headers["x-request-id"]
