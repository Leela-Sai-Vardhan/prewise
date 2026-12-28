# Prewise Lead Automation — Workflow

## End-to-end flow

```mermaid
flowchart TD
  IG[Instagram Simulator / DM / Comment / Form] --> W[POST /webhooks/leads]
  WEB[Website Form] --> W
  W --> I{Seen idempotency key?}
  I -- yes --> X[Ignore duplicate event, return prior decision]
  I -- no --> N[Normalise contact & de-duplicate by email / phone / IG]
  N --> G{Code guards: opt-out, sensitive, injection}
  G -- opt-out --> O[Opted-out, final state, not scored]
  G -- clean or sensitive --> L[Gemini Extraction JSON + verbatim evidence]
  L -- fails after retries, repair, fallback --> E[Error queue + Handed Over to human]
  L --> V[Validate evidence substrings in code]
  V --> S[Deterministic Score & Confidence in code]
  S --> R{Route decision in code}
  R -- sensitive flag or confidence < 0.60 --> H[Handed Over to Human Review queue]
  R -- missing info & questions < 2 --> C[Ask 1-2 clarifying questions, status=Qualifying]
  C -- reply via chat or IMAP --> L
  C -- 24h timeout via /tasks/tick --> H
  R -- Hot + in_scope + reachable --> B[Booking conversation + Cal.com link, status=Follow-up Sent]
  R -- Warm --> F[Personalised follow-up, status=Follow-up Sent]
  R -- Cold or disqualified --> P[Nurture / park, status=Nurture]
  B -- Cal.com BOOKING_CREATED webhook --> H
```

## Control boundaries

- **LLM boundary (`api/gemini.py`, `prompts/v2/system.txt`):** The LLM only reads the untrusted message as delimited data and outputs structured JSON (`service_fit`, `budget`, `timeline`, `decision_maker`, `company`, `location`, `spam`, `student`, `sensitive_flags`, `language`, `evidence`). It never computes scores, transitions status, or chooses routes.
- **Deterministic code (`api/guards.py`, `api/scoring.py`, `api/state.py`, `api/pipeline.py`):**
  - **Idempotency & De-duplication:** Events deduplicate on `source` + `source_event_id` (or payload hash). Leads merge on normalized email (preserving `+tags`), E.164 phone, or lowercase `@ig_handle`.
  - **Guards:** Opt-out patterns move the lead immediately to final `Opted-out` without scoring. Sensitive patterns (`legal`, `complaint`, `abuse`, `wants_human`) are extracted and scored, then forced to `Handed Over` (skipping clarifying questions). Prompt injection phrases are logged as audit flags only.
  - **State Machine (`api/state.py`):** `TRANSITIONS` enforces valid status changes across `New`, `Qualifying`, `Scored`, `Follow-up Sent`, `Handed Over`, `Nurture`, `Closed`, and final `Opted-out`.
  - **Limits (`api/pipeline.py`, `supabase/migrations/0002_workflow_fields.sql`):** Max `4` outbound messages per lead, max `2` clarifying questions, `EMAIL_ALLOWLIST` default-deny on SMTP sends, and opt-out re-checked before every send.
  - **Scheduler & Clock (`api/tasks.py`, `api/runtime.py`):** Supabase `pg_cron` + `pg_net` calls `POST /tasks/tick` every 5 minutes (protected by `X-Cron-Secret`) to poll IMAP replies and escalate clarifying threads past 24 hours. `DemoClock` allows fast-forwarding simulated time in local/demo runs.
