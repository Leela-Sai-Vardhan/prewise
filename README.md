# Prewise Lead Automation

Agentic lead workflow for the Prewise AI Engineer (AI Workflows) take-home: capture leads from an Instagram-style source and a website form, qualify them with an LLM, store them in Supabase with de-duplication, score Hot / Warm / Cold, then book, follow up, nurture, or hand over to a human.

## Live links

- **Web console & API (same-origin):** https://prewise-api.vercel.app
  - Health: `GET https://prewise-api.vercel.app/health`
- **Demo video (YouTube):** https://youtu.be/ZBQtVDaoqKk

[![Watch Demo Video on YouTube](https://img.shields.io/badge/YouTube-Watch%20Demo%20Video-red?style=for-the-badge&logo=youtube)](https://youtu.be/ZBQtVDaoqKk)

- Open https://prewise-api.vercel.app/ directly (no `?api=` needed; `?api=` and **Settings** override are still supported for local/separate APIs). The Operations Console is open for reviewers with no login gate, so Overview, Leads, Review, Conversations, Automation, Analytics, Audit Log, and Demo controls load directly. It runs on synthetic demo data only.

## Project documents

- `PROJECT_CONTEXT.md` - current state, locked decisions, account status, progress log
- `Project_Instruction.md` - working rules and execution log
- `Prewise_Implementation_Plan.md` - implementation plan
- `docs/workflow.md` - end-to-end workflow diagram and control boundaries
- `docs/rubric.md` - one-page scoring rubric, confidence formula, and routing rules
- `docs/prd.md` - mini PRD (scope, users, requirements, non-goals)
- `docs/evaluation.md` - v1 vs v2 evaluation comparison, failure analysis, cost/latency
- `docs/reflection.md` - half-page reflection on design choices and limitations
- `prompts/README.md` - prompt pack summary (`v1` vs `v2`) and leakage notes
- `User_Action.md` - remaining user-only items (live email/booking verification, demo video, etc.)
- `AGENTS.md` - read order and project skill entry points
- `AI_Engineer_Assignment_Lead_Automation_Candidate.pdf` - assignment brief

## Stack

- **API:** Python + FastAPI + Pydantic on Vercel
- **Database:** Supabase Postgres (RLS enabled; service role key server-side only)
- **Web:** static HTML/CSS/JS (`web/`) served same-origin by FastAPI on Vercel (no build step)

### Why static HTML/CSS/JS instead of Flutter

Flutter was considered initially and dropped in favor of plain static HTML/CSS/JS (`web/`) for three practical reasons:
1. **48-hour delivery speed & zero build pipeline:** No SDK toolchain, bundler, or compilation step; changes deploy directly as static files.
2. **Same-origin serving from FastAPI:** FastAPI mounts `web/` at `/`, so the UI and API share `https://prewise-api.vercel.app/` with no CORS setup or separate frontend hosting required.
3. **Inspectable, XSS-safe DOM rendering:** Vanilla JS DOM helpers (`h()`, `textContent`) keep untrusted lead text escaped without framework overhead, and no credentials are embedded in frontend files.
- **LLM:** Gemini 3.5 Flash-Lite primary (`gemini-3.5-flash-lite`), Flash fallback (`gemini-3.5-flash`), OpenRouter fallback (`openrouter/free`) when `OPENROUTER_API_KEY` is configured
- **Email:** bot Gmail via SMTP (send) and IMAP (read replies), allowlist-protected
- **Booking:** Cal.com event type with Google Meet + webhook
- **Scheduler:** Supabase `pg_cron` + `pg_net` calling `POST /tasks/tick` every 5 minutes

## Current status

Implemented, tested, and deployed:

- Normalisation, idempotency, identity de-duplication, code guards, evidence-validated deterministic scoring, transition table, routing, message limits, opt-out handling, audit logging, and full-conversation multi-turn inbound evaluation.
- Gemini adapter with prompt **v2** default, timeout/retries, one JSON repair attempt, Gemini fallback model, OpenRouter third-tier fallback, and usage tracking.
- Supabase PostgREST repository (`api/supabase_repository.py`), selected automatically when `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` are present; in-memory repository is the local/test fallback.
- Migrations `0001_init.sql` + `0002_workflow_fields.sql` applied to the Supabase project; RLS enabled with no public policies (unauthenticated REST access returns 401). `0003_dashboard_aggregates.sql` (dashboard aggregate RPC + indexes) is applied and verified on the Prewise project.
- Email allowlisted SMTP send (multipart plain-text + HTML with route-specific subjects and booking CTA; supports `EMAIL_ALLOWLIST=*`), IMAP reply polling, clarification-timeout tick, Cal.com webhook, human review queue (claim + assign + correct + requalify + outcome), dashboard lead list/detail/chat reply, fast-forward/tick demo controls.
- 10-view Operations Console in `web/` served same-origin from FastAPI (`/`), with a flat enterprise theme, collapsible icon sidebar, lazy-loaded page modules, Overview shimmer skeleton + stale-while-revalidate cache, scrollable review alerts, XSS-safe DOM rendering, responsive layout, and open reviewer access (no login gate).
- Supabase scheduler job `prewise-tick` active (`*/5 * * * *`); test `net.http_post` to `/tasks/tick` returned HTTP 200.
- Evaluation: prompt v1 vs v2 on the frozen 36-case dataset; **v2 scored 35/35 (100%), routing 36/36 (100%), field accuracy 98.6%** (`docs/evaluation.md`), plus uncontaminated `eval/blind.jsonl` (`--blind` aggregate-only mode).
- Tests: `python -m pytest -q` passes **110 tests** (including `/tasks/tick` cron-secret checks and Cal.com webhook signature checks). JS syntax is checked with `node --check`.

## Evaluation

```powershell
python eval/run.py --prompt v2 --results eval/v2-results.json --report eval/v2-report.md
```

Outputs are local runtime artefacts and gitignored (`eval/results.json`, `eval/report.md`, `eval/v2-results.json`, `eval/v2-report.md`, `eval/archive/`, `eval/cache/`). Holdout metrics are reported as aggregates only; holdout per-case details are not inspected or committed. The archived failed model-unavailable run is kept locally under `eval/archive/`.

Summary (full tables in `docs/evaluation.md`):

| Metric | v1 | v2 |
|---|---:|---:|
| Score accuracy (all scored) | 28/35 (80.0%) | 35/35 (100.0%) |
| Routing accuracy | 30/36 (83.3%) | 36/36 (100.0%) |
| Field accuracy | 257/280 (91.8%) | 276/280 (98.6%) |
| Mean latency per case | 5,786 ms | 4,999 ms |
| Paid-price estimate per lead | $0.000161 | $0.000331 |

Model availability note: the first run used retired `gemini-2.5-*` IDs and failed with 404s; moving to `gemini-3.5-flash-lite` / `gemini-3.5-flash` fixed live calls. Prompt v2 is the production default (`PROMPT_VERSION=v2`).

## Local setup

Requires Python 3.13+ (Vercel builds with Python 3.12; the code is compatible with both).

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
Copy-Item .env.example .env
# Fill local values in .env; never commit it.
python -m uvicorn api.index:app --reload --env-file .env
```

`--env-file .env` loads the local values into the process. If `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` are set, the API uses `SupabaseRepository`; remove/blank them to use the in-memory repository for a local-only demo. Tests do not load `.env` and use in-memory/fake repositories.

Health check: `GET http://localhost:8000/health` returns `{"status":"ok"}`.

Web UI local serving (no build step):

```powershell
python -m http.server 5500 --directory web
```

Open `http://localhost:5500/?api=http://localhost:8000`. Static UI local origin `http://localhost:5500` is in the default `CORS_ORIGINS`; the deployed API also allows the deployed web origin.

Tests:

```powershell
python -m pytest
```

## Database setup

Migrations (already applied to the deployed project) are in `supabase/migrations/`:

1. `0001_init.sql` - tables, indexes, triggers, RLS enablement, revoke public table access.
2. `0002_workflow_fields.sql` - `questions_asked`, `last_outbound_at`, `signals`, and the max-4-messages constraint.
3. `0003_dashboard_aggregates.sql` - dashboard aggregate RPC (`dashboard_snapshot`) and list/range indexes.

Run order in a fresh project: `0001_init.sql`, then `0002_workflow_fields.sql`, then `0003_dashboard_aggregates.sql` in the Supabase SQL editor (or via the Management API with a personal access token). Only the service role key can read/write; the API uses it server-side from environment variables.

Scheduler: `supabase/scheduler.sql.example` is a template only. The live job was configured with the deployed API URL and `CRON_SECRET` via the Supabase Management API; the secret is not committed. The job is `prewise-tick`, every 5 minutes, calling `POST https://prewise-api.vercel.app/tasks/tick` with `X-Cron-Secret`.

## Deployment

- **API:** `vercel deploy --prod` from this repository root (project `prewise-api`); `vercel.json` routes requests to `api/index.py` and sets `maxDuration: 60`. Required Vercel env vars: `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `PROMPT_VERSION`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `CRON_SECRET`, `CORS_ORIGINS`, `APP_ENV`; optional: Gmail/Cal.com/email allowlist vars.
- **Web:** served same-origin by FastAPI from `web/` at https://prewise-api.vercel.app; no separate frontend build or deployment is required. Legacy `prewise-web-delta.vercel.app` is not the primary console. `CORS_ORIGINS` is only needed for separate static hosting (for example local `python -m http.server --directory web`).
- `.vercelignore` excludes `.env*`, caches, logs, and local evaluation artefacts from uploads. `.env` and `.vercel/` are gitignored.
- Never commit `.env`, real credentials, or the scheduler SQL with real secrets. Rotate any token that was ever exposed in command output.

## API overview

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health`, `/` | none | health/service check |
| POST | `/webhooks/leads` | none (synthetic demo; guards/limits apply) | ingest lead, run qualification workflow |
| POST | `/tasks/tick` | `X-Cron-Secret` | process due replies/timeouts/handovers |
| POST | `/webhooks/calcom` | `x-cal-signature-256` HMAC | booking webhook |
| GET | `/admin/leads`, `/admin/leads/{id}` | none (public demo) | dashboard list/detail |
| POST | `/admin/leads/{id}/reply` | none (public demo) | process a chat reply |
| GET | `/admin/review` | none (public demo) | human review queue |
| POST | `/admin/leads/{id}/claim`, `/outcome` | none (public demo) | claim and resolve a review |
| POST | `/admin/tick`, `/admin/clock/fast-forward` | none (public demo) | demo tick and simulated clock |

## Workflow assumptions

- **Human control is in code:** the LLM extracts constrained JSON only; Python decides score, label, confidence, status transitions, routing, message limits, opt-out, and sending. Prompts cannot score, transition state, or send.
- **Guards before/around the LLM:** opt-out is final (`Opted-out`, not scored); complaints/legal/abuse/wants-human are still extracted and scored with the message treated as data, then routed to `Handed Over`; injection phrases are logged as audit flags only and never change score/routing.
- **Evidence validation:** every non-default extracted signal needs a verbatim quote found in the message (whitespace/case normalised); missing/invalid evidence resets that signal to unknown/unclear/default.
- **Scoring (100 points):** service fit 25 (`in_scope`), budget 25 (adequate; vague 10), timeline 25 (within 1 month; 1-3 months 15; later 5), decision maker 15 (yes or influence), company/location 5, reachable contact 5. Unknown = 0. Disqualifiers (spam, student, clearly out of scope) force Cold. Hot = 70+ and need in scope; Warm = 40-69; Cold = under 40 or disqualified.
- **Confidence:** starts at 1.0 and subtracts penalties for unclear scope, unknown/vague budget, unknown timeline/decision maker, missing contact, and missing company/location; floor 0.30, cap 0.98; below 0.60 is flagged for human review.
- **Routing:** Hot in-scope -> booking conversation (`Follow-up Sent`); Warm -> personalised follow-up or clarifying questions (`Qualifying`); ambiguous/incomplete -> clarify up to 2 questions, wait 24h for a reply, then hand over/route; Cold -> nurture/park; disqualifiers never get a booking.
- **Limits:** maximum 4 automated messages per lead, maximum 2 clarifying questions, opt-out re-checked immediately before every outbound send, send-key idempotency prevents duplicate outbound messages.
- **De-duplication:** identity keys are normalised email, phone, and Instagram handle; `+tags` are preserved; duplicate leads merge into the existing lead, and duplicate events return the original event result via idempotency key.
- **Messages:** approved templates plus at most one constrained LLM acknowledgement line; generated text is rejected if it contains fabricated prices, dates, or promises.
- **Time simulation:** `DemoClock` plus admin fast-forward/tick lets a demo exercise 24h timeouts without waiting. The clock offset is in-process and best-effort on serverless (a cold instance resets it); production scheduling uses real time via `pg_cron`/`pg_net`.
- **Data:** synthetic leads only; PII is masked in error/audit text; service role key stays server-side; RLS is enabled with no public policies.
- **Cost:** free tiers only; actual Gemini usage is tracked in audit rows and paid-price estimates in evaluation are approximate.

## Architecture

Core modules live in `api/`:

- `normalize.py` - validation/normalisation, identities, idempotency keys
- `guards.py` - opt-out, sensitive, injection flags, PII masking
- `scoring.py` - evidence validation, deterministic points/label/confidence/signals
- `state.py` - transition table
- `templates.py` - approved messages
- `extraction.py` - extractor protocol
- `gemini.py` - Gemini adapter with prompt v2, bounded retries, repair, fallback, usage tracking
- `mail.py`, `replies.py` - allowlisted SMTP sender, IMAP poller/parser
- `repository.py` - repository protocol + in-memory implementation
- `supabase_repository.py` - Supabase PostgREST implementation (service-role headers, conflict handling, row mapping)
- `pipeline.py` - orchestration, de-duplication, guards, extraction, scoring, routing, audit
- `tasks.py` - reply polling + 24h clarification timeout tick
- `calcom.py` - webhook signature/idempotent booking handling
- `review.py` - human claim/outcome
- `dashboard.py` - admin lead list/detail/chat reply
- `runtime.py` - dependency factory, repository selection, shared `DemoClock`
- `index.py` - HTTP routes, auth dependencies, CORS

Static UI: `web/index.html`, `web/styles.css`, `web/app.js` (DOM/text construction, no `innerHTML`). Prompts: `prompts/v1/system.txt`, `prompts/v2/system.txt`. Migrations: `supabase/migrations/`. Tests: `tests/` (unit, pipeline, API, eval harness, mail, tasks/Cal.com/review, dashboard/CORS, static web checks, Supabase repo). Evaluation: `eval/leads.jsonl`, `eval/run.py`.

## Known limitations and next steps

- Gmail SMTP/IMAP live send and reply are verified; Cal.com creds and webhook are configured, but `BOOKING_CREATED` end-to-end delivery remains to be verified (see `User_Action.md`).
- `DemoClock` is per-process; on serverless, fast-forward/tick may hit a different warm instance. Use local mode for the deterministic timeout demo, or add persisted clock state for a fully durable demo.
- The evaluation is a single run on a small synthetic dataset tuned on development cases; holdout is only 8 cases (`7/8` sensitive-flag accuracy in v2), and 6 development cases overlap with `v2` few-shot examples. Use `python eval/run.py --blind --prompt v2` for an uncontaminated blind check (`eval/blind.jsonl`).
- Supabase `list_leads` assumes up to the default PostgREST row cap (1000); add range pagination if lead volume grows.
- The deployed API's `/webhooks/leads` is intentionally open for the synthetic demo, with guards and message limits; add a shared webhook secret/signature before ingesting any non-synthetic public traffic.
- No real Instagram/WhatsApp integration (simulated Instagram DM/comment presets), no Langfuse/tracing, no OpenRouter in v1.
- Vercel token was exposed in a local CLI error output during deployment; rotate it after handoff and update `.env`/GitHub/Vercel as needed.

## AI-assistant disclosure

Drafted and built with AI coding assistants (OpenCode with DeepSeek, and Antigravity with Gemini) used for architecture discussion, implementation, tests, evaluation harness, deployment, QA, and documentation. The candidate directs and reviews all design decisions, verifies the implementation and live checks, owns the submitted work, and should update this disclosure with any additional AI tools used before submission.
