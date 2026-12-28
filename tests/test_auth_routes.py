from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.routing import APIRoute

from api.index import app

PROTECTED_CASES: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/tasks/tick", None),
    ("GET", "/admin/leads", None),
    ("GET", "/admin/audit", None),
    ("GET", "/admin/metrics", None),
    ("GET", "/admin/automation", None),
    ("GET", "/admin/leads/lead-1", None),
    ("POST", "/admin/leads/lead-1/reply", {"message": "hello"}),
    ("GET", "/admin/review", None),
    ("GET", "/admin/review/queue", None),
    ("POST", "/admin/leads/lead-1/claim", {"reviewer": "alice"}),
    ("POST", "/admin/leads/lead-1/outcome", {"reviewer": "alice", "outcome": "accepted"}),
    ("POST", "/admin/leads/lead-1/assign", {"reviewer": "alice", "assignee": "bob"}),
    ("POST", "/admin/leads/lead-1/correct", {"reviewer": "alice", "score": "hot"}),
    ("POST", "/admin/leads/lead-1/requalify", {"reviewer": "alice"}),
    ("POST", "/admin/tick", None),
    ("POST", "/admin/clock/fast-forward", {"hours": 24}),
]


async def _call(method: str, path: str, headers: dict[str, str] | None = None, json_body: dict[str, Any] | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, headers=headers or {}, json=json_body)


def test_every_admin_and_task_route_is_covered() -> None:
    discovered = {
        (method, route.path.replace("{lead_id}", "lead-1"))
        for route in app.routes
        if isinstance(route, APIRoute) and (route.path.startswith("/admin") or route.path.startswith("/tasks"))
        for method in (route.methods or set())
        if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    }
    tested = {(method, path) for method, path, _ in PROTECTED_CASES}
    assert discovered == tested


@pytest.mark.parametrize("method,path,body", PROTECTED_CASES)
def test_protected_routes_reject_missing_and_invalid_auth(monkeypatch, method: str, path: str, body: dict[str, Any] | None) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", "secret-admin")
    monkeypatch.setenv("CRON_SECRET", "secret-cron")

    missing = asyncio.run(_call(method, path, json_body=body))
    assert missing.status_code == 401

    wrong_header = "X-Cron-Secret" if path.startswith("/tasks") else "X-Admin-Token"
    invalid = asyncio.run(_call(method, path, headers={wrong_header: "wrong"}, json_body=body))
    assert invalid.status_code == 401


@pytest.mark.parametrize("method,path,body", PROTECTED_CASES)
def test_protected_routes_fail_closed_503_when_secret_unconfigured(monkeypatch, method: str, path: str, body: dict[str, Any] | None) -> None:
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.delenv("CRON_SECRET", raising=False)

    res = asyncio.run(_call(method, path, headers={"X-Admin-Token": "any", "X-Cron-Secret": "any"}, json_body=body))
    assert res.status_code == 503
