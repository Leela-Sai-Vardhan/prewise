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
4. **Automated & human-in-the-loop actions:** Enforce max 4 outbound messages and max 2 clarifying questions; support `EMAIL_ALLOWLIST` default-deny; provide a 10-view Operations Console (`Overview`, `Leads`, `Human Review`, `Conversations`, `Automation`, `Analytics`, `Evaluation`, `Audit Log`, `Settings`, `Demo & Capture`) behind `X-Admin-Token` (stored in memory only).

## 5. Non-Goals (v1)

- Live Instagram/WhatsApp Meta Graph webhooks (simulated via `Demo & Capture` presets).
- External tracing platforms (Langfuse) or OpenRouter multi-provider routing.
- Public self-service user accounts or multi-tenant RBAC.
