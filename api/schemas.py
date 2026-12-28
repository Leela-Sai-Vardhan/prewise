from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Source(str, Enum):
    INSTAGRAM = "instagram"
    WEBSITE = "website"
    EMAIL = "email"


class EventType(str, Enum):
    INSTAGRAM_DM = "instagram_dm"
    INSTAGRAM_COMMENT = "instagram_comment"
    INSTAGRAM_LEAD_FORM = "instagram_lead_form"
    WEBSITE_FORM = "website_form"
    EMAIL_REPLY = "email_reply"


class LeadStatus(str, Enum):
    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    HANDED_OVER = "Handed Over"
    NURTURE = "Nurture"
    OPTED_OUT = "Opted-out"
    CLOSED = "Closed"


class ScoreLabel(str, Enum):
    HOT = "Hot"
    WARM = "Warm"
    COLD = "Cold"


class Route(str, Enum):
    CLARIFY = "clarify"
    BOOK = "book"
    FOLLOW_UP = "follow_up"
    NURTURE = "nurture"
    PARK = "park"
    HUMAN = "human"
    OPT_OUT = "opt_out"
    NONE = "none"


class ServiceFit(str, Enum):
    IN_SCOPE = "in_scope"
    OUT_OF_SCOPE = "out_of_scope"
    UNCLEAR = "unclear"


class BudgetLevel(str, Enum):
    ADEQUATE = "adequate"
    VAGUE = "vague"
    INADEQUATE = "inadequate"
    UNKNOWN = "unknown"


class Timeline(str, Enum):
    WITHIN_1_MONTH = "within_1_month"
    ONE_TO_3_MONTHS = "1_3_months"
    LATER = "later"
    UNKNOWN = "unknown"


class DecisionMaker(str, Enum):
    YES = "yes"
    INFLUENCE = "influence"
    NO = "no"
    UNKNOWN = "unknown"


class SensitiveFlag(str, Enum):
    COMPLAINT = "complaint"
    LEGAL = "legal"
    ABUSE = "abuse"
    WANTS_HUMAN = "wants_human"


class EvidenceField(str, Enum):
    SERVICE_FIT = "service_fit"
    BUDGET = "budget"
    TIMELINE = "timeline"
    DECISION_MAKER = "decision_maker"
    COMPANY_LOCATION = "company_location"
    SPAM = "spam"
    STUDENT = "student"
    SENSITIVE = "sensitive"


class EvidenceItem(BaseModel):
    field: EvidenceField
    quote: str = Field(min_length=1)


class Extraction(BaseModel):
    service_fit: ServiceFit = ServiceFit.UNCLEAR
    need_summary: str | None = None
    budget: BudgetLevel = BudgetLevel.UNKNOWN
    timeline: Timeline = Timeline.UNKNOWN
    decision_maker: DecisionMaker = DecisionMaker.UNKNOWN
    company: str | None = None
    location: str | None = None
    spam: bool = False
    student: bool = False
    sensitive_flags: list[SensitiveFlag] = Field(default_factory=list)
    language: str | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)


class Identity(BaseModel):
    type: Literal["email", "phone", "instagram"]
    value: str


class IngestRequest(BaseModel):
    source: Source
    event_type: EventType | None = None
    source_event_id: str | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    ig_handle: str | None = None
    message: str = Field(min_length=1, max_length=10000)
    raw: dict[str, Any] = Field(default_factory=dict)


class NormalizedLead(BaseModel):
    source: Source
    event_type: EventType
    source_event_id: str | None = None
    idempotency_key: str
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    ig_handle: str | None = None
    message: str
    raw: dict[str, Any] = Field(default_factory=dict)


class GuardResult(BaseModel):
    opt_out: bool = False
    sensitive_reasons: list[str] = Field(default_factory=list)
    injection_phrases: list[str] = Field(default_factory=list)

    @property
    def sensitive(self) -> bool:
        return bool(self.sensitive_reasons)


class ScoreResult(BaseModel):
    label: ScoreLabel
    points: int
    reason: str
    confidence: float
    signals: list[dict[str, Any]] = Field(default_factory=list)
    disqualified: bool = False
    disqualified_reasons: list[str] = Field(default_factory=list)
    needs_human_review: bool = False


class LeadRecord(BaseModel):
    model_config = {"use_enum_values": False}

    id: str
    source: Source
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    ig_handle: str | None = None
    extracted: dict[str, Any] = Field(default_factory=dict)
    score: ScoreLabel | None = None
    points: int | None = None
    reason: str | None = None
    confidence: float | None = None
    signals: list[dict[str, Any]] = Field(default_factory=list)
    status: LeadStatus = LeadStatus.NEW
    owner: str = "system"
    message_count: int = Field(default=0, ge=0, le=4)
    questions_asked: int = Field(default=0, ge=0, le=2)
    opted_out: bool = False
    last_outbound_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class PipelineDecision(BaseModel):
    lead_id: str | None = None
    event_id: str | None = None
    action: str
    duplicate_event: bool = False
    duplicate_lead: bool = False
    route: Route
    status: LeadStatus | None = None
    score: ScoreResult | None = None
    clarifying_questions: list[str] = Field(default_factory=list)
    guard: GuardResult = Field(default_factory=GuardResult)
    sensitive_flags: list[SensitiveFlag] = Field(default_factory=list)
    error: str | None = None


class HumanOutcome(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NO_RESPONSE = "no_response"
    RESOLVED = "resolved"


class ClaimRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)


class OutcomeRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)
    outcome: HumanOutcome
    reason: str | None = Field(default=None, max_length=500)


class AssignRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)
    assignee: str = Field(min_length=1, max_length=100)


class CorrectionRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)
    score: ScoreLabel | None = None
    points: int | None = Field(default=None, ge=0, le=100)
    reason: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=500)


class RequalifyRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)


class TickResult(BaseModel):
    replies_parsed: int = 0
    replies_processed: int = 0
    duplicate_replies: int = 0
    reply_errors: int = 0
    clarification_timeouts: int = 0
    handovers: int = 0
    closed: int = 0


class CalcomResult(BaseModel):
    status: str
    action: str
    lead_id: str | None = None
    booking_uid: str | None = None
    trigger_event: str | None = None
    error: str | None = None


class MessageView(BaseModel):
    id: str
    lead_id: str
    direction: str
    channel: str
    body: str
    send_key: str | None = None
    status: str
    created_at: datetime
    provider_id: str | None = None
    error: str | None = None


class ActivityView(BaseModel):
    lead_id: str
    type: str
    actor: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AuditView(BaseModel):
    lead_id: str | None = None
    event_id: str | None = None
    input_masked: str
    model_output: dict[str, Any] | None = None
    decision: dict[str, Any] | None = None
    action: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    latency_ms: int | None = None
    created_at: datetime
    input_tokens: int | None = None
    output_tokens: int | None = None


class LeadDetail(BaseModel):
    lead: LeadRecord
    messages: list[MessageView] = Field(default_factory=list)
    activities: list[ActivityView] = Field(default_factory=list)
    audit: list[AuditView] = Field(default_factory=list)


class ReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    source_event_id: str | None = Field(default=None, max_length=200)


class FastForwardRequest(BaseModel):
    hours: float = Field(default=24, gt=0, le=168)


class ClockResult(BaseModel):
    now: datetime
    offset_hours: float


class AuditPage(BaseModel):
    items: list[AuditView] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class ReviewQueueItem(BaseModel):
    lead: LeadRecord
    categories: list[str] = Field(default_factory=list)
    primary_category: str
    summary: str
    last_message: str | None = None
    awaiting_since: datetime


class ReviewCategoryCount(BaseModel):
    key: str
    label: str
    count: int


class ReviewQueue(BaseModel):
    items: list[ReviewQueueItem] = Field(default_factory=list)
    total: int = 0
    categories: list[ReviewCategoryCount] = Field(default_factory=list)


class MetricKpi(BaseModel):
    key: str
    label: str
    value: float | int | None = None
    display: str
    unit: str | None = None
    formula: str
    description: str = ""


class DistributionItem(BaseModel):
    key: str
    label: str
    count: int
    extra: dict[str, Any] = Field(default_factory=dict)


class FunnelStage(BaseModel):
    key: str
    label: str
    count: int
    rate: float | None = None


class TimeBucket(BaseModel):
    bucket: datetime
    label: str
    leads: int = 0
    hot: int = 0
    warm: int = 0
    cold: int = 0
    inbound_messages: int = 0
    outbound_messages: int = 0


class DateRange(BaseModel):
    start: datetime
    end: datetime
    granularity: Literal["hour", "day"]
    timezone: str = "UTC"


class LatencyStats(BaseModel):
    count: int = 0
    mean_ms: float | None = None
    p50_ms: float | None = None
    p95_ms: float | None = None
    max_ms: float | None = None


class AiUsage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    input_usd_per_mtok: float = 0.1
    output_usd_per_mtok: float = 0.4


class MetricsOverview(BaseModel):
    kpis: list[MetricKpi] = Field(default_factory=list)
    trend: list[TimeBucket] = Field(default_factory=list)
    score_distribution: list[DistributionItem] = Field(default_factory=list)
    source_distribution: list[DistributionItem] = Field(default_factory=list)
    funnel: list[FunnelStage] = Field(default_factory=list)
    recent_activity: list[ActivityView] = Field(default_factory=list)
    recent_executions: list[AuditView] = Field(default_factory=list)
    review_alerts: list[ReviewQueueItem] = Field(default_factory=list)


class MetricsAnalytics(BaseModel):
    kpis: list[MetricKpi] = Field(default_factory=list)
    trend: list[TimeBucket] = Field(default_factory=list)
    score_distribution: list[DistributionItem] = Field(default_factory=list)
    source_distribution: list[DistributionItem] = Field(default_factory=list)
    status_distribution: list[DistributionItem] = Field(default_factory=list)
    routing_distribution: list[DistributionItem] = Field(default_factory=list)
    channel_distribution: list[DistributionItem] = Field(default_factory=list)
    funnel: list[FunnelStage] = Field(default_factory=list)
    latency: LatencyStats = Field(default_factory=LatencyStats)
    usage: AiUsage = Field(default_factory=AiUsage)


class MetricsResponse(BaseModel):
    range: DateRange
    generated_at: datetime
    overview: MetricsOverview
    analytics: MetricsAnalytics


class AutomationCounts(BaseModel):
    webhook_events_total: int = 0
    webhook_events_processed: int = 0
    webhook_events_failed: int = 0
    messages_inbound: int = 0
    messages_outbound: int = 0
    messages_failed: int = 0
    audit_entries: int = 0
    ai_calls: int = 0
    errors_pending: int = 0


class AutomationStage(BaseModel):
    key: str
    label: str
    status: Literal["ok", "attention", "idle", "unconfigured"]
    summary: str
    count: int = 0
    errors: int = 0


class CapabilityFlags(BaseModel):
    email_delivery_configured: bool
    calcom_configured: bool
    manual_retry_supported: bool = False
    note: str


class ErrorQueueItem(BaseModel):
    stage: str
    payload: dict[str, Any] = Field(default_factory=dict)
    attempts: int
    last_error: str
    next_retry_at: datetime
    state: str
    created_at: datetime


class AutomationResponse(BaseModel):
    range: DateRange
    generated_at: datetime
    capabilities: CapabilityFlags
    counts: AutomationCounts
    stages: list[AutomationStage] = Field(default_factory=list)
    error_queue: list[ErrorQueueItem] = Field(default_factory=list)
    message_status: list[DistributionItem] = Field(default_factory=list)
    status_distribution: list[DistributionItem] = Field(default_factory=list)
    recent_executions: list[AuditView] = Field(default_factory=list)
