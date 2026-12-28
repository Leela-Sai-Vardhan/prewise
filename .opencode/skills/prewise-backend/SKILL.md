---
name: prewise-backend
description: FastAPI and Python backend development for Prewise lead automation. Use when creating or modifying API endpoints, lead ingestion, webhook processing, qualification workflows, email/IMAP integrations, Pydantic validation, retries, timeouts, error handling, or backend tests under api/, tests/, requirements*.txt, or vercel.json.
---

# Prewise Backend

## Purpose

Build and maintain the FastAPI backend for the Prewise lead-automation workflow with clean separation between HTTP routes, Pydantic validation, workflow logic, and adapters. Keep the service small, testable, idempotent, and safe for Vercel serverless limits.

## Activate this skill when

- Creating or modifying any route in `api/`.
- Implementing lead ingestion from the website or Instagram-style payloads.
- Implementing webhook processing, de-duplication, idempotency, state transitions, or routing actions.
- Adding LLM-extraction orchestration, retries, repair prompts, fallbacks, or error-queue handling.
- Implementing Gmail SMTP, IMAP reply polling, Cal.com webhook handling, or `/tasks/tick`.
- Adding or changing Pydantic models, error responses, logging, or backend tests.

Pair with `prewise-database` for schema or repository changes, `prewise-guardrails` for messages/prompts/routing/sending, `prewise-evaluation` for scoring or prompt comparisons, and `prewise-frontend` when changing the API contract used by the UI.

## Read before working

1. `PROJECT_CONTEXT.md` — current phase, locked decisions, account status, progress log.
2. `Project_Instruction.md` — standing rules, test rules, secrets policy.
3. `Prewise_Implementation_Plan.md` — workflow diagram, reliability rules, schedule.
4. `README.md`, `.env.example`, `vercel.json`.
5. `api/`, `tests/`, `supabase/migrations/0001_init.sql`, and `prompts/` if present.
6. `PROJECT_CONTEXT.md` progress log must be updated after meaningful work.

## Workflow

1. Read the relevant files above and identify the current phase. Do not build ahead of locked decisions or alter unrelated modules.
2. Define request, response, and internal data shapes with Pydantic in `api/schemas.py` or a focused schema module. Reject invalid input at the trust boundary.
3. Keep routes thin in `api/index.py`: parse input, call workflow logic, return a response. Put business logic in separate modules such as `api/pipeline.py`, `api/scoring.py`, `api/state.py`, and adapters in dedicated modules.
4. Make dependencies injectable: clock, repository, LLM extractor, mail sender, and HTTP clients. Tests must run without network, real email, or real Supabase.
5. Make webhook processing idempotent before any side effect: record the event by its unique idempotency key, and return a safe result for duplicates. Use a unique `send_key` for outbound messages so retries cannot double-send.
6. Enforce state changes through the Python transition table. Never accept a client-supplied status or trust an LLM to change status.
7. Handle failures explicitly: request validation, timeouts, bounded retries with backoff, one repair attempt for malformed LLM output, model fallback, then error queue plus human handover. Do not swallow exceptions or return 200 for failed processing.
8. Protect sensitive endpoints: admin routes require `ADMIN_TOKEN`; `/tasks/tick` requires `CRON_SECRET`; `/health` stays public. Mask email and phone in logs and audit input.
9. For real email sends, check `EMAIL_ALLOWLIST`, opt-out status, status rules, and the automated-message limit immediately before sending. Non-allowlisted recipients are logged as simulated, never sent.
10. Add or update tests in `tests/`. Run `python -m pytest -q` and the relevant direct self-check. Do not claim success without command output.
11. Append a concise entry to `PROJECT_CONTEXT.md` progress log and update status if the phase changed.

## Technical rules and restrictions

- Stack is FastAPI + Pydantic on Vercel with Supabase Postgres. Use existing dependencies in `requirements.txt`; do not add a library for a few lines of code.
- Keep business logic out of API routes. No new architecture framework, agent framework, or speculative abstraction.
- Every external request has a timeout. Keep per-request work bounded for Vercel function duration; long or retried work can be queued and drained by `/tasks/tick`.
- Use an injectable clock for all waits, follow-up timing, and no-reply timeouts. Never sleep for 24 hours in code or tests.
- The LLM only extracts, classifies, and drafts one constrained line. Scoring, routing, status, message limits, opt-out, and sending decisions stay deterministic in Python.
- Never expose `.env`, keys, tokens, passwords, service-role keys, or raw PII. Read config from environment variables and keep `.env.example` names only.
- Keep inbound and outbound message bodies escaped where rendered; never interpolate untrusted text into SQL or shell commands.
- Do not change the database schema inside backend code without a migration from `prewise-database`.
- Preserve existing working API contracts unless the task explicitly changes them; tell the frontend skill when a contract changes.
- No unrequested code comments. Use docs and README for explanations.

## Testing requirements

- Add a small pytest test for every changed branch, parser, idempotency path, retry fallback, validation failure, state transition, or security rule.
- Use fake extractor, fake clock, in-memory repository, and fake mail sender. Never call real LLM, Gmail, Cal.com, or Supabase in unit tests.
- Cover duplicate webhook handling: second call creates no new event processing, lead, or outbound message.
- Cover failure paths: malformed LLM output triggers repair/fallback/error queue; DB or mail failure does not lose the lead.
- Cover opt-out and allowlist checks immediately before send.
- Run `python -m pytest -q`. If adding an endpoint, verify `/health` style route access with the current httpx ASGI transport test pattern; do not rely on an old Starlette `TestClient(app)` API if local versions differ.
- Report test output in the handoff. If tests are missing, say what remains.

## Common mistakes to avoid

- Putting qualification, scoring, or routing logic directly inside a route handler.
- Creating a lead or sending an email before checking idempotency.
- Letting the LLM output directly set `status`, `score`, `route`, or `owner`.
- Unbounded retries that exceed the Vercel request timeout.
- Sleeping in tests for timeout behavior instead of injecting a clock or fast-forward.
- Logging raw emails, phone numbers, prompts with secrets, or API keys.
- Sending real email to non-allowlisted addresses or forgetting the pre-send opt-out check.
- Editing migrations or schema from this skill; coordinate with `prewise-database`.
- Adding a dependency, framework, or file that the task does not need.
- Claiming tests passed without running them.

## Related files to inspect

- `PROJECT_CONTEXT.md`
- `Project_Instruction.md`
- `Prewise_Implementation_Plan.md`
- `README.md`
- `api/index.py`
- `api/schemas.py`
- `tests/test_health.py`
- `supabase/migrations/0001_init.sql`
- `.env.example`
- `vercel.json`
- `requirements.txt`, `requirements-dev.txt`
