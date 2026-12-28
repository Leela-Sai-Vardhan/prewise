from __future__ import annotations

import json
import os
import secrets

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

from api.calcom import process_calcom_event, verify_calcom_signature
from api.dashboard import DashboardService
from api.pipeline import LeadPipeline
from api.review import InvalidReviewState, LeadNotFound, ReviewService
from api.runtime import (
    DemoClock,
    get_clock,
    get_dashboard_service,
    get_pipeline,
    get_review_service,
    get_task_runner,
)
from api.schemas import (
    CalcomResult,
    ClaimRequest,
    ClockResult,
    FastForwardRequest,
    IngestRequest,
    LeadDetail,
    LeadRecord,
    OutcomeRequest,
    PipelineDecision,
    ReplyRequest,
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
    allow_credentials=False,
)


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


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "prewise-lead-automation", "status": "ok"}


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
    _: None = Depends(require_admin),
    service: DashboardService = Depends(get_dashboard_service),
) -> list[LeadRecord]:
    return service.list_leads()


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
        return service.resolve(lead_id, payload.reviewer, payload.outcome)
    except LeadNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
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
