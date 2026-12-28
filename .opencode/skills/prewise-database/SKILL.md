---
name: prewise-database
description: Supabase and PostgreSQL database development for Prewise. Use when creating or modifying schemas, migrations, SQL queries, indexes, constraints, Row Level Security, lead identity and duplicate detection, audit logs, activity records, messages, or error queues under supabase/ or backend repository code.
---

# Prewise Database

## Purpose

Evolve the Supabase Postgres schema and data-access code safely for the Prewise CRM. Preserve data integrity, enforce de-duplication and status constraints at the database boundary, and keep every public table protected by Row Level Security.

## Activate this skill when

- Creating or editing files in `supabase/migrations/`.
- Adding or changing tables, columns, constraints, indexes, triggers, or RLS policies.
- Implementing lead identity lookup, cross-channel de-duplication, or identity conflict handling.
- Changing queries for leads, messages, activities, audit log, or error queue.
- Adding scheduler SQL with `pg_cron` / `pg_net`, or diagnosing data-integrity issues.

Pair with `prewise-backend` whenever data-access code, Pydantic models, or API behavior changes. Pair with `prewise-guardrails` for audit logging, PII masking, and privacy requirements.

## Read before working

1. `PROJECT_CONTEXT.md` — locked data model, account status, progress.
2. `Project_Instruction.md` — privacy, secrets, testing, git rules.
3. `Prewise_Implementation_Plan.md` — sections 3, 5, 6, 9.
4. `supabase/migrations/0001_init.sql` — existing schema before any change.
5. `api/schemas.py`, `api/` repository/pipeline code, and `tests/` that exercise data.
6. `.env.example` for configuration names; never read or print `.env` or real credentials.

## Workflow

1. Inspect existing schema, constraints, indexes, and backend access patterns before writing SQL.
2. Create a new numbered migration in `supabase/migrations/` such as `0002_add_description.sql`. Never rewrite an already-applied migration; add a forward migration instead.
3. Design changes with explicit types, nullability, defaults, check constraints, and foreign keys. Use `timestamptz` for time, UUIDs for lead IDs, and `jsonb` for extracted data, signals, decisions, and payloads.
4. Preserve integrity: uniqueness for identity pairs, idempotency keys, and outbound `send_key`; checks for score, status, confidence range, and non-negative counters; cascading behavior chosen deliberately.
5. Add indexes for real query paths: lead status, creation time, normalized email/phone/Instagram handle, identities by lead, messages by lead and time, audit by lead, and due error-queue items.
6. Enable RLS on every new or changed public table. Provide no public policies; revoke access from `anon` and `authenticated`; keep the service-role key server-side only. Never disable RLS to make a query work.
7. Keep database constraints aligned with the Python transition table and scoring enums. If a new status or value is needed, update both sides together with `prewise-backend`.
8. De-duplication rules: normalize email lower-case, phone E.164, Instagram handle lower-case without `@`; do not strip plus-address tags. Match leads on any `(type, value)` identity. If identities point to multiple leads, flag for human review rather than auto-merging; never auto-merge on name or company alone.
9. For scheduler SQL, keep API URL and secrets out of source; configure them through Supabase Vault or project settings and protect `/tasks/tick` with `CRON_SECRET`.
10. Validate with SQL smoke checks on a test schema or local Supabase if available. Run `python -m pytest -q` after data-access changes. Where migration execution is not possible in the current environment, state that clearly.
11. Update `PROJECT_CONTEXT.md` progress log after completing database work.

## Technical rules and restrictions

- Use migrations for every schema modification; do not manually alter production tables without a migration file.
- Never execute destructive operations (DROP TABLE, TRUNCATE, DELETE without a narrow WHERE clause, disabling RLS, rewriting existing data) without explicit user approval. Back up or copy data first.
- Do not edit existing applied migrations to change history. Create a new migration.
- Do not expose the Supabase service-role key, database URLs, or tokens in code, docs, SQL, logs, or git.
- Keep database changes compatible with Pydantic models and backend code; update both in the same task.
- Do not invent new statuses that bypass the Python state machine; statuses currently are New, Qualifying, Scored, Follow-up Sent, Handed Over, Nurture, Opted-out, Closed.
- Do not relax constraints or RLS to fix a failing test. Fix the data or query.
- Preserve existing working schema and data; add optional columns carefully and backfill in a safe step.
- Keep SQL readable and free of unrequested comments; put rationale in docs or migration naming.

## Testing requirements

- Verify the migration applies cleanly from the previous migration state.
- Verify constraints reject invalid values: duplicate identity, duplicate send key, invalid score/status, invalid confidence, negative message count.
- Verify RLS is enabled and direct anon/authenticated access is denied; service-role/server access still works.
- Test duplicate detection at the repository/API level: same email, same phone, same Instagram handle, plus-tag preservation.
- Test identity-conflict routing to human review where applicable.
- Run backend tests after schema or data-access changes and report results.
- If a real Supabase project is unavailable, document that verification is pending and list the exact SQL checks to run once credentials exist.

## Common mistakes to avoid

- Editing an old migration instead of adding a new one.
- Turning off RLS or adding a permissive policy just to make a query return data.
- Missing unique constraints on `lead_identities(type, value)` or `webhook_events(idempotency_key)`.
- Storing unnormalized email, phone, or Instagram handles and breaking de-duplication.
- Stripping `+tags` from email addresses during normalization.
- Auto-merging two existing leads on weak evidence such as name or company.
- Dropping or truncating production data without approval.
- Adding a status value in SQL without updating the Python transition table.
- Committing Supabase keys, database URLs, or scheduler secrets.
- Assuming a migration passed without running or reviewing it.

## Related files to inspect

- `PROJECT_CONTEXT.md`
- `Project_Instruction.md`
- `Prewise_Implementation_Plan.md`
- `supabase/migrations/0001_init.sql`
- `api/schemas.py`
- `api/` repository and pipeline modules
- `tests/`
- `.env.example`
