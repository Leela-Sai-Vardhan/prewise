# Reflection — Prewise Lead Automation

## What worked well

- **Code over prompt for control:** Restricting Gemini to structured JSON extraction with verbatim evidence quotes (`validate_extraction` in `api/scoring.py`) kept scoring, state transitions (`api/state.py`), message limits, and opt-outs completely deterministic. Prompt injections in lead messages are logged as audit flags and cannot alter scores or routes.
- **Frozen evaluation before prompt tuning:** Committing the 36-case `eval/leads.jsonl` (with 8 holdout cases) before running models exposed real failure modes in `v1` (28/35 score accuracy, 30/36 routing accuracy), which `v2` resolved (35/35 score, 36/36 routing, 98.6% field accuracy).
- **Same-origin static console:** Serving `web/` directly from FastAPI (`main.py` + `api/index.py`) eliminated CORS friction, kept the frontend build-free with XSS-safe DOM helpers (`textContent` only), and allowed single-project GitHub auto-deployment on Vercel.

## Challenges & honest limitations

- **Model availability & serverless packaging:** Retired Gemini 2.5 model IDs initially returned 404s until switched to `gemini-3.5-flash-lite` / `gemini-3.5-flash`. On Vercel, deploying with `rootDirectory` set to `api` broke `from api.*` imports until fixed with a root `main.py` entrypoint.
- **Prompt v2 few-shot overlap:** Auditing `prompts/v2/system.txt` against `eval/leads.jsonl` showed that while the 8 holdout cases had zero exact/high-similarity overlap, 6 development cases overlapped with v2's few-shot examples. Adding `eval/blind.jsonl` provides an uncontaminated blind check with zero tuning on it.
- **In-process `DemoClock`:** Fast-forward time simulation is in-memory per serverless worker, which is deterministic locally or on a warm instance but not persisted across cold starts (production scheduling uses Supabase `pg_cron`).

## Cost and latency

- **Measured evaluation cost and latency:** prompt v2 averaged **5.0 seconds per lead** (development p95 9.5s, max 10.3s) over 38 Gemini calls, using about 82k input and 9k output tokens. Actual API cost was **$0.00** on the free tier; at the stated paid-price assumption ($0.10/1M input, $0.40/1M output), the estimate was **$0.0119 for the run / $0.00033 per lead**. These are cached-run measurements and use the real pipeline in dry-run mode, so live Vercel latency, cold starts, retry overhead, and provider quota throttling are not included.
- **Why this fits the use case:** sub-cent per-lead inference is negligible for a services business, and a 20-second timeout with bounded retries plus a fallback model keeps a single slow provider call from blocking forever. The architecture deliberately spends one extraction call per qualification instead of running multiple agent loops, trading some extraction richness for predictable latency and cost.

## What I would do next

- Add persisted `DemoClock` offset in Postgres if serverless cold starts affect multi-step timeout demos, add shared webhook secret verification on `POST /webhooks/leads` before non-synthetic traffic, and add range pagination to `SupabaseRepository.list_leads` if lead volume grows beyond 1,000 rows.
- Once real traffic exists, track speed-to-lead, human handover acceptance, and human score corrections in the console; use those outcomes to recalibrate confidence thresholds and review a small sample regularly.
- Verify the Cal.com booking webhook in the live demo and add durable observability/tracing before scaling beyond the synthetic demo.
