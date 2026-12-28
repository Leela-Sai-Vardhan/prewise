# User Action Items

Things only you can do (accounts, secrets, approvals). Never paste secrets into chat; put them in `.env` locally and Vercel env vars later.

## Done

- [x] **Gemini API key:** live calls verified with `gemini-3.5-flash-lite` (fallback `gemini-3.5-flash`).
- [x] **Supabase project:** project created; migrations `0001_init.sql` + `0002_workflow_fields.sql` applied; RLS verified; `SupabaseRepository` live-verified; scheduler `prewise-tick` active and tested; smoke rows truncated for a clean demo database.
- [x] **Vercel deploy:** API live at https://prewise-api.vercel.app ; web UI live at https://prewise-web-delta.vercel.app ; env vars, CORS, live health/ingest/tick, duplicate idempotency, and browser dashboard QA passed.
- [x] **GitHub approval:** repo `https://github.com/Leela-Sai-Vardhan/prewise.git` approved; remote/commit/push is the next step after final checks.
- [x] **Prompt evaluation:** v1 vs v2 complete (`docs/evaluation.md`); v2 is production default; 85 tests pass.
- [x] **Assumptions/disclosure draft:** scoring, confidence, guards, routing, limits, and AI-assistant disclosure are documented in `README.md`; review before submitting.

## Before real email (optional for demo)

- [ ] **Bot Gmail:** create/choose a dedicated Gmail account, enable 2FA, create an app password, add `GMAIL_ADDRESS` + `GMAIL_APP_PASSWORD` to `.env` and Vercel.
- [ ] **Email allowlist:** add `EMAIL_ALLOWLIST` with your own test addresses (plus-tags like `you+test1@gmail.com` are fine). Keep it default-deny; public demo must never email anyone else. Current behavior without these: messages are recorded as `simulated`, no real email sent.
- [ ] **Verify SMTP/IMAP:** confirm outbound SMTP works from Vercel. If blocked, tell me and I will switch sending to Gmail API over HTTPS.

## Before real booking (optional for demo)

- [ ] **Cal.com:** create a free 30-minute event type with Google Meet, add `CALCOM_EVENT_URL` to `.env` and Vercel.
- [ ] **Cal.com webhook:** create a webhook pointing at `https://prewise-api.vercel.app/webhooks/calcom`, add `CALCOM_WEBHOOK_SECRET` to `.env` and Vercel; verify `BOOKING_CREATED` delivery. Current behavior without these: booking starts without a live URL and webhook returns 503.
- [ ] If webhooks are unavailable on free tier, tell me; fallback is manual/booking-link confirmation.

## Before submission

- [ ] Review and defend assumptions in `README.md` (scoring, confidence, guards, routing, limits, timeout, park/nurture).
- [ ] Confirm ownership of design decisions and update the AI-assistant disclosure in `README.md` if any other AI tools were used.
- [ ] Record the 3-5 minute demo video (hot, warm, cold, adversarial, human review/demo clock).
- [ ] **Rotate the Vercel token** that was exposed once in local CLI error output; update local `.env` only if another deploy is needed.
- [ ] After commit/push: confirm the GitHub repo is public with meaningful commits and no secrets; run a final submission-day check on the live links and add one clean demo lead if needed.
- [ ] Tell me if the deadline remaining in `PROJECT_CONTEXT.md` needs updating.

## Local `.env` names (from `.env.example`)

Runtime: `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `PROMPT_VERSION`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `ADMIN_TOKEN`, `CRON_SECRET`, `API_BASE_URL`, `APP_ENV`, `CORS_ORIGINS`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `SMTP_HOST`, `SMTP_PORT`, `IMAP_HOST`, `IMAP_PORT`, `EMAIL_ALLOWLIST`, `CALCOM_EVENT_URL`, `CALCOM_WEBHOOK_SECRET`.

Local provisioning only (never needed at runtime): `SUPABASE_ACCESS_TOKEN`, `VERCEL_TOKEN`, `SUPABASE_TEST_SCHEMA`.
