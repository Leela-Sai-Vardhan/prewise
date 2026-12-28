import asyncio

import httpx

from api.index import app


async def _get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def test_health() -> None:
    response = asyncio.run(_get("/health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_root() -> None:
    response = asyncio.run(_get("/"))
    assert response.status_code == 200
    assert "Prewise Lead Automation" in response.text


if __name__ == "__main__":
    test_health()
    test_root()
    print("health checks passed")
