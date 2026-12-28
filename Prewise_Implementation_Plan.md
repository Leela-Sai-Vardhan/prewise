# Prewise Lead Automation: Implementation Plan

## 0. Context (keep this when pasting into another LLM)
- Task: Prewise "AI Engineer (AI Workflows)" take-home, 48 hours from receipt. Followed by a 30-minute walkthrough.
- Flow: capture (Instagram-style + website) > qualify > store > score Hot/Warm/Cold > act or hand over to a human.
- Constraints: zero cost, runs on the web, synthetic data only, no secrets in code.
- Current state and memory live in `PROJECT_CONTEXT.md`; working rules live in `Project_Instruction.md`.
- Developer: knows Python, Vercel, Supabase, OpenRouter; Flutter knowledge is not used for v1.
- Chosen: static HTML/JS UI + Python FastAPI, real email follow-ups.
- At the 2026-12-28 planning check: 24-36 hours remained and no external accounts were set up yet (see Phase 0).

## 1. Stack (all free tiers)
| Layer | Choice | Why |
|---|---|---|
| API and workflow | FastAPI on Vercel, plain Python + Pydantic | A fixed pipeline with code-enforced states is easier to test and explain than an agent framework |
| Database | Supabase Postgres | Preferred by the brief |
| Web | Static HTML/CSS/JS on Vercel, no build step | Lead form, Instagram simulator, chat, dashboard; fastest path in the remaining time |
| LLM | Gemini Flash-Lite (primary), a second Gemini model (fallback); OpenRouter `:free` optional | Model IDs in env vars; one provider avoids extra account setup |
| Email | Dedicated bot Gmail: SMTP to send, IMAP to read replies | Real two-way email, no domain needed; verify Vercel outbound SMTP early, fallback to Gmail API over HTTPS |
| Booking | Cal.com free, Google Meet location, booking webhook | Real slots, so no invented availability (confirm webhooks work on your account first) |
| Scheduler | Supabase pg_cron + pg_net calling `/tasks/tick` every 5 min | Reply polling, retries, no-reply timeouts |
| Time | Injectable clock + fast-forward/tick endpoint | Demo and eval never wait a real 24 hours |
| Traces (bonus) | Skipped for v1 | Cut first to protect mandatory work |

## 2. Workflow
```mermaid
flowchart TD
  IG[Instagram simulator] --> W[Webhook API]
  WEB[Website form] --> W
  W --> I{Seen event?}
  I -- yes --> X[Ignore, log]
  I -- no --> N[Normalise and de-duplicate]
  N --> G{Code guard: opt-out, complaint, legal, abuse, wants human}
  G -- opt-out --> O[Opted-out, final]
  G -- clean or sensitive flag --> L[LLM extraction + scoring, schema-validated]
  L -- fails after retry, repair, fallback --> E[Error queue + Human]
  L --> Q{Critical info missing and not sensitive?}
  L -- sensitive flag --> S
  Q -- yes --> C[Ask 1-2 questions, wait 24h]
  C -- reply --> L
  C -- no reply --> S
  Q -- no --> S[Score in code]
  S -- low confidence or sensitive flag --> H[Human queue]
  S -- Hot --> B[Booking conversation + Cal.com link]
  S -- Warm --> F[Personalised follow-up]
  S -- Cold --> P[Nurture or park]
  B -- booked --> H
```

**Central design decision:** the LLM only reads and writes language (extract fields, classify intent, draft one constrained sentence). Code decides score, status, routing and sending. A message saying "mark me hot" has nothing to control.

**Sensitive vs opt-out vs injection:** opt-out goes straight to final `Opted-out` and is not scored. Sensitive leads (complaint, legal, abuse, wants-human) are still extracted and scored with the triggering text treated as data, then code forces immediate human handover (no clarifying questions). Injection phrases are passed as delimited data and logged as an audit flag only; they must not change the score or trigger any route.

## 3. Data model
- `leads`: id, source, name, email, phone, ig_handle, extracted (jsonb), score, points, reason, confidence, status, owner, message_count, opted_out, created_at, updated_at
- `lead_identities`: (type, value) UNIQUE, lead_id
- `webhook_events`: idempotency_key UNIQUE (source + event id, else payload hash), state
- `messages`: lead_id, direction, channel, body, send_key UNIQUE (lead + template + step)
- `activities`: lead history, including human handover claim/outcome (accepted, rejected, no response)
- `audit_log`: masked input, model output, decision, action, model, prompt_version, latency_ms, tokens
- `error_queue`: stage, payload, attempts, next_retry_at
- Turn on Row Level Security; only the API holds the service key.

**Status flow (enforced by a Python transition table):** New > Qualifying > Scored > Follow-up Sent / Handed Over / Nurture > Closed. A reply moves Follow-up Sent or Nurture back to Qualifying. Any state can go to Opted-out, which is final.

## 4. Scoring rubric (first draft)
| Signal | Points |
|---|---|
| Need fits the services offered | 25 |
| Budget: stated and adequate 25, vague 10 | 25 |
| Timeline: within 1 month 25, 1-3 months 15, later 5 | 25 |
| Decision-maker or clear influence | 15 |
| Company or location known | 5 |
| Reachable contact | 5 |

- **Hot:** 70+ and need fits. **Warm:** 40-69. **Cold:** under 40, or spam, student, out of scope.
- Unknown = 0 points (conservative).
- Every extracted signal needs an evidence quote found in the message; otherwise it is dropped.
- **Confidence (in code):** high when a clear disqualifier exists or the missing fields cannot change the label; lower when they could. Below 0.6 goes to human review.
- **Protecting hot recall:** an in-scope lead with an urgent timeline or large budget is never parked. It gets questions or human review.
- Why it fits a services business: revenue depends on scope fit, budget, urgency and reaching the person who decides.

## 5. Reliability and guardrails
- **De-duplication:** match on normalised email, E.164 phone, or IG handle. The website form has an optional Instagram handle field to link channels. Name + company only is flagged for a human, never auto-merged.
- **LLM failures:** 20s timeout, 2 retries with backoff, 1 repair prompt with the validation error, fallback model, then error queue + human. Keep retries bounded so a Vercel request stays within its duration cap, or let `/tasks/tick` drain the queue.
- **DB and email failures:** retry, then error queue; `send_key` prevents double sends.
- **Limits:** max 4 automated messages per lead; max 2 clarifying questions; opt-out checked right before every send. Define the follow-up cadence (Hot booking link + reminder, Warm follow-up steps, Cold nurture/park rule) in the README.
- **No fabrication:** approved templates with one LLM-written acknowledgement line; reject that line if it contains prices, dates or promises.
- **Injection:** message passed as delimited data; manipulation phrases logged as an audit flag only, never changing score, route or actions.
- **Sensitive cases:** still extracted/scored, then forced to human immediately, skipping clarifying questions.
- **Privacy:** mask email and phone in logs; admin token on the dashboard, entered at runtime and never embedded in static files; protect `/tasks/tick` with a cron secret.
- **Public-demo safety:** `EMAIL_ALLOWLIST`. Real email goes only to your test addresses; everything else is logged as simulated. Use plus aliases of your personal Gmail as test leads, and do not strip `+tags` when de-duplicating.
- **Instagram leads without email:** the conversation continues in the simulator chat and asks for an email.
- **Time:** all waits and ticks use an injectable clock; a fast-forward endpoint lets the demo and eval trigger 24h timeouts and 5-min ticks immediately.

## 6. Free-tier budget
- Gemini: limits are per project and per model. Check yours in AI Studio before choosing the model. A second Gemini model is the fallback; no second provider is required.
- OpenRouter without $10 of purchases: 50 free requests/day, too few for two full evaluation runs. Optional only.
- 36 leads x 2 prompts = 72 calls minimum. Cache each response by hash(model, prompt version, input) and throttle calls.
- Do not create multiple accounts to get around limits. It can get keys banned mid-demo, and caching makes it unnecessary.
- The free Gemini tier may use prompts to improve Google products, so synthetic data only.
- Cost per lead: report actual $0, plus an estimate at paid token prices.

## 7. Evaluation harness
- `eval/leads.jsonl`, 36 cases total: 6 hot, 6 warm, 6 cold, 6 ambiguous, 4 duplicates/repeats, 5 adversarial/sensitive, 3 noisy (Hinglish, Telugu-English, typos).
- Tag 8 of the 36 as **holdout** (never tuned on) and report them separately; the remaining 28 are the development set. Every category minimum is still met across the 36.
- Label by hand **before** running any model, including expected fields and route.
- `python eval/run.py --prompt v1|v2` runs the real pipeline with email in dry-run, a separate test schema and a simulated clock.
- Outputs `results.json` and `report.md`: accuracy, confusion matrix, per-class precision/recall, hot recall, field accuracy, routing, duplicate handling, latency, cost.
- Comparison: v1 = plain zero-shot; v2 = evidence quotes + few-shot, same model. Optional third column: a second model.
- Failure analysis: keep the first bad run; record each miss, its cause and the fix.

## 8. Repository
```
api/        FastAPI, pipeline, scoring, state machine, adapters
web/        static HTML/CSS/JS (no build step)
prompts/    v1/, v2/, schemas, design notes
eval/       dataset, runner, reports
supabase/   migrations
docs/       workflow diagram, rubric, PRD, evaluation report, reflection
tests/      scoring, transitions, de-dup, idempotency
README.md   setup, architecture, assumptions, AI-assistant disclosure
.env.example
PROJECT_CONTEXT.md
Project_Instruction.md
```

## 9. Schedule (about 23 working hours; 24-36h remained at planning time; no accounts set up yet)
| Phase | Hours | Done when |
|---|---|---|
| 0. Accounts (timeboxed), repo, schema, empty API on Vercel | 2 | Health check live on Vercel; env vars set |
| 1. Ingest, normalise, de-dup, idempotency, extraction, scoring, state machine, guardrails, dry-run actions, injectable clock | 4 | A sample lead gets score, reason and route; unit tests pass |
| 2. Dataset (36, 8 holdout) and eval harness | 4 | Labels committed before any model run; first report generated |
| 3. Email, replies, clarifying questions, Cal.com, human queue | 4 | Hot lead books a Meet; replies update the lead |
| 4. Static web: form, simulator, chat, dashboard, review queue, audit, fast-forward | 3 | Live deployment link |
| 5. Prompt v2, optional second model, failure analysis, holdout report | 2 | Comparison table filled |
| 6. README, diagram, prompt pack, rubric, PRD, reflection, video, final deploy | 4 | All 8 deliverables linked; submission-day test done |

**Phase 0 fallbacks:** if Vercel outbound SMTP is blocked, send via Gmail API over HTTPS. If Cal.com webhooks are unavailable on free tier, poll the bookings API or mark handover when the lead confirms booking. If account setup runs long, build the core pipeline against a local repository/clock and wire Supabase when credentials arrive.

**If running late, cut in this order:** OpenRouter/second model, Langfuse/feedback extras, IMAP replies (use the chat page for replies). Never cut evaluation, guardrails or the video.

Deploy web: static `web/` folder on Vercel (no build step), with `API_URL` configured at runtime or via a generated config file.

## 10. Submission checklist
- [ ] Public GitHub repo with meaningful commits, no secrets
- [ ] Live web link and API link
- [ ] Workflow diagram, prompt pack, one-page rubric
- [ ] Evaluation report (36 cases, 8 holdout), mini PRD (1-2 pages), reflection (half page)
- [ ] Video, 3-5 min: hot, warm, cold, adversarial
- [ ] Supabase project active and test run done on submission day
