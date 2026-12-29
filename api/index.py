from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from api.analytics import AnalyticsService
from api.calcom import process_calcom_event, verify_calcom_signature
from api.dashboard import DashboardService
from api.pipeline import LeadPipeline
from api.review import InvalidReviewState, LeadNotFound, RequalifyFailed, ReviewService
from api.runtime import (
    DemoClock,
    get_analytics_service,
    get_clock,
    get_dashboard_service,
    get_pipeline,
    get_review_service,
    get_task_runner,
)
from api.schemas import (
    AssignRequest,
    AuditPage,
    AutomationResponse,
    CalcomResult,
    ClaimRequest,
    ClockResult,
    CorrectionRequest,
    FastForwardRequest,
    IngestRequest,
    LeadDetail,
    LeadRecord,
    MetricsResponse,
    OutcomeRequest,
    PipelineDecision,
    ReplyRequest,
    RequalifyRequest,
    ReviewQueue,
    TickResult,
)
from api.tasks import TaskRunner

app = FastAPI(title="Prewise Lead Automation API", version="0.1.0")

_cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Admin-Token", "X-Cron-Secret"],
    expose_headers=["X-Total-Count"],
    allow_credentials=False,
)


@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.method == "GET" and response.status_code == 200:
        path = request.url.path
        if path in {"/styles.css", "/app.js"} or path.startswith(("/js/", "/data/")):
            response.headers.setdefault("Cache-Control", "public, max-age=300, stale-while-revalidate=600")
        elif path == "/":
            response.headers.setdefault("Cache-Control", "public, max-age=60, stale-while-revalidate=300")
    return response


class AdminCacheMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET" or not scope["path"].startswith("/admin/"):
            await self.app(scope, receive, send)
            return
        chunks: list[bytes] = []
        start: dict | None = None

        async def capture(message):
            nonlocal start
            if message["type"] == "http.response.start":
                start = message
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await self.app(scope, receive, capture)
        body = b"".join(chunks)
        status = start["status"] if start else 500
        headers = MutableHeaders(raw=list(start["headers"])) if start else MutableHeaders()
        if status == 200:
            etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
            headers["Cache-Control"] = "private, max-age=15, stale-while-revalidate=30"
            headers["ETag"] = etag
            if_none_match = next(
                (value.decode("latin-1") for key, value in scope.get("headers", []) if key == b"if-none-match"),
                "",
            )
            tags = {part.strip().removeprefix("W/") for part in if_none_match.split(",")}
            if "*" in tags or etag in tags:
                status = 304
                body = b""
                if "content-length" in headers:
                    del headers["content-length"]
        await send({"type": "http.response.start", "status": status, "headers": headers.raw})
        await send({"type": "http.response.body", "body": body})


app.add_middleware(AdminCacheMiddleware)


def _require_secret(provided: str | None, env_name: str) -> None:
    expected = os.getenv(env_name, "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail=f"{env_name} is not configured")
    if not provided or not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="invalid token")


def require_admin(x_admin_token: str | None = Header(default=None, alias="X-Admin-Token")) -> None:
    _require_secret(x_admin_token, "ADMIN_TOKEN")


def require_cron(x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret")) -> None:
    _require_secret(x_cron_secret, "CRON_SECRET")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhooks/leads", response_model=PipelineDecision)
def ingest_lead(payload: IngestRequest, pipeline: LeadPipeline = Depends(get_pipeline)) -> PipelineDecision:
    return pipeline.process(payload)


@app.post("/tasks/tick", response_model=TickResult)
def tasks_tick(
    _: None = Depends(require_cron),
    runner: TaskRunner = Depends(get_task_runner),
) -> TickResult:
    return runner.tick()


@app.post("/webhooks/calcom", response_model=CalcomResult)
async def calcom_webhook(
    request: Request,
    pipeline: LeadPipeline = Depends(get_pipeline),
) -> CalcomResult:
    secret = os.getenv("CALCOM_WEBHOOK_SECRET", "").strip()
    if not secret:
        raise HTTPException(status_code=503, detail="CALCOM_WEBHOOK_SECRET is not configured")
    raw_body = await request.body()
    signature = request.headers.get("x-cal-signature-256")
    if not verify_calcom_signature(raw_body, signature, secret):
        raise HTTPException(status_code=401, detail="invalid Cal.com signature")
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="invalid JSON payload") from exc
    try:
        return process_calcom_event(pipeline.repo, payload, now=pipeline.clock())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/leads", response_model=list[LeadRecord])
def list_leads(
    response: Response,
    q: str | None = Query(default=None, max_length=200),
    classification: str | None = Query(default=None),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    confidence_min: float | None = Query(default=None, ge=0, le=1),
    confidence_max: float | None = Query(default=None, ge=0, le=1),
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    sort: str = Query(default="updated_at"),
    order: str = Query(default="desc"),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: None = Depends(require_admin),
    service: DashboardService = Depends(get_dashboard_service),
) -> list[LeadRecord]:
    try:
        leads, total = service.query_leads(
            q=q,
            classification=classification,
            source=source,
            status=status,
            confidence_min=confidence_min,
            confidence_max=confidence_max,
            date_from=date_from,
            date_to=date_to,
            sort=sort,
            order=order,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    response.headers["X-Total-Count"] = str(total)
    return leads


@app.get("/admin/audit", response_model=AuditPage)
def audit_log(
    lead_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    model: str | None = Query(default=None),
    prompt_version: str | None = Query(default=None),
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: None = Depends(require_admin),
    service: DashboardService = Depends(get_dashboard_service),
) -> AuditPage:
    try:
        return service.audit_page(
            lead_id=lead_id,
            action=action,
            model=model,
            prompt_version=prompt_version,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/metrics", response_model=MetricsResponse)
def metrics(
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    _: None = Depends(require_admin),
    service: AnalyticsService = Depends(get_analytics_service),
) -> MetricsResponse:
    try:
        return service.metrics(date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/automation", response_model=AutomationResponse)
def automation(
    date_from: datetime | None = Query(default=None, alias="from"),
    date_to: datetime | None = Query(default=None, alias="to"),
    _: None = Depends(require_admin),
    service: AnalyticsService = Depends(get_analytics_service),
) -> AutomationResponse:
    try:
        return service.automation(date_from, date_to)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/admin/leads/{lead_id}", response_model=LeadDetail)
def lead_detail(
    lead_id: str,
    _: None = Depends(require_admin),
    service: DashboardService = Depends(get_dashboard_service),
) -> LeadDetail:
    try:
        return service.get_detail(lead_id)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/admin/leads/{lead_id}/reply", response_model=PipelineDecision)
def reply_to_lead(
    lead_id: str,
    payload: ReplyRequest,
    _: None = Depends(require_admin),
    service: DashboardService = Depends(get_dashboard_service),
) -> PipelineDecision:
    try:
        return service.reply(lead_id, payload)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/admin/review", response_model=list[LeadRecord])
def list_review(
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> list[LeadRecord]:
    return service.list_review()


@app.get("/admin/review/queue", response_model=ReviewQueue)
def review_queue(
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> ReviewQueue:
    return service.queue()


@app.post("/admin/leads/{lead_id}/claim", response_model=LeadRecord)
def claim_lead(
    lead_id: str,
    payload: ClaimRequest,
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> LeadRecord:
    try:
        return service.claim(lead_id, payload.reviewer)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidReviewState, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/leads/{lead_id}/outcome", response_model=LeadRecord)
def resolve_lead(
    lead_id: str,
    payload: OutcomeRequest,
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> LeadRecord:
    try:
        return service.resolve(lead_id, payload.reviewer, payload.outcome, payload.reason)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidReviewState, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/leads/{lead_id}/assign", response_model=LeadRecord)
def assign_lead(
    lead_id: str,
    payload: AssignRequest,
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> LeadRecord:
    try:
        return service.assign(lead_id, payload.reviewer, payload.assignee)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidReviewState, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/leads/{lead_id}/correct", response_model=LeadRecord)
def correct_lead(
    lead_id: str,
    payload: CorrectionRequest,
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> LeadRecord:
    try:
        return service.correct(lead_id, payload)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (InvalidReviewState, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/leads/{lead_id}/requalify", response_model=LeadRecord)
def requalify_lead(
    lead_id: str,
    payload: RequalifyRequest,
    _: None = Depends(require_admin),
    service: ReviewService = Depends(get_review_service),
) -> LeadRecord:
    try:
        return service.requalify(lead_id, payload.reviewer)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RequalifyFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (InvalidReviewState, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/admin/tick", response_model=TickResult)
def admin_tick(
    _: None = Depends(require_admin),
    runner: TaskRunner = Depends(get_task_runner),
) -> TickResult:
    return runner.tick()


@app.post("/admin/clock/fast-forward", response_model=ClockResult)
def fast_forward_clock(
    payload: FastForwardRequest,
    _: None = Depends(require_admin),
    clock: DemoClock = Depends(get_clock),
) -> ClockResult:
    now = clock.advance(payload.hours)
    return ClockResult(now=now, offset_hours=clock.offset_hours)


_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
if _WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_WEB_DIR), html=True), name="web")
