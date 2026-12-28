# User Action Items

Things only you can do (accounts, secrets, approvals). Never paste secrets into chat; put them in `.env` locally and Vercel env vars later.

## Done

- [x] **Gemini API key:** live calls verified with `gemini-3.5-flash-lite` (fallback `gemini-3.5-flash`).
- [x] **Supabase project:** project created; migrations `0001_init.sql` + `0002_workflow_fields.sql` applied; RLS verified; `SupabaseRepository` live-verified; scheduler `prewise-tick` active and tested; smoke rows truncated for a clean demo database.
- [x] **Vercel deploy:** unified web console + API live at https://prewise-api.vercel.app (same-origin, auto-deployed from `main`); env vars, live health/ingest/tick, duplicate idempotency, and browser dashboard QA passed.
- [x] **GitHub:** PUBLIC repo https://github.com/Leela-Sai-Vardhan/prewise ; `main` pushed at commit `6485ddc`; secret scan clean.
- [x] **Prompt evaluation:** v1 vs v2 complete (`docs/evaluation.md`); v2 is production default; 85 tests pass.
- [x] **Assumptions/disclosure draft:** scoring, confidence, guards, routing, limits, and AI-assistant disclosure are documented in `README.md`; review before submitting.

- [x] **Bot Gmail & allowlist:** `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, and `EMAIL_ALLOWLIST` configured (default-deny allowlist for test addresses).
- [x] **Cal.com & webhook:** free 30-minute event type (`CALCOM_EVENT_URL`) and webhook (`CALCOM_WEBHOOK_SECRET` pointing to `https://prewise-api.vercel.app/webhooks/calcom`) configured.

## Pending verification (optional / before submission)

- [ ] **Verify SMTP/IMAP:** send a test lead to an allowlisted address and confirm outbound SMTP + IMAP reply polling work from Vercel. If SMTP is blocked from Vercel, tell me and I will switch sending to Gmail API over HTTPS.
- [ ] **Verify Cal.com webhook:** book a test slot via `CALCOM_EVENT_URL` and confirm `BOOKING_CREATED` delivery updates the lead to `Handed Over`.

## Before submission

- [ ] Review and defend assumptions in `README.md` (scoring, confidence, guards, routing, limits, timeout, park/nurture).
- [ ] Confirm ownership of design decisions and update the AI-assistant disclosure in `README.md` if any other AI tools were used.
- [ ] Record the 3-5 minute demo video (hot, warm, cold, adversarial, human review/demo clock).
- [ ] **Rotate the Vercel token** that was exposed once in local CLI error output; update local `.env` only if another deploy is needed.
- [ ] Final submission-day check on the live links; add one clean demo lead if the demo needs persisted data.
- [ ] Tell me if the deadline remaining in `PROJECT_CONTEXT.md` needs updating.

## Local `.env` names (from `.env.example`)

Runtime: `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `PROMPT_VERSION`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `ADMIN_TOKEN`, `CRON_SECRET`, `API_BASE_URL`, `APP_ENV`, `CORS_ORIGINS`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `SMTP_HOST`, `SMTP_PORT`, `IMAP_HOST`, `IMAP_PORT`, `EMAIL_ALLOWLIST`, `CALCOM_EVENT_URL`, `CALCOM_WEBHOOK_SECRET`.

Local provisioning only (never needed at runtime): `SUPABASE_ACCESS_TOKEN`, `VERCEL_TOKEN`, `SUPABASE_TEST_SCHEMA`.
