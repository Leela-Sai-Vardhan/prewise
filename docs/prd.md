# Mini PRD — Prewise Lead Automation

## 1. Problem & Goal

Small digital/automation agencies receive inbound leads across website forms and social channels (Instagram DMs, comments, lead forms). Manual triage is slow, inconsistent, and vulnerable to spam, missing context, or duplicate contacts across channels. Prewise Lead Automation captures inbound leads, qualifies them with an LLM-assisted but code-controlled pipeline, stores unified records in Postgres, and executes safe, auditable next actions (booking, follow-up, nurture, or human handover).

## 2. Target Users

- **Prospective leads (Website & Instagram):** Submit enquiries and receive timely, non-fabricated responses or booking links.
- **Operations / Sales reviewer:** Monitors pipeline metrics, inspects AI audit trails, handles escalations (complaints, legal, abuse, low confidence), corrects scores, and sends manual replies via the Operations Console.

## 3. Scope & Architecture

| Layer | Implementation |
|---|---|
| **API & Pipeline** | Python + FastAPI + Pydantic (`api/`, root `main.py`), deployed on Vercel |
| **Database** | Supabase Postgres (`leads`, `lead_identities`, `webhook_events`, `messages`, `activities`, `audit_log`, `error_queue`), RLS enabled, service-role server-side only |
| **LLM** | Gemini (`gemini-3.5-flash-lite` primary, `gemini-3.5-flash` fallback, prompt `v2` default) with 20s timeout, bounded retries, JSON repair, and fallback |
| **Web Console** | Static HTML/CSS/JS (`web/`) served same-origin by FastAPI, no build step |
| **Email & Booking** | Allowlisted Gmail SMTP/IMAP (`api/mail.py`, `api/replies.py`) + Cal.com webhook (`api/calcom.py`) |
| **Scheduler** | Supabase `pg_cron` + `pg_net` calling `POST /tasks/tick` every 5 minutes |

## 4. Functional Requirements

1. **Multi-channel capture & de-duplication:** Ingest `website_form`, `instagram_dm`, `instagram_comment`, and `instagram_lead_form` via `POST /webhooks/leads`. Deduplicate events by idempotency key and merge leads by normalized email (preserving `+tags`), E.164 phone, or `@ig_handle`.
2. **Code-enforced guardrails:** Detect opt-outs (`Opted-out`, final), sensitive cases (`legal`, `complaint`, `abuse`, `wants_human` → `Handed Over`), and prompt injection phrases (audit-only). Require verbatim message quotes for every extracted signal.
3. **Deterministic scoring & state machine:** Score leads on a 100-point rubric (`Hot` ≥ 70 and in-scope, `Warm` 40–69, `Cold` < 40 or disqualified) and enforce all status changes via `TRANSITIONS` in `api/state.py`.
4. **Automated & human-in-the-loop actions:** Enforce max 4 outbound messages and max 2 clarifying questions; support `EMAIL_ALLOWLIST` default-deny; provide a 10-view Operations Console (`Overview`, `Leads`, `Human Review`, `Conversations`, `Automation`, `Analytics`, `Evaluation`, `Audit Log`, `Settings`, `Demo & Capture`) open for reviewers with no login gate (synthetic data only).

## 5. Automated vs Handed to Humans

| Step | Automated | Human responsibility |
|---|---|---|
| Capture and normalise | Webhook accepts website and Instagram-style payloads, validates the schema, deduplicates the event, and merges the lead by email, phone, or Instagram handle. | Ops monitors ingestion and the error queue for rejected or failed events. |
| Qualify and extract | Gemini extracts structured fields as delimited data only; code validates every signal against a verbatim quote and resets unsupported values to conservative defaults. | Reviewer handles extraction failures, missing critical details after clarification timeout, and ambiguous cases. |
| Score and route | Python applies the 100-point rubric, confidence penalties, Hot/Warm/Cold thresholds, status transitions, and routing rules; the LLM cannot set a score, status, or route. | Reviewer can correct a score/classification and record an outcome; corrections are visible in review and audit history. |
| Outreach | Approved templates plus at most one constrained acknowledgement line; opt-out is re-checked before every send; max 4 messages per lead and max 2 clarifying questions. | Reviewer replies from the console, resolves escalations, and decides whether to close or continue after a handover. |
| Booking | Hot leads receive a Cal.com booking link; the webhook marks the lead `Handed Over` after `BOOKING_CREATED`. | Human confirms the meeting if the webhook is delayed or unavailable and updates the lead outcome manually. |
| Exceptions | Complaints, legal threats, abuse, requests for a human, low confidence, and 24-hour clarification timeouts route immediately to the human review queue. | Reviewer claims the lead, handles it personally, and records the resolution. |

## 6. Success Metrics

These are initial targets to instrument and validate with real traffic; they are not claims of production performance.

| Metric | Definition | Initial target |
|---|---|---|
| Speed-to-lead | Median time from captured lead to first automated response (or human handover acknowledgement). | Under 60 seconds for automated responses; handovers queued immediately. |
| Hot-lead recall | Share of labelled Hot leads correctly scored Hot, with low-confidence cases sent to human review rather than silently missed. | At least 95% on the evaluation set, with 100% of human-review exceptions preserved. |
| Routing accuracy | Share of leads sent to the expected next action (booking, warm follow-up, clarify, nurture/park, handover). | At least 95% on the evaluation set. |
| Human handover acceptance rate | Share of handovers claimed and resolved by a reviewer without being re-routed or rejected as unnecessary. | Establish a baseline in the first weeks, then target at least 90%. |
| Automation safety | Messages sent after opt-out; injection cases that change score or route; duplicate follow-ups from repeated webhooks. | Zero for each. |
| Duplicate lead rate | Duplicate CRM records created from the same person across channels or repeated events. | Zero in regression tests; monitor in production. |
| Cost and latency | Mean and p95 qualification latency and paid-price estimate per lead. | Paid estimate well under $0.01 per lead; mean latency under 10 seconds on the free tier. |
| Queue health | Error-queue items awaiting retry or human attention. | No aged unresolved items during business hours. |

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Prompt injection or invented facts | Wrong score, unsafe message, or fabricated commitment. | Lead text is delimited data; evidence quotes are validated; scoring, routing, and templates are deterministic; generated lines with prices/dates/promises are rejected; injection flags are audit-only. |
| Missed hot lead / false positive | Lost revenue or unnecessary sales effort. | Unknown fields score zero; Hot requires in-scope service and 70+ points; low confidence goes to human review; Hot recall is reported in evaluation. |
| Duplicate or repeated events | Duplicate records or duplicate follow-ups. | Event idempotency key, identity de-duplication, and send-key idempotency; covered by regression tests. |
| LLM outage, malformed JSON, or quota limits | Delayed qualification or lost lead context. | 20-second timeout, bounded retries, one repair attempt, model fallback, and error queue with human handover; scheduler processes follow-ups every 5 minutes. |
| CRM or delivery failure | Lead or message state diverges from reality. | Failure is recorded in the error queue, retried, and routed to human review; SMTP allowlist limits demo recipients. |
| Cal.com webhook unavailable | Booking confirmation does not update the lead automatically. | Booking link still works; reviewer confirms manually and records the outcome. Verify webhook before the live demo. |
| Privacy or secret leakage | Exposure of personal data or credentials. | Synthetic data only; `.env`/server-side secrets; RLS with no public policies; PII masked in logs/audit; admin routes require a header token. |
| Human review overload | Slow handovers and reviewer fatigue. | Confidence threshold and queue limits are tunable; review queue supports claim/assign/correct/outcome; monitor handover acceptance rate. |
| Open demo ingestion endpoint | Spam or abuse if exposed beyond the demo. | `/webhooks/leads` is documented as synthetic-demo only; add a shared webhook secret/signature before non-synthetic traffic. |

## 8. Non-Goals (v1)

- Live Instagram/WhatsApp Meta Graph webhooks (simulated via `Demo & Capture` presets).
- External tracing platforms (Langfuse) or OpenRouter multi-provider routing.
- Public self-service user accounts or multi-tenant RBAC.
