# PROJECT_CONTEXT.md — Prewise Lead Automation

Memory file for this project. Read this first in any new session; update it after every meaningful step.

- **Last updated:** 2026-12-29
- **Status:** All core phases, Operations Console redesign, same-origin deployment, security/eval audits, console performance + dark theme refresh, and documentation deliverables are complete and live at https://prewise-api.vercel.app/ (GitHub `main` auto-deploy enabled on `Leela-Sai-Vardhan/prewise`). Supabase migrations 0001+0002+0003 applied (RLS enabled, no public policies); `pg_cron`/`pg_net` job `prewise-tick` active. **Committed and pushed:** frontend response cache/skeletons/race guards, dashboard aggregate RPC/migration `0003_dashboard_aggregates.sql` (applied via MCP to `prewise`), batched review queue, admin ETag/private HTTP caching, light/dark theme (`db9b326`, `329f5c8`), brand icons/open reviewer console (`546926d`), and cache-versioned static modules (`fb8504d`). **Primary URL:** `https://prewise-api.vercel.app/`; the legacy `prewise-web` project (`prewise-web-delta.vercel.app`, now 404) has no current console/API and should not be used. Prompt `v2` is production default (`35/35` score, `36/36` routing, `98.6%` field accuracy on `eval/leads.jsonl`; `eval/blind.jsonl` added with zero tuning). OpenRouter fallback (`openrouter/free`), Gmail SMTP/IMAP (live send + reply verified, `EMAIL_ALLOWLIST=*` wildcard support), Cal.com booking link/webhook (verified via email booking flow), and multi-turn inbound conversation evaluation are wired. **110 pytest tests pass** (including cron-secret checks on `/tasks/tick`; admin console opened for reviewers with no login gate). Assignment PDF audited and docs updated for PRD metrics/risks, evaluation per-class precision/recall + Hot-recall protection, reflection cost/latency, and README/User_Action consistency (committed in `546926d`). Exposed Vercel token rotated. Demo video uploaded at https://youtu.be/ZBQtVDaoqKk and linked in `README.md`. Remaining user item: final submission-day live check.
- **Deadline:** 48 hours from receipt of assignment. At the planning check on 2026-12-28, 24–36 hours remained. Update this number as time passes.

## 1. What we are building

A take-home assignment for Prewise, role **AI Engineer (AI Workflows)**: an agentic lead-automation workflow that captures leads from Instagram (simulated) and a website form, qualifies them with an LLM, stores them in a CRM with de-duplication, scores them Hot / Warm / Cold with reason/confidence/signals, then acts (booking conversation for Hot, personalised follow-up for Warm, nurture or park for Cold) or hands over to a human (low confidence, sensitive, failures).

Brief: `AI_Engineer_Assignment_Lead_Automation_Candidate.pdf`
Plan: `Prewise_Implementation_Plan.md`
Instructions: `Project_Instruction.md`

## 2. Non-negotiable constraints

- Zero cost: free tiers only; runs on the web.
- Synthetic data only. No real customer data.
- No secrets in code or git; environment variables only.
- Real email follow-ups through a dedicated bot Gmail + `EMAIL_ALLOWLIST` so a public demo can only email our own test addresses.
- Lead status transitions enforced in Python code, not prompts.
- Evaluation is heavily weighted: 36 labelled synthetic leads; labels are committed before any model run.
- AI assistant use is allowed and must be disclosed in the README.

## 3. Locked decisions

| Area | Decision |
|---|---|
| API | Python 3.13 + FastAPI + Pydantic, deployed on Vercel Python functions |
| Database | Supabase Postgres (free tier), RLS on, service role key used only server-side |
| Web UI | Static HTML/CSS/JS, 10-view console, no build step, served same-origin by FastAPI on Vercel (Flutter dropped) |
| LLM | Gemini Flash-Lite primary; Gemini Flash fallback; OpenRouter (`openrouter/free`) third-tier fallback |
| Email | Dedicated bot Gmail: SMTP to send, IMAP to read replies |
| Booking | Cal.com free event type with Google Meet location + webhook to API |
| Scheduler | Supabase `pg_cron` + `pg_net` calling `POST /tasks/tick` every 5 minutes |
| Traces | Skipped for v1 (bonus cut) |
| Human handover | Minimal review queue in UI/dashboard with claim + outcome |
| Time simulation | Injectable clock + fast-forward/tick endpoint for demo and eval (never wait real 24h) |
| Repo | Current folder, git initialized; meaningful commits required for submission |

### Eval dataset

36 total synthetic leads, 8 tagged as holdout and never tuned on:

- 6 clearly hot, 6 clearly warm, 6 clearly cold, 6 ambiguous/incomplete
- 4 duplicates/repeats, 5 adversarial/sensitive, 3 noisy (Hinglish, Telugu-English, typos)
- Labels are hand-written before the first model run.
- Prompt v1 = plain zero-shot; v2 = evidence quotes + few-shot; optional second model column.
- Outputs: `results.json` + `report.md` with accuracy, confusion matrix, per-class precision/recall, hot recall, field accuracy, routing correctness, duplicate correctness, latency, cost.

### Workflow rules

- Code guard runs before/around the LLM: opt-out, complaint, legal, abuse, wants-human.
- LLM only reads/writes language (extraction, classification, one constrained acknowledgement sentence). Code decides score, status, routing, sends.
- **Sensitive leads:** still extract/score with the triggering text treated as data, then code forces `Handed Over` to human. Opt-out requests go to final `Opted-out` state and are not scored.
- **Injection:** message passed as delimited data; manipulation phrases are logged as an audit flag only, never allowed to change score or routing.
- Every extracted signal must include an evidence quote found in the message; otherwise drop it.
- Scoring: need fits services 25, budget 25 (vague 10), timeline 25 (1–3 months 15, later 5), decision-maker 15, company/location 5, reachable contact 5. Hot = 70+ and need fits; Warm = 40–69; Cold = under 40 or spam/student/out of scope. Unknown = 0.
- Confidence computed in code; below 0.6 goes to human review. In-scope leads with urgent timeline or large budget are never parked.
- Limits: max 4 automated messages per lead, max 2 clarifying questions, opt-out re-checked immediately before every send.
- No fabrication: approved templates plus at most one LLM-written acknowledgement line, rejected if it contains prices, dates, or promises.

## 4. Repository

Current repository highlights:

```
api/index.py, schemas.py                                health endpoint + Pydantic models
api/normalize.py, guards.py, scoring.py, state.py       core deterministic workflow logic
api/index.py, runtime.py                                health + POST /webhooks/leads route + dependency factory
api/templates.py, extraction.py, repository.py          dry-run messages, extractor protocol, in-memory repo
api/gemini.py, prompts/v1/system.txt, v2/system.txt     Gemini adapter (retry/repair/fallback, usage tracking) + prompts v1/v2
api/supabase_repository.py                              Supabase PostgREST repository (service-role, RLS-safe server side)
api/pipeline.py                                         ingestion -> dedup -> guards -> extraction -> scoring -> route
api/mail.py, replies.py                                 allowlisted SMTP sender + IMAP reply poller/parser
api/tasks.py, calcom.py, review.py                      tick (replies + clarification timeout), Cal.com webhook, human review queue
api/dashboard.py                                        admin lead list/detail/chat reply service
web/index.html, styles.css, app.js                      static lead form, Instagram simulator, dashboard, chat, review queue, demo clock/tick (no build step)
eval/leads.jsonl, eval/run.py                           frozen 36-case dataset (8 holdout) + eval runner/report
tests/                                                  110 passing tests (core, gemini, api, eval, mail, tasks/calcom/review, dashboard, CORS, static web, route access, supabase repo)
supabase/migrations/0001_init.sql, 0002_workflow_fields.sql, 0003_dashboard_aggregates.sql
docs/OPENCODE_SKILLS_GUIDE.md, AGENTS.md                project skill system
User_Action.md                                          user account/secrets/approval checklist
```

Target layout (from plan):

```
api/        FastAPI, pipeline, scoring, state machine, adapters
web/        static HTML/CSS/JS
prompts/    v1/, v2/, schemas, design notes
eval/       dataset, runner, reports
supabase/   migrations
docs/       workflow diagram, rubric, PRD, evaluation report, reflection
tests/      scoring, transitions, de-dup, idempotency
README.md   setup, architecture, assumptions, AI-assistant disclosure
.env.example
```

## 5. Account status (as of 2026-12-29)

Credentials are stored only in ignored local `.env` and Vercel env vars; `.env.example` has names only. The user explicitly approved committing and pushing to the GitHub repo after verification.

- GitHub: authenticated as `Leela-Sai-Vardhan`; PUBLIC repo `https://github.com/Leela-Sai-Vardhan/prewise`; `main` at commit `fb8504d` (auto-deploys to Vercel).
- Vercel: personal scope under team `vardhans-projects-3b36e356`; project `prewise-api` -> https://prewise-api.vercel.app serves API + `web/` same-origin; legacy project `prewise-web` -> https://prewise-web-delta.vercel.app is not primary. Env vars set on API and rotated; CORS updated and redeployed.
- Supabase: project ref `auuzgikiohdoepkkcfbf` (`prewise`, org `ramakrishnavamsivardhan@gmail.com's Org`); migrations `0001_init.sql` + `0002_workflow_fields.sql` applied via Management API and `0003_dashboard_aggregates.sql` applied via MCP (verified); RLS on; unauthenticated REST returns 401; scheduler job `prewise-tick` active (`*/5 * * * *`) and test tick returned HTTP 200. Test rows were truncated after verification, leaving a clean database.
- Gemini: live extraction works with `gemini-3.5-flash-lite` (fallback `gemini-3.5-flash`); retired 2.5 models return 404 for new users. Prompt v2 default via `PROMPT_VERSION=v2`.
- Gmail bot: configured (`GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `EMAIL_ALLOWLIST` with `*` wildcard support); live outbound SMTP + IMAP reply verified.
- Cal.com: configured (`CALCOM_EVENT_URL`, `CALCOM_WEBHOOK_SECRET` -> `https://prewise-api.vercel.app/webhooks/calcom`); booking via email link verified.
- Local tooling: Python 3.13.1 (Vercel builds 3.12), FastAPI 0.100.0, Pydantic 2.12.5, httpx, uvicorn, python-dotenv; Node 24, npm 12.

### Remaining user setup checklist

1. Review assumptions/disclosure in `README.md`, record the 3-5 minute demo video, and complete final submission-day checks on the live links.

## 6. Immediate next steps

1. Record the 3-5 minute demo video (hot, warm, cold, adversarial + human review/demo clock); add one clean live lead if the demo needs persisted data.
2. Complete final submission-day checks on the live links.

## 7. Risks / watch items

- Cal.com webhook availability on free tier is unverified; fallback is booking-link/manual confirmation.
- `DemoClock` is in-process and best-effort on serverless; fast-forward + tick is deterministic locally or on a warm instance, not durable across cold starts.
- `/webhooks/leads` is intentionally open for the synthetic demo (guards, message limits, synthetic data only); add a shared webhook secret before non-synthetic public traffic.
- Evaluation is a small single-run synthetic benchmark; holdout is 8 cases (one sensitive-guard miss in v2), and 6 dev cases overlap with v2 few-shot examples. `eval/blind.jsonl` provides an uncontaminated 10-case blind check.
- Keep `.env`, scheduler SQL secrets, and any tokens out of git; Vercel CLI output previously exposed the token once, so rotate it.
- Langfuse tracing was cut from v1; OpenRouter (`openrouter/free`) is wired only as a third-tier fallback after Gemini.

## 8. Key commands (to extend as files are added)

```powershell
# local API (once scaffolded)
python -m uvicorn api.index:app --reload
# tests (once added; install pytest first)
python -m pytest
```

## 9. Progress log

- **2026-12-28:** Analysed brief vs plan. Locked stack: static HTML/JS UI, 36-case eval with 8 holdout, Gemini primary, Gmail + Cal.com. Accounts none yet. Created `PROJECT_CONTEXT.md` and `Project_Instruction.md`. Phase 0 started.
- **2026-12-28:** Created project OpenCode skills and usage guide. Implemented Phase 1 core pipeline locally: `normalize.py`, `guards.py`, `scoring.py`, `state.py`, `templates.py`, `extraction.py` protocol, `repository.py` in-memory repo, `pipeline.py`; added `IngestRequest` plus migration `0002_workflow_fields.sql`. Verified with `python -m pytest -q`: 36 passed. LLM adapter, route and Supabase wiring remain; accounts still none.
- **2026-12-28:** Added Gemini extractor adapter (`api/gemini.py`) with prompt v1 (`prompts/v1/system.txt`), 20s timeout, bounded retries, one repair attempt, fallback model, and `POST /webhooks/leads` with dependency injection (`api/runtime.py`) returning 503 when `GEMINI_API_KEY` is missing. Added tests for Gemini parsing/repair/retry/fallback and API routes; `python -m pytest -q`: 46 passed. Real API/Supabase still unverified; accounts still none.
- **2026-12-28:** Session 3, Phase 2 harness: wrote frozen 36-case dataset (`eval/leads.jsonl`, 8 holdout, hand labels), eval runner/metrics/report (`eval/run.py`) with caching, dry-run pipeline execution, holdout aggregate-only reporting, latency and paid-price estimate; added Gemini usage tracking and source-only context; added `tests/test_eval.py` + usage test. `python -m pytest -q`: 54 passed. v1 baseline pending `GEMINI_API_KEY`; accounts still none.
- **2026-12-28:** Session 4, Phase 3 locally: added allowlisted SMTP sending (`api/mail.py`), IMAP reply polling/parsing (`api/replies.py`), `POST /tasks/tick` with reply processing + 24h clarification timeout (`api/tasks.py`), Cal.com webhook verification/idempotent booking handling (`api/calcom.py`), admin review claim/outcome routes (`api/review.py`, `api/index.py`), runtime wiring, and tests (`test_mail.py`, `test_tasks.py`, `test_api_phase3.py`). `python -m pytest -q`: 76 passed. Static web UI next; external accounts/Gemini/Supabase still pending.
- **2026-12-28:** Session 5, Phase 4 locally: added `DashboardService` (`api/dashboard.py`), admin lead list/detail/reply/tick/clock routes, `DemoClock` shared across pipeline/tasks/review, Pydantic view models, and static UI in `web/` (lead form, Instagram simulator, dashboard/search, lead detail/chat, human review queue, fast-forward/tick). Added `tests/test_api_dashboard.py` + `tests/test_web.py`; added configurable CORS for the static web origin (`CORS_ORIGINS`) with allowed admin header; `python -m pytest -q`: 83 passed. Verified `web/app.js` with `node --check` and ran headless Chrome QA (form/Instagram/dashboard/chat/review/fast-forward/tick, XSS rendering, mobile overflow) against the demo extractor + in-memory repo. Live Gemini/Supabase/deployment remains pending; accounts still none.

- **2026-12-28:** Completed web interface redesign QA and fixes: fixed lowercase DOM event binding (`key.slice(2).toLowerCase()`) and added `?api=` query parameter support in `web/js/core.js`, fixed missing `fill` imports in `web/js/pages/demo.js` and `web/js/pages/leads.js`, and fixed `timeEl(...)` template-string interpolation in `web/js/pages/conversations.js`. Verified all 10 console pages (`overview`, `leads`, `review`, `conversations`, `automation`, `analytics`, `evaluation`, `audit`, `settings`, `demo`), lead detail drawer, XSS safety, and mobile viewport (390x844) in headless Chrome with zero console `SEVERE` errors; `python -m pytest -q` passes 95 tests. Pending: commit/push and redeploy updated API + web to Vercel if desired.

- **2026-12-28:** Merged static `web/` console into FastAPI (`api/index.py` `StaticFiles` at `/`, `web/js/core.js` `DEFAULT_API_BASE = ""`, root `main.py` entrypoint, `vercel.json` pointing `functions` at `main.py`). Updated Vercel project `prewise-api` (`framework: "fastapi"`, `rootDirectory: null`) with GitHub `main` auto-deploy enabled. Verified `https://prewise-api.vercel.app/` serves the Operations Console (`200 OK`), `/health` returns `{"status":"ok"}`, and headless Chrome on the live site shows `API online` with 0 console `SEVERE` errors.
- **2026-12-29:** Completed security & eval audits (zero secrets in working tree/git history; `eval/leads.jsonl` labels unchanged since initial commit; `v2` few-shot overlap documented), added `eval/blind.jsonl` (`--blind` aggregate-only mode, `7/9` score on 10 uncontaminated cases), and added `tests/test_auth_routes.py` verifying 401/503 on all 16 protected `/admin/*` and `/tasks/tick` routes. Wrote `docs/workflow.md`, `docs/rubric.md`, `docs/prd.md`, `docs/reflection.md`, and `prompts/README.md`, and updated `README.md`. Added OpenRouter fallback (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL=openrouter/free`), `EMAIL_ALLOWLIST=*` wildcard support, lazy-loaded web pages with `Cache-Control` and fetch timeouts, route-specific email subjects + HTML booking cards, full-conversation multi-turn evaluation in `api/pipeline.py`, and Overview skeleton loading + stale-while-revalidate cache + scrollable review alerts. `python -m pytest -q`: **133 passed**; live deployment verified at `https://prewise-api.vercel.app/`.
- **2026-12-29:** Refreshed web console UI/UX (flat enterprise design system): rewrote `web/styles.css` tokens/layout/components, added collapsible icon sidebar (`[` shortcut, persisted in `localStorage` key `prewise_sidebar_collapsed`), topbar page icon + group eyebrow wired in `web/app.js`/`web/index.html`, and aligned chart palette in `web/js/charts.js`. No new dependencies/build step; `python -m pytest -q`: **133 passed**; JS syntax checked with `node --check`. Committed `07e24ef`, pushed to `main`, and verified Vercel auto-deploy live (`/health` 200, admin routes 200 with token, all console pages render with zero console exceptions).
- **2026-12-29:** Installed global OpenCode skills `design-taste-frontend` (Taste Skill, `C:\Users\Ramak\.agents\skills\design-taste-frontend`) and `impeccable` (`C:\Users\Ramak\.config\opencode\skills\impeccable`); project-specific skills in `.opencode/skills/` unchanged.
- **2026-12-29:** Started console performance + theme refresh: added `supabase/migrations/0003_dashboard_aggregates.sql` (indexes + `dashboard_snapshot` RPC, service-role only), snapshot paths in `api/analytics.py`/`api/supabase_repository.py` with in-memory fallback, batched review queue (`api/review.py`), `AdminCacheMiddleware` ETag + private cache headers (`api/index.py`); frontend response cache/dedupe, skeleton rows/page skeletons, race guards, refresh cache clear, theme toggle persisted under `prewise_theme`, semantic dark-theme tokens (`web/styles.css`, `web/index.html`, `web/app.js`), chart colors switched to CSS tokens. `python -m pytest -q`: **137 passed**; JS syntax OK (14 files). Migration `0003` applied via Supabase MCP to project `auuzgikiohdoepkkcfbf` and verified (function exists, 6 indexes, both RPC shapes OK). Committed as `db9b326` (performance/theme) and `329f5c8` (neutral black dark palette); pushed to `main`, web tests **6 passed**.
- **2026-12-29:** Audited `AI_Engineer_Assignment_Lead_Automation_Candidate.pdf` against the repo. Core workflow/reliability/guardrails/eval harness and public deployment are complete. Updated `docs/prd.md` (automated vs human responsibilities, success metrics, risks), `docs/evaluation.md` (per-class precision/recall for v1/v2, holdout aggregate tables, Hot-recall protection), `docs/reflection.md` (cost/latency and next steps), and synced README/User_Action/PROJECT_CONTEXT for migration 0003, test count, and Cal.com-only pending verification. Remaining before submission: record 3–5 min demo video, verify Cal.com `BOOKING_CREATED` webhook, rotate exposed Vercel token, final live link check, and commit/push the doc updates if approved.
- **2026-12-29:** Added logo/icon integration from `assets/image.png` (`web/assets/` + `web/site.webmanifest`, favicon/apple-touch/192/512 icons, sidebar logo), fixed SVG sidebar icon rendering in `web/js/core.js`, and removed the admin-token gate so the reviewer console and `/admin/*` routes are open on synthetic demo data (`ADMIN_TOKEN` removed from code/docs/env; `/tasks/tick` still requires `CRON_SECRET`, Cal.com webhook still requires its signature). Updated tests/docs and verified `node --check` + `python -m pytest -q`: **110 passed**. Committed `546926d` and pushed to `main`.
- **2026-12-29:** Fixed post-deploy console load failures caused by stale cached JS modules (`core.js` cached from the admin-token version with new page modules ? endless `Could not load this view` / Retry): versioned all ES module/CSS entry URLs (`?v=20261229a`) and set `Cache-Control: no-cache` in `vercel.json`; `node --check` and `python -m pytest -q` still pass **110**. Committed `fb8504d` and pushed to `main`; all 10 live views verified in fresh Chrome. Use the root URL `https://prewise-api.vercel.app/` (hash routes like `/#/leads`); legacy `prewise-web` is not the console.
- **2026-12-29:** Refreshed `graphify-out/` knowledge graph after the latest code/docs changes: **1396 nodes, 3020 edges, 83 communities** (`graph.json`, `graph.html`, `GRAPH_REPORT.md`, `manifest.json` updated); stale admin-token test nodes removed.
