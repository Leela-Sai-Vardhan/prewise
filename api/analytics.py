from __future__ import annotations

import os
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from api.repository import AuditEntry, ErrorRecord, MessageRecord, Repository
from api.review import build_review_queue, build_review_queue_from
from api.schemas import (
    ActivityView,
    AiUsage,
    AuditView,
    AutomationCounts,
    AutomationResponse,
    AutomationStage,
    CapabilityFlags,
    DateRange,
    DistributionItem,
    ErrorQueueItem,
    FunnelStage,
    LatencyStats,
    LeadRecord,
    LeadStatus,
    MetricKpi,
    MetricsAnalytics,
    MetricsOverview,
    MetricsResponse,
    ScoreLabel,
    TimeBucket,
    utcnow,
)

INPUT_USD_PER_MTOK = 0.1
OUTPUT_USD_PER_MTOK = 0.4
MAX_RANGE = timedelta(days=366)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

ROUTING_ACTIONS: tuple[tuple[str, str], ...] = (
    ("ask_clarifying_questions", "Clarify"),
    ("start_booking", "Booking"),
    ("send_follow_up", "Follow-up"),
    ("send_nurture", "Nurture"),
    ("park", "Park"),
    ("handover_sensitive", "Handover · sensitive"),
    ("handover_low_confidence", "Handover · low confidence"),
    ("handover_extraction_failed", "Handover · AI failure"),
    ("handover_message_limit", "Handover · message cap"),
    ("handover_clarification_timeout", "Handover · clarification timeout"),
    ("identity_conflict", "Handover · identity conflict"),
    ("opted_out", "Opted out"),
)
REPLY_ERROR_STAGES = {"imap_poll", "reply_parse", "reply_process"}


def aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def resolve_range(
    date_from: datetime | None, date_to: datetime | None, now: datetime
) -> tuple[datetime, datetime, str]:
    end = aware(date_to) if date_to is not None else aware(now)
    start = aware(date_from) if date_from is not None else end - timedelta(days=7)
    if start >= end:
        raise ValueError("from must be before to")
    if end - start > MAX_RANGE:
        raise ValueError("date range must not exceed 366 days")
    granularity = "hour" if end - start <= timedelta(hours=48) else "day"
    return start, end, granularity


def _rate(numerator: int | float, denominator: int | float) -> float | None:
    return round(float(numerator) / float(denominator), 4) if denominator else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (len(ordered) - 1) * fraction
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (rank - low), 2)


def _fmt_int(value: int) -> str:
    return f"{value:,}"


def _fmt_pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def _fmt_ms(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1000:
        return f"{value / 1000:.2f} s"
    return f"{value:.0f} ms"


def _fmt_seconds(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 3600:
        return f"{value / 3600:.1f} h"
    if value >= 60:
        return f"{value / 60:.1f} min"
    return f"{value:.1f} s"


def _bucket_start(value: datetime, granularity: str) -> datetime:
    utc = aware(value).astimezone(timezone.utc)
    if granularity == "hour":
        return utc.replace(minute=0, second=0, microsecond=0)
    return utc.replace(hour=0, minute=0, second=0, microsecond=0)


def _bucket_label(value: datetime, granularity: str) -> str:
    utc = value.astimezone(timezone.utc)
    if granularity == "hour":
        return f"{MONTHS[utc.month - 1]} {utc.day} {utc.hour:02d}:00"
    return f"{MONTHS[utc.month - 1]} {utc.day:02d}"


def _build_buckets(start: datetime, end: datetime, granularity: str) -> list[TimeBucket]:
    cursor = _bucket_start(start, granularity)
    last = _bucket_start(end, granularity)
    step = timedelta(hours=1) if granularity == "hour" else timedelta(days=1)
    buckets: list[TimeBucket] = []
    while cursor <= last:
        buckets.append(TimeBucket(bucket=cursor, label=_bucket_label(cursor, granularity)))
        cursor += step
    return buckets


def _kpi(
    key: str,
    label: str,
    value: float | int | None,
    display: str,
    unit: str | None,
    formula: str,
) -> MetricKpi:
    return MetricKpi(key=key, label=label, value=value, display=display, unit=unit, formula=formula)


def _stage_status(*, errors: int = 0, count: int = 0) -> str:
    if errors:
        return "attention"
    return "ok" if count else "idle"


def _delivery_flags() -> tuple[bool, bool]:
    email_configured = bool(
        os.getenv("GMAIL_ADDRESS", "").strip()
        and os.getenv("GMAIL_APP_PASSWORD", "").strip()
        and os.getenv("EMAIL_ALLOWLIST", "").strip()
    )
    calcom_configured = bool(
        os.getenv("CALCOM_EVENT_URL", "").strip() and os.getenv("CALCOM_WEBHOOK_SECRET", "").strip()
    )
    return email_configured, calcom_configured


class AnalyticsService:
    def __init__(self, *, repo: Repository, clock: Callable[[], datetime] = utcnow) -> None:
        self.repo = repo
        self.clock = clock

    def metrics(self, date_from: datetime | None = None, date_to: datetime | None = None) -> MetricsResponse:
        now = self.clock()
        start, end, granularity = resolve_range(date_from, date_to, now)

        def in_range(value: datetime) -> bool:
            return start <= aware(value) <= end

        snapshot = self.repo.dashboard_snapshot("metrics", start, end)
        if snapshot is not None:
            leads_in_range = snapshot["leads"]
            messages = snapshot["messages"]
            messages_in_range = [message for message in messages if in_range(message.created_at)]
            activities_in_range = snapshot["activities"]
            audit_in_range = snapshot["audit"]
        else:
            leads = self.repo.list_leads()
            messages = self.repo.list_all_messages()
            activities = self.repo.list_all_activities()
            audit = self.repo.list_audit()
            leads_in_range = [lead for lead in leads if in_range(lead.created_at)]
            messages_in_range = [message for message in messages if in_range(message.created_at)]
            activities_in_range = [activity for activity in activities if in_range(activity.created_at)]
            audit_in_range = [entry for entry in audit if in_range(entry.created_at)]

        total = len(leads_in_range)
        scored = [lead for lead in leads_in_range if lead.score is not None]
        hot = sum(1 for lead in leads_in_range if lead.score == ScoreLabel.HOT)
        warm = sum(1 for lead in leads_in_range if lead.score == ScoreLabel.WARM)
        cold = sum(1 for lead in leads_in_range if lead.score == ScoreLabel.COLD)
        unscored = total - len(scored)
        handed_over = sum(1 for lead in leads_in_range if lead.status == LeadStatus.HANDED_OVER)
        opted_out = sum(
            1 for lead in leads_in_range if lead.opted_out or lead.status == LeadStatus.OPTED_OUT
        )
        inbound = [message for message in messages_in_range if message.direction == "in"]
        outbound = [message for message in messages_in_range if message.direction == "out"]
        outbound_leads_in_range = {message.lead_id for message in outbound}

        messages_by_lead: dict[str, list[MessageRecord]] = defaultdict(list)
        for message in messages:
            messages_by_lead[message.lead_id].append(message)

        outbound_lead_ids: list[str] = []
        replied_lead_ids: list[str] = []
        first_response_seconds: list[float] = []
        for lead in leads_in_range:
            lead_messages = messages_by_lead.get(lead.id, [])
            outs = sorted(
                (message for message in lead_messages if message.direction == "out"),
                key=lambda message: aware(message.created_at),
            )
            if not outs:
                continue
            outbound_lead_ids.append(lead.id)
            first_out = aware(outs[0].created_at)
            first_response_seconds.append(max(0.0, (first_out - aware(lead.created_at)).total_seconds()))
            if any(
                message.direction == "in" and aware(message.created_at) > first_out
                for message in lead_messages
            ):
                replied_lead_ids.append(lead.id)

        latencies = [float(entry.latency_ms) for entry in audit_in_range if entry.latency_ms is not None]
        avg_latency_ms = _mean(latencies)
        ai_calls = [
            entry
            for entry in audit_in_range
            if entry.latency_ms is not None or (entry.model is not None and entry.model_output is not None)
        ]
        input_tokens = sum(entry.input_tokens or 0 for entry in audit_in_range)
        output_tokens = sum(entry.output_tokens or 0 for entry in audit_in_range)
        estimated_cost = round(
            input_tokens / 1_000_000 * INPUT_USD_PER_MTOK + output_tokens / 1_000_000 * OUTPUT_USD_PER_MTOK,
            6,
        )

        qualification_rate = _rate(len(scored), total)
        hot_lead_rate = _rate(hot, len(scored))
        handover_rate = _rate(handed_over, total)
        automation_rate = _rate(len(outbound_lead_ids), total)
        reply_rate = _rate(len(replied_lead_ids), len(outbound_lead_ids))
        opt_out_rate = _rate(opted_out, total)
        avg_first_response = _mean(first_response_seconds)
        outbound_in_range_leads = outbound_leads_in_range
        avg_messages_per_lead = _rate(len(outbound), len(outbound_in_range_leads))
        confidences = [lead.confidence for lead in scored if lead.confidence is not None]
        avg_confidence = _mean(confidences)

        trend = _build_buckets(start, end, granularity)
        bucket_map = {bucket.bucket: bucket for bucket in trend}

        def add_to_bucket(timestamp: datetime, **deltas: int) -> None:
            bucket = bucket_map.get(_bucket_start(timestamp, granularity))
            if bucket is None:
                return
            for attr, increment in deltas.items():
                setattr(bucket, attr, getattr(bucket, attr) + increment)

        for lead in leads_in_range:
            deltas: dict[str, int] = {"leads": 1}
            if lead.score == ScoreLabel.HOT:
                deltas["hot"] = 1
            elif lead.score == ScoreLabel.WARM:
                deltas["warm"] = 1
            elif lead.score == ScoreLabel.COLD:
                deltas["cold"] = 1
            add_to_bucket(lead.created_at, **deltas)
        for message in messages_in_range:
            if message.direction == "in":
                add_to_bucket(message.created_at, inbound_messages=1)
            elif message.direction == "out":
                add_to_bucket(message.created_at, outbound_messages=1)

        score_distribution = [
            DistributionItem(key="hot", label="Hot", count=hot),
            DistributionItem(key="warm", label="Warm", count=warm),
            DistributionItem(key="cold", label="Cold", count=cold),
            DistributionItem(key="unscored", label="Unscored", count=unscored),
        ]
        source_distribution = _source_distribution(leads_in_range)
        status_distribution = _status_distribution(leads_in_range)

        activity_counts = Counter(activity.type for activity in activities_in_range)
        routing_distribution = [
            DistributionItem(key=key, label=label, count=activity_counts.get(key, 0))
            for key, label in ROUTING_ACTIONS
            if activity_counts.get(key, 0) > 0
        ]
        channel_counts = Counter((message.direction, message.channel) for message in messages_in_range)
        channel_distribution = [
            DistributionItem(
                key=f"{channel}:{direction}",
                label=f"{channel.capitalize()} {'inbound' if direction == 'in' else 'outbound'}",
                count=count,
                extra={"channel": channel, "direction": direction},
            )
            for (direction, channel), count in sorted(channel_counts.items(), key=lambda item: (-item[1], item[0]))
        ]
        funnel = _funnel(
            total=total,
            scored=len(scored),
            contacted=len(outbound_lead_ids),
            replied=len(replied_lead_ids),
            handed_over=handed_over,
            closed=sum(1 for lead in leads_in_range if lead.status == LeadStatus.CLOSED),
        )

        overview_kpis = [
            _kpi("total_leads", "Total Leads", total, _fmt_int(total), "leads", "Leads created in the selected date range."),
            _kpi("hot_leads", "Hot Leads", hot, _fmt_int(hot), "leads", "Leads created in range scored Hot."),
            _kpi("warm_leads", "Warm Leads", warm, _fmt_int(warm), "leads", "Leads created in range scored Warm."),
            _kpi("cold_leads", "Cold Leads", cold, _fmt_int(cold), "leads", "Leads created in range scored Cold."),
            _kpi(
                "human_review_leads",
                "Human Review",
                handed_over,
                _fmt_int(handed_over),
                "leads",
                "Leads created in range currently in Handed Over status.",
            ),
            _kpi(
                "automated_messages",
                "Automated Messages",
                len(outbound),
                _fmt_int(len(outbound)),
                "messages",
                "Outbound messages (simulated, sent or failed) created in range.",
            ),
            _kpi(
                "reply_rate",
                "Reply Rate",
                reply_rate,
                _fmt_pct(reply_rate),
                "percent",
                "Leads created in range with an outbound message and a later inbound reply ÷ leads created in range with any outbound.",
            ),
            _kpi(
                "avg_ai_latency_ms",
                "Avg AI Latency",
                avg_latency_ms,
                _fmt_ms(avg_latency_ms),
                "milliseconds",
                "Mean latency_ms of AI audit entries created in range.",
            ),
        ]
        analytics_kpis = [
            _kpi(
                "qualification_rate",
                "Qualification Rate",
                qualification_rate,
                _fmt_pct(qualification_rate),
                "percent",
                "Scored leads ÷ leads created in range.",
            ),
            _kpi(
                "hot_lead_rate",
                "Hot Share of Scored",
                hot_lead_rate,
                _fmt_pct(hot_lead_rate),
                "percent",
                "Hot leads ÷ scored leads created in range.",
            ),
            _kpi(
                "handover_rate",
                "Handover Rate",
                handover_rate,
                _fmt_pct(handover_rate),
                "percent",
                "Leads in Handed Over ÷ leads created in range.",
            ),
            _kpi(
                "automation_coverage",
                "Automation Coverage",
                automation_rate,
                _fmt_pct(automation_rate),
                "percent",
                "Leads created in range with at least one outbound message ÷ leads created in range.",
            ),
            _kpi(
                "reply_rate",
                "Reply Rate",
                reply_rate,
                _fmt_pct(reply_rate),
                "percent",
                "Leads with an outbound message and a later inbound reply ÷ leads with any outbound.",
            ),
            _kpi(
                "opt_out_rate",
                "Opt-out Rate",
                opt_out_rate,
                _fmt_pct(opt_out_rate),
                "percent",
                "Leads opted out (flag or status) ÷ leads created in range.",
            ),
            _kpi(
                "avg_first_response_seconds",
                "Avg First Response",
                avg_first_response,
                _fmt_seconds(avg_first_response),
                "seconds",
                "Mean time from lead creation to first outbound message for leads created in range.",
            ),
            _kpi(
                "avg_messages_per_lead",
                "Avg Messages / Lead",
                avg_messages_per_lead,
                "—" if avg_messages_per_lead is None else f"{avg_messages_per_lead:.2f}",
                "messages",
                "Outbound messages in range ÷ leads with at least one outbound message in range.",
            ),
            _kpi(
                "avg_ai_latency_ms",
                "Avg AI Latency",
                avg_latency_ms,
                _fmt_ms(avg_latency_ms),
                "milliseconds",
                "Mean latency_ms of AI audit entries created in range.",
            ),
            _kpi(
                "avg_confidence",
                "Avg Confidence",
                avg_confidence,
                "—" if avg_confidence is None else f"{avg_confidence:.2f}",
                "score",
                "Mean scoring confidence across scored leads created in range.",
            ),
        ]

        recent_activity = [
            ActivityView.model_validate(asdict(activity))
            for activity in sorted(activities_in_range, key=lambda item: aware(item.created_at), reverse=True)[:10]
        ]
        recent_executions = self._audit_views(
            sorted(audit_in_range, key=lambda item: aware(item.created_at), reverse=True)[:8]
        )
        if snapshot is not None:
            review_activities: dict[str, list[Any]] = defaultdict(list)
            for activity in snapshot["review_activities"]:
                review_activities[activity.lead_id].append(activity)
            review_messages = {
                row["lead_id"]: row["body"]
                for row in snapshot["review_messages"]
                if row.get("body") is not None
            }
            review_alerts = build_review_queue_from(
                snapshot["review_leads"], review_activities, review_messages
            ).items[:5]
        else:
            review_alerts = build_review_queue(self.repo).items[:5]

        return MetricsResponse(
            range=DateRange(start=start, end=end, granularity=granularity),
            generated_at=now,
            overview=MetricsOverview(
                kpis=overview_kpis,
                trend=trend,
                score_distribution=score_distribution,
                source_distribution=source_distribution,
                funnel=funnel,
                recent_activity=recent_activity,
                recent_executions=recent_executions,
                review_alerts=review_alerts,
            ),
            analytics=MetricsAnalytics(
                kpis=analytics_kpis,
                trend=trend,
                score_distribution=score_distribution,
                source_distribution=source_distribution,
                status_distribution=status_distribution,
                routing_distribution=routing_distribution,
                channel_distribution=channel_distribution,
                funnel=funnel,
                latency=LatencyStats(
                    count=len(latencies),
                    mean_ms=avg_latency_ms,
                    p50_ms=_percentile(latencies, 0.5),
                    p95_ms=_percentile(latencies, 0.95),
                    max_ms=round(max(latencies), 2) if latencies else None,
                ),
                usage=AiUsage(
                    calls=len(ai_calls),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    estimated_cost_usd=estimated_cost,
                    input_usd_per_mtok=INPUT_USD_PER_MTOK,
                    output_usd_per_mtok=OUTPUT_USD_PER_MTOK,
                ),
            ),
        )

    def automation(self, date_from: datetime | None = None, date_to: datetime | None = None) -> AutomationResponse:
        now = self.clock()
        start, end, granularity = resolve_range(date_from, date_to, now)
        snapshot = self.repo.dashboard_snapshot("automation", start, end)
        if snapshot is not None:
            return self._automation_from_snapshot(
                snapshot, now=now, start=start, end=end, granularity=granularity
            )

        leads = self.repo.list_leads()
        messages = self.repo.list_all_messages()
        activities = self.repo.list_all_activities()
        audit = self.repo.list_audit()
        errors = self.repo.list_errors()
        events = self.repo.list_events()

        def in_range(value: datetime) -> bool:
            return start <= aware(value) <= end

        leads_in_range = [lead for lead in leads if in_range(lead.created_at)]
        messages_in_range = [message for message in messages if in_range(message.created_at)]
        activities_in_range = [activity for activity in activities if in_range(activity.created_at)]
        audit_in_range = [entry for entry in audit if in_range(entry.created_at)]
        errors_in_range = [error for error in errors if in_range(error.created_at)]
        events_in_range = [event for event in events if in_range(event.created_at)]

        inbound = [message for message in messages_in_range if message.direction == "in"]
        outbound = [message for message in messages_in_range if message.direction == "out"]
        failed_messages = [message for message in outbound if message.status == "failed"]

        def stage_errors(stages: set[str]) -> list[ErrorRecord]:
            return [error for error in errors_in_range if error.stage in stages]

        events_processed = sum(1 for event in events_in_range if event.state == "processed")
        events_failed = sum(1 for event in events_in_range if event.state == "failed")
        ai_calls = [entry for entry in audit_in_range if entry.latency_ms is not None]

        scored_count = sum(1 for lead in leads_in_range if lead.score is not None)
        route_labels = {key for key, _ in ROUTING_ACTIONS}
        routing_count = sum(1 for activity in activities_in_range if activity.type in route_labels)
        booking_activities = sum(
            1
            for activity in activities_in_range
            if activity.type in {"calcom_booked", "calcom_rescheduled", "calcom_cancelled"}
        )
        timeout_activities = sum(1 for activity in activities_in_range if activity.type == "clarification_timeout")
        pending_review = sum(1 for lead in leads if lead.status == LeadStatus.HANDED_OVER)

        email_configured, calcom_configured = _delivery_flags()

        extraction_errors = stage_errors({"extraction"})
        email_errors = stage_errors({"email_send"})
        reply_errors = stage_errors(REPLY_ERROR_STAGES)
        booking_errors = stage_errors({"calcom"})
        timeout_errors = stage_errors({"clarification_timeout"})
        other_errors = [
            error
            for error in errors_in_range
            if error.stage
            not in ({"extraction", "email_send", "calcom", "clarification_timeout"} | REPLY_ERROR_STAGES)
        ]

        stages = [
            AutomationStage(
                key="capture",
                label="Capture & webhooks",
                status=_stage_status(errors=events_failed, count=len(events_in_range)),
                summary=f"{len(events_in_range)} webhook events · {events_processed} processed · {events_failed} failed",
                count=len(events_in_range),
                errors=events_failed,
            ),
            AutomationStage(
                key="extraction",
                label="AI extraction",
                status=_stage_status(errors=len(extraction_errors), count=len(ai_calls)),
                summary=f"{len(ai_calls)} AI calls · {len(extraction_errors)} extraction errors",
                count=len(ai_calls),
                errors=len(extraction_errors),
            ),
            AutomationStage(
                key="scoring",
                label="Scoring & rules",
                status=_stage_status(count=scored_count),
                summary=f"{scored_count} of {len(leads_in_range)} leads created in range have a score",
                count=scored_count,
            ),
            AutomationStage(
                key="routing",
                label="Routing",
                status=_stage_status(count=routing_count),
                summary=f"{routing_count} routing decisions recorded in range",
                count=routing_count,
            ),
            AutomationStage(
                key="outbound",
                label="Outbound messages",
                status=_stage_status(errors=len(failed_messages) + len(email_errors), count=len(outbound)),
                summary=f"{len(outbound)} outbound · {sum(1 for m in outbound if m.status == 'simulated')} simulated · {len(failed_messages)} failed",
                count=len(outbound),
                errors=len(failed_messages) + len(email_errors),
            ),
            AutomationStage(
                key="replies",
                label="Reply processing",
                status=_stage_status(errors=len(reply_errors), count=len(inbound)),
                summary=f"{len(inbound)} inbound messages · {len(reply_errors)} IMAP/reply errors",
                count=len(inbound),
                errors=len(reply_errors),
            ),
            AutomationStage(
                key="booking",
                label="Cal.com booking",
                status="unconfigured" if not calcom_configured else _stage_status(errors=len(booking_errors), count=booking_activities),
                summary=(
                    "CALCOM_EVENT_URL / CALCOM_WEBHOOK_SECRET not set; booking links are omitted and webhook returns 503"
                    if not calcom_configured
                    else f"{booking_activities} booking events in range · {len(booking_errors)} errors"
                ),
                count=booking_activities,
                errors=len(booking_errors),
            ),
            AutomationStage(
                key="human_review",
                label="Human review queue",
                status="attention" if pending_review else "ok",
                summary=f"{pending_review} lead{'s' if pending_review != 1 else ''} awaiting a human decision",
                count=pending_review,
            ),
            AutomationStage(
                key="timeouts",
                label="Clarification timeouts",
                status=_stage_status(errors=len(timeout_errors), count=timeout_activities),
                summary=f"{timeout_activities} timeouts processed in range · {len(timeout_errors)} errors",
                count=timeout_activities,
                errors=len(timeout_errors),
            ),
        ]
        if other_errors:
            stages.append(
                AutomationStage(
                    key="other",
                    label="Other pipeline errors",
                    status="attention",
                    summary=f"{len(other_errors)} errors recorded in range",
                    count=len(other_errors),
                    errors=len(other_errors),
                )
            )

        message_status_counts = Counter(message.status for message in messages_in_range)
        message_status = [
            DistributionItem(key=key, label=label, count=count, extra={"status": key})
            for key, label in (
                ("received", "Received"),
                ("simulated", "Simulated"),
                ("sent", "Sent"),
                ("queued", "Queued"),
                ("failed", "Failed"),
            )
            for count in [message_status_counts.get(key, 0)]
            if count
        ]
        for key, count in sorted(message_status_counts.items()):
            if key not in {"received", "simulated", "sent", "queued", "failed"}:
                message_status.append(DistributionItem(key=key, label=key.capitalize(), count=count))

        error_queue = [
            ErrorQueueItem(
                stage=error.stage,
                payload=error.payload,
                attempts=error.attempts,
                last_error=error.last_error,
                next_retry_at=error.next_retry_at,
                state=error.state,
                created_at=error.created_at,
            )
            for error in sorted(errors, key=lambda item: aware(item.created_at), reverse=True)[:50]
        ]
        recent_executions = self._audit_views(
            sorted(audit_in_range, key=lambda item: aware(item.created_at), reverse=True)[:20]
        )

        return AutomationResponse(
            range=DateRange(start=start, end=end, granularity=granularity),
            generated_at=now,
            capabilities=CapabilityFlags(
                email_delivery_configured=email_configured,
                calcom_configured=calcom_configured,
                manual_retry_supported=False,
                note=(
                    "Manual retry is not exposed by this API; error queue entries are recorded and retried by "
                    "subsequent scheduled ticks where a handler exists."
                ),
            ),
            counts=AutomationCounts(
                webhook_events_total=len(events_in_range),
                webhook_events_processed=events_processed,
                webhook_events_failed=events_failed,
                messages_inbound=len(inbound),
                messages_outbound=len(outbound),
                messages_failed=len(failed_messages),
                audit_entries=len(audit_in_range),
                ai_calls=len(ai_calls),
                errors_pending=sum(1 for error in errors if error.state == "pending"),
            ),
            stages=stages,
            error_queue=error_queue,
            message_status=message_status,
            status_distribution=_status_distribution(leads),
            recent_executions=recent_executions,
        )

    def _automation_from_snapshot(
        self,
        snapshot: dict[str, Any],
        *,
        now: datetime,
        start: datetime,
        end: datetime,
        granularity: str,
    ) -> AutomationResponse:
        events = snapshot.get("event_stats") or {}
        messages = snapshot.get("message_stats") or {}
        activities = snapshot.get("activity_stats") or {}
        audit = snapshot.get("audit_stats") or {}
        error_stats = snapshot.get("error_stats") or {}

        events_total = int(events.get("total", 0))
        events_processed = int(events.get("processed", 0))
        events_failed = int(events.get("failed", 0))
        inbound_count = int(messages.get("inbound", 0))
        outbound_count = int(messages.get("outbound", 0))
        failed_count = int(messages.get("failed", 0))
        simulated_count = int(messages.get("simulated", 0))
        routing_count = int(activities.get("routing", 0))
        booking_count = int(activities.get("bookings", 0))
        timeout_count = int(activities.get("timeouts", 0))
        audit_entries = int(audit.get("entries", 0))
        ai_call_count = int(audit.get("ai_calls", 0))
        pending_errors = int(error_stats.get("pending", 0))
        pending_review = int(snapshot.get("pending_review", 0))
        leads_total = int(snapshot.get("leads_total", 0))
        scored_count = int(snapshot.get("scored_count", 0))

        stage_error_counts = {
            row["stage"]: int(row["count"]) for row in error_stats.get("by_stage", [])
        }

        def errors_for(stages: set[str]) -> int:
            return sum(count for stage, count in stage_error_counts.items() if stage in stages)

        extraction_errors = errors_for({"extraction"})
        email_errors = errors_for({"email_send"})
        reply_errors = errors_for(REPLY_ERROR_STAGES)
        booking_errors = errors_for({"calcom"})
        timeout_errors = errors_for({"clarification_timeout"})
        other_errors = sum(
            count
            for stage, count in stage_error_counts.items()
            if stage
            not in ({"extraction", "email_send", "calcom", "clarification_timeout"} | REPLY_ERROR_STAGES)
        )
        email_configured, calcom_configured = _delivery_flags()

        stages = [
            AutomationStage(
                key="capture",
                label="Capture & webhooks",
                status=_stage_status(errors=events_failed, count=events_total),
                summary=f"{events_total} webhook events · {events_processed} processed · {events_failed} failed",
                count=events_total,
                errors=events_failed,
            ),
            AutomationStage(
                key="extraction",
                label="AI extraction",
                status=_stage_status(errors=extraction_errors, count=ai_call_count),
                summary=f"{ai_call_count} AI calls · {extraction_errors} extraction errors",
                count=ai_call_count,
                errors=extraction_errors,
            ),
            AutomationStage(
                key="scoring",
                label="Scoring & rules",
                status=_stage_status(count=scored_count),
                summary=f"{scored_count} of {leads_total} leads created in range have a score",
                count=scored_count,
            ),
            AutomationStage(
                key="routing",
                label="Routing",
                status=_stage_status(count=routing_count),
                summary=f"{routing_count} routing decisions recorded in range",
                count=routing_count,
            ),
            AutomationStage(
                key="outbound",
                label="Outbound messages",
                status=_stage_status(errors=failed_count + email_errors, count=outbound_count),
                summary=f"{outbound_count} outbound · {simulated_count} simulated · {failed_count} failed",
                count=outbound_count,
                errors=failed_count + email_errors,
            ),
            AutomationStage(
                key="replies",
                label="Reply processing",
                status=_stage_status(errors=reply_errors, count=inbound_count),
                summary=f"{inbound_count} inbound messages · {reply_errors} IMAP/reply errors",
                count=inbound_count,
                errors=reply_errors,
            ),
            AutomationStage(
                key="booking",
                label="Cal.com booking",
                status="unconfigured" if not calcom_configured else _stage_status(errors=booking_errors, count=booking_count),
                summary=(
                    "CALCOM_EVENT_URL / CALCOM_WEBHOOK_SECRET not set; booking links are omitted and webhook returns 503"
                    if not calcom_configured
                    else f"{booking_count} booking events in range · {booking_errors} errors"
                ),
                count=booking_count,
                errors=booking_errors,
            ),
            AutomationStage(
                key="human_review",
                label="Human review queue",
                status="attention" if pending_review else "ok",
                summary=f"{pending_review} lead{'s' if pending_review != 1 else ''} awaiting a human decision",
                count=pending_review,
            ),
            AutomationStage(
                key="timeouts",
                label="Clarification timeouts",
                status=_stage_status(errors=timeout_errors, count=timeout_count),
                summary=f"{timeout_count} timeouts processed in range · {timeout_errors} errors",
                count=timeout_count,
                errors=timeout_errors,
            ),
        ]
        if other_errors:
            stages.append(
                AutomationStage(
                    key="other",
                    label="Other pipeline errors",
                    status="attention",
                    summary=f"{other_errors} errors recorded in range",
                    count=other_errors,
                    errors=other_errors,
                )
            )

        message_status_counts = {
            row["status"]: int(row["count"]) for row in messages.get("by_status", [])
        }
        message_status = [
            DistributionItem(key=key, label=label, count=count, extra={"status": key})
            for key, label in (
                ("received", "Received"),
                ("simulated", "Simulated"),
                ("sent", "Sent"),
                ("queued", "Queued"),
                ("failed", "Failed"),
            )
            for count in [message_status_counts.get(key, 0)]
            if count
        ]
        for key, count in sorted(message_status_counts.items()):
            if key not in {"received", "simulated", "sent", "queued", "failed"}:
                message_status.append(DistributionItem(key=key, label=key.capitalize(), count=count))

        error_queue = [
            ErrorQueueItem(
                stage=error.stage,
                payload=error.payload,
                attempts=error.attempts,
                last_error=error.last_error,
                next_retry_at=error.next_retry_at,
                state=error.state,
                created_at=error.created_at,
            )
            for error in snapshot.get("error_queue", [])
        ]
        status_counts = {
            row["status"]: int(row["count"]) for row in snapshot.get("status_counts", [])
        }
        status_distribution = [
            DistributionItem(key=status.value, label=status.value, count=status_counts.get(status.value, 0))
            for status in LeadStatus
        ]

        return AutomationResponse(
            range=DateRange(start=start, end=end, granularity=granularity),
            generated_at=now,
            capabilities=CapabilityFlags(
                email_delivery_configured=email_configured,
                calcom_configured=calcom_configured,
                manual_retry_supported=False,
                note=(
                    "Manual retry is not exposed by this API; error queue entries are recorded and retried by "
                    "subsequent scheduled ticks where a handler exists."
                ),
            ),
            counts=AutomationCounts(
                webhook_events_total=events_total,
                webhook_events_processed=events_processed,
                webhook_events_failed=events_failed,
                messages_inbound=inbound_count,
                messages_outbound=outbound_count,
                messages_failed=failed_count,
                audit_entries=audit_entries,
                ai_calls=ai_call_count,
                errors_pending=pending_errors,
            ),
            stages=stages,
            error_queue=error_queue,
            message_status=message_status,
            status_distribution=status_distribution,
            recent_executions=self._audit_views(snapshot.get("recent_audit", [])),
        )

    @staticmethod
    def _audit_views(entries: list[AuditEntry]) -> list[AuditView]:
        return [AuditView.model_validate(asdict(entry)) for entry in entries]


def _source_distribution(leads: list[LeadRecord]) -> list[DistributionItem]:
    counts = Counter(lead.source.value for lead in leads)
    by_source: dict[str, Counter[str]] = defaultdict(Counter)
    for lead in leads:
        if lead.score is not None:
            by_source[lead.source.value][lead.score.value] += 1
    return [
        DistributionItem(
            key=source,
            label=source.capitalize(),
            count=counts.get(source, 0),
            extra={
                "hot": by_source[source].get("Hot", 0),
                "warm": by_source[source].get("Warm", 0),
                "cold": by_source[source].get("Cold", 0),
            },
        )
        for source in ("website", "instagram", "email")
    ]


def _status_distribution(leads: list[LeadRecord]) -> list[DistributionItem]:
    counts = Counter(lead.status.value for lead in leads)
    return [
        DistributionItem(key=status.value, label=status.value, count=counts.get(status.value, 0))
        for status in LeadStatus
    ]


def _funnel(
    *, total: int, scored: int, contacted: int, replied: int, handed_over: int, closed: int
) -> list[FunnelStage]:
    stages = [
        ("captured", "Captured", total),
        ("scored", "Scored", scored),
        ("contacted", "Contacted", contacted),
        ("replied", "Replied", replied),
        ("handed_over", "Human review", handed_over),
        ("closed", "Closed", closed),
    ]
    return [
        FunnelStage(key=key, label=label, count=count, rate=_rate(count, total)) for key, label, count in stages
    ]
