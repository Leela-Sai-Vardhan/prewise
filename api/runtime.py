from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from fastapi import HTTPException

from api.analytics import AnalyticsService
from api.dashboard import DashboardService
from api.gemini import GeminiExtractor
from api.mail import SmtpMailSender, parse_allowlist
from api.pipeline import LeadPipeline
from api.replies import ImapReplyPoller
from api.repository import InMemoryRepository, Repository
from api.review import ReviewService
from api.supabase_repository import SupabaseRepository
from api.tasks import TaskRunner


class DemoClock:
    def __init__(self) -> None:
        self._offset = timedelta(0)

    def __call__(self) -> datetime:
        return datetime.now(timezone.utc) + self._offset

    def advance(self, hours: float) -> datetime:
        self._offset += timedelta(hours=hours)
        return self()

    @property
    def offset_hours(self) -> float:
        return round(self._offset.total_seconds() / 3600, 4)


@lru_cache(maxsize=1)
def get_clock() -> DemoClock:
    return DemoClock()


@lru_cache(maxsize=1)
def get_repository() -> Repository:
    url = os.getenv("SUPABASE_URL", "").strip()
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if url and key:
        return SupabaseRepository(url=url, service_role_key=key)
    return InMemoryRepository()


@lru_cache(maxsize=1)
def get_pipeline() -> LeadPipeline:
    try:
        extractor = GeminiExtractor.from_env()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured") from exc
    try:
        mail_sender = SmtpMailSender.from_env()
    except ValueError:
        mail_sender = None
    return LeadPipeline(
        repo=get_repository(),
        extractor=extractor,
        clock=get_clock(),
        mail_sender=mail_sender,
        email_allowlist=parse_allowlist(os.getenv("EMAIL_ALLOWLIST")),
    )


@lru_cache(maxsize=1)
def get_task_runner() -> TaskRunner:
    pipeline = get_pipeline()
    return TaskRunner(
        repo=pipeline.repo,
        pipeline=pipeline,
        reply_poller=ImapReplyPoller.from_env(),
        clock=get_clock(),
    )


@lru_cache(maxsize=1)
def get_review_service() -> ReviewService:
    pipeline = get_pipeline()
    return ReviewService(repo=pipeline.repo, clock=get_clock(), extractor=pipeline.extractor)


@lru_cache(maxsize=1)
def get_dashboard_service() -> DashboardService:
    pipeline = get_pipeline()
    return DashboardService(repo=pipeline.repo, pipeline=pipeline)


@lru_cache(maxsize=1)
def get_analytics_service() -> AnalyticsService:
    pipeline = get_pipeline()
    return AnalyticsService(repo=pipeline.repo, clock=get_clock())
