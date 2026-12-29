# Project_Instruction.md — Read Before Any Execution

This file holds standing instructions and working preferences for this project. Read it (and `PROJECT_CONTEXT.md`) at the start of every session. Update it whenever the user states a new preference or an execution changes an important assumption.

## Read order

1. `PROJECT_CONTEXT.md` — current state, locked decisions, account status, progress log
2. `Project_Instruction.md` — this file, rules and preferences
3. `graphify-out/GRAPH_REPORT.md` — persistent knowledge graph memory (query `graphify-out/graph.json` before broad exploration)
4. `Prewise_Implementation_Plan.md` — full plan (aligned with locked decisions)
5. `README.md` — setup and run instructions
6. `AI_Engineer_Assignment_Lead_Automation_Candidate.pdf` — the original brief

## Standing rules

- **Update memory:** after every meaningful execution, append to the progress log in `PROJECT_CONTEXT.md` and update any changed status/decisions. If a preference changes, edit this file too. After structural code or doc changes, refresh the knowledge graph via `/graphify . --update` so `graphify-out/graph.json` and `graphify-out/GRAPH_REPORT.md` stay current.
- **Keep it organized:** small, clean modules; one concern per file; no speculative abstractions; no boilerplate "for later".
- **No secrets:** never write keys, tokens, app passwords, or service-role keys into code, docs, shell history, or git. Use `.env` locally and Vercel env vars in production; `.env.example` documents names only.
- **Zero cost:** free tiers only. No paid services, no extra accounts to bypass limits.
- **Synthetic data only:** never send real people's data through LLM or email.
- **Email safety:** `EMAIL_ALLOWLIST` controls real sends; everything else is logged as simulated. Use plus-aliases of test addresses; do not strip `+tags` when de-duplicating.
- **Code over prompt for control:** code decides score, status transitions, routing, message limits, opt-out, and sending. LLM only extracts/classifies/drafts one constrained line.
- **Status transitions:** enforced by a Python transition table; never trust a prompt or client to change state.
- **Tests before claims:** run the relevant check after every non-trivial change. Every branch/parser/money/security path gets one small runnable check (assert-based self-check or tiny test). No test frameworks unless already part of the project.
- **No unrequested comments** in code. Keep README/docs for explanations.
- **Git:** never commit unless the user explicitly asks. When asked, check `status`/`diff` first, stage only intended files, write a meaningful message, never commit secrets.
- **UI:** static HTML/CSS/JS, no build step, no Flutter.
- **Evaluation discipline:** hand-label the 36 leads (8 holdout) before running any model; never tune on holdout; keep the first bad run; report holdout separately; compare v1 vs v2 on identical data.
- **Assumptions:** any open choice (thresholds, timing, message limits) must be written and defended in the README.
- **AI disclosure:** keep README's AI-assistant disclosure current.
- **Shortcuts:** mark any deliberate corner-cut with a `ponytail:` comment naming the ceiling and upgrade path.
- **Time discipline:** if late, cut in this order: OpenRouter/second model → Langfuse/feedback extras → IMAP replies (use chat page). Never cut evaluation, guardrails, or the demo video.

## Current preferences (locked)

- Stack: FastAPI + Pydantic on Vercel; Supabase Postgres; static HTML/CSS/JS on Vercel.
- LLM: Gemini primary, second Gemini model fallback; OpenRouter optional.
- Eval: 36 total (6 hot, 6 warm, 6 cold, 6 ambiguous, 4 duplicates, 5 adversarial/sensitive, 3 noisy), 8 tagged holdout.
- Email: bot Gmail SMTP send + IMAP read replies; allowlist default-deny.
- Booking: Cal.com free + Google Meet + webhook.
- Scheduler: Supabase `pg_cron` + `pg_net` → `POST /tasks/tick` every 5 min.
- Human handover: minimal review queue with claim + outcome (no charts/Langfuse/real IG/WhatsApp in v1).
- Time simulation: injectable clock + fast-forward/tick endpoint.
- Sensitive leads are still scored (trigger text treated as data) and routed to human; opt-out goes to `Opted-out`; injection flags are audit-only.
- Gemini + Supabase service-role credentials exist in local `.env` (never committed); Supabase migrations and Vercel/GitHub deployment are user-assisted.

## Execution log

- **2026-12-28:** Session 1. Analysed brief vs plan, locked decisions, created `PROJECT_CONTEXT.md` + `Project_Instruction.md`, started Phase 0 skeleton. Confirmed local Python/FastAPI/Node tooling; `gh` and Vercel CLI not authenticated; pytest/supabase-py not installed.
- **2026-12-28:** Session 2. Added project OpenCode skills/guide. Built Phase 1 core pipeline with in-memory repository and dry-run routing; added Gemini extractor adapter + prompt v1 and `POST /webhooks/leads`; 46 tests pass. No application source outside `api/`, `prompts/`, `tests/`, `supabase/migrations/`, and docs was changed.
- **2026-12-28:** Session 3. Added frozen 36-case dataset (`eval/leads.jsonl`, 8 holdout) and eval runner/report (`eval/run.py`), Gemini token/usage tracking, and eval tests; 54 tests pass. v1 baseline blocked on `GEMINI_API_KEY`; accounts still none.
- **2026-12-28:** Session 4. Implemented Phase 3 locally: email allowlisted SMTP send, IMAP reply polling, clarification timeout tick, Cal.com webhook, human review queue + admin routes, runtime wiring; 76 tests pass. Phase 4 static web UI is next; accounts still none.
- **2026-12-28:** Session 5. Implemented Phase 4 locally: `DashboardService` + admin lead list/detail/reply/tick/fast-forward routes, shared `DemoClock`, static `web/` UI (lead form, Instagram simulator, dashboard, detail/chat, review queue, demo controls), `tests/test_api_dashboard.py`, `tests/test_web.py`; configurable CORS (`CORS_ORIGINS`) for the static web origin; 83 tests pass. Verified JS syntax via `node --check` and ran headless-Chrome QA with demo extractor + in-memory repo (XSS-safe rendering, mobile layout, form/Instagram/chat/review/clock/tick flows). Live Gemini/Supabase/deployment and accounts remain pending.

- **2026-12-28:** Session 6. Live Gemini smoke passed after switching retired `gemini-2.5-*` models to `gemini-3.5-flash-lite` / `gemini-3.5-flash` with the real key. Preserved the failed model-unavailable v1 run under `eval/archive/`, reran v1 (28/35 score, 30/36 routing), created prompt v2 (clearer boundaries + few-shot, production default via `PROMPT_VERSION=v2`), and reran: 35/35 score, 36/36 routing, field accuracy 98.6%, mean latency ~5.0s; results documented in `docs/evaluation.md`. Added `SupabaseRepository` over PostgREST with fake-PostgREST round-trip/error tests; runtime auto-selects it when `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` are set; 85 tests pass. User approved GitHub commit/push once verified and will add Supabase PAT + Vercel token to `.env`; migrations/deploy still pending.
- **2026-12-28:** Session 7. Applied Supabase migrations `0001` + `0002` via Management API; verified RLS/401. Ran local live smoke with real Gemini + Supabase, then deployed API (`prewise-api`, https://prewise-api.vercel.app) and static web (`prewise-web`, https://prewise-web-delta.vercel.app); fixed `vercel.json` and added `maxDuration: 60`, `.vercelignore`, env vars including `PROMPT_VERSION=v2`, CORS origins. Verified live health, ingest, tick, duplicate-event idempotency, CORS preflight, and headless-Chrome dashboard load/detail with 0 console errors. Configured Supabase `pg_cron`/`pg_net` job `prewise-tick` (verified HTTP 200), truncated synthetic smoke rows for a clean demo DB, and rewrote final README/User_Action/PROJECT_CONTEXT docs. Pending: final tests, git commit/push, demo video; Gmail/Cal.com still optional/unconfigured; rotate exposed Vercel token.

- **2026-12-29:** Session 8. Finished Operations Console QA (fixed event listener casing, `?api=`, `fill` imports, `timeEl` rendering), merged `web/` into FastAPI (`main.py` + `api/index.py`) for same-origin Vercel auto-deploy at `https://prewise-api.vercel.app/`. Completed secret scan (clean), eval leakage audit + `eval/blind.jsonl`, auth tests (`tests/test_auth_routes.py`), and docs (`workflow.md`, `rubric.md`, `prd.md`, `reflection.md`, `prompts/README.md`, `README.md`). Added OpenRouter fallback, wildcard `EMAIL_ALLOWLIST=*`, lazy-loaded UI + Overview skeleton + scrollable review alerts, multipart HTML emails, and multi-turn inbound conversation evaluation; 133 tests pass.
- **2026-12-29:** Session 9. Refreshed console UI (flat theme, collapsible sidebar, chart palette), committed `07e24ef` and pushed to `main`; verified Vercel auto-deploy live. Installed global OpenCode skills `design-taste-frontend` (Taste Skill) and `impeccable`. Live check confirmed `/health` 200, admin routes 200 with token, and all console pages rendering with zero console exceptions. Refreshed graphify memory + md docs.