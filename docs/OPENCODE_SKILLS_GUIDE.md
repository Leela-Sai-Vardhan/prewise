# OpenCode Skills Guide — Prewise Lead Automation

Last updated: 2026-12-28

This project uses five project-specific OpenCode skills to keep future development consistent, secure, and aligned with the locked decisions in `PROJECT_CONTEXT.md`, `Project_Instruction.md`, and `Prewise_Implementation_Plan.md`.

## Installed project skills

| Skill | Responsibility | Primary files | Typical partners |
|---|---|---|---|
| `prewise-backend` | FastAPI routes, Pydantic validation, lead ingestion, webhooks, qualification workflow, email/IMAP, retries, timeouts, error handling, backend tests | `api/**`, `tests/**`, `requirements*.txt`, `vercel.json` | database, guardrails, evaluation |
| `prewise-database` | Supabase/PostgreSQL schema, migrations, queries, indexes, constraints, RLS, lead identity/de-dup, audit/activity records, error queue | `supabase/migrations/**`, repository/data access | backend, guardrails |
| `prewise-evaluation` | Frozen labelled dataset, prompt/model comparisons, metrics, reports, failure analysis, holdout discipline | `eval/**`, `prompts/**` | guardrails, backend, database |
| `prewise-guardrails` | Prompt injection, evidence checks, deterministic scoring/routing, no fabrication, opt-out, message limits, sensitive escalation, audit/PII/secrets | `api/**` (guards/scoring/pipeline), `prompts/**`, send paths | backend, database, evaluation |
| `prewise-frontend` | Static HTML/CSS/JS demo UI: lead form, Instagram simulator, chat, dashboard, review queue, audit views | `web/**` | backend, guardrails |

Each skill lives at `.opencode/skills/<name>/SKILL.md`. No `opencode.json` change is required because `.opencode/skills/` is a default discovery path.

## How skills work

- Skills load **on demand**, not all at once. OpenCode exposes each skill's name and description to the agent; the agent loads the full `SKILL.md` through its built-in `skill` tool only when a task matches.
- The five project skills are tailored to Prewise and are not duplicates of globally installed skills. Use them for project work instead of unrelated global skills. If a global skill covers a technique not in the project skills (for example a specific debugging technique), load it only when it does not conflict with `Project_Instruction.md`.
- When a task crosses areas, load all relevant project skills together.
- Do not load unrelated skills "just in case".
- Do not modify application source code as part of a skills-only task; use the relevant skill when implementing features separately.

## When to activate each skill

### `prewise-backend`

Activate for any work under `api/`, `tests/`, `requirements*.txt`, or `vercel.json` involving endpoints, validation, lead ingestion, webhook handling, qualification orchestration, LLM retries/fallback, state transitions, email/IMAP, Cal.com webhooks, `/tasks/tick`, logging, or backend tests.

### `prewise-database`

Activate for anything under `supabase/migrations/**` or data-access code: schema changes, migrations, constraints, indexes, RLS, identity/de-duplication, audit/activity storage, messages, error queue, or scheduler SQL.

### `prewise-evaluation`

Activate for `eval/**` or `prompts/**`: dataset labels, holdout handling, runners, metrics, prompt v1/v2 comparisons, model comparisons, cost/latency reporting, evaluation reports, failure analysis, or changes to extraction/scoring that need measurement.

### `prewise-guardrails`

Activate for any change touching untrusted lead messages, LLM prompts/schemas, scoring/routing/confidence, automated sends, opt-out, message caps, human escalation, audit logs, PII masking, tokens, or secrets. Also use for security review of a diff.

### `prewise-frontend`

Activate for `web/**`: lead form, Instagram-style simulator, chat view, dashboard, lead cards, filters/search, activity timelines, review queue, audit views, loading/empty/error states, or connecting static UI to the API.

## Combining skills

| Task | Skills to load |
|---|---|
| Create a lead ingestion endpoint | `prewise-backend` + `prewise-database` + `prewise-guardrails` |
| Change lead scoring or confidence | `prewise-evaluation` + `prewise-guardrails` + `prewise-backend` |
| Change dashboard lead cards | `prewise-frontend` (add `prewise-backend` only if the API contract changes) |
| Test a complete lead workflow end to end | `prewise-backend` + `prewise-database` + `prewise-evaluation` + `prewise-guardrails` |
| Update extraction prompt or schema | `prewise-guardrails` + `prewise-evaluation` (add `prewise-backend` for pipeline/schema changes) |
| Add or alter a table/migration | `prewise-database` + `prewise-backend` |
| Review a security-sensitive change | `prewise-guardrails` + skills matching changed files |

## Manual invocation

Start a fresh/restarted OpenCode session, then name the skill you want in your prompt:

```text
Use the prewise-backend and prewise-guardrails skills to implement the lead webhook endpoint.
```

OpenCode exposes skills by name; the agent loads the matching `SKILL.md` through its built-in `skill` tool. There is no separate project slash command required for skills. If a deterministic slash command is wanted later, add one under `.opencode/command/` — do not confuse that with skill discovery.

After adding or editing any file under `.opencode/skills/`, **quit and restart OpenCode** so it reloads the skill catalog. The currently running session keeps its old catalog.

## Example prompts

**Example A — Backend**

```text
Implement the lead ingestion endpoint. Use the prewise-backend, prewise-database and prewise-guardrails skills.
```

Expected behavior: read the three SKILL.md files, `PROJECT_CONTEXT.md`, `Project_Instruction.md`, existing `api/` and migration files; keep routes thin with Pydantic models and idempotent processing; add deterministic guardrails and tests; run `python -m pytest -q`.

**Example B — Evaluation**

```text
Compare prompt v1 and v2 using the existing development dataset. Use prewise-evaluation and prewise-guardrails. Do not access holdout labels.
```

Expected behavior: use the real workflow in dry-run mode with the frozen development split, keep holdout untouched and reported only as aggregates by the runner, compare identical conditions, report all required metrics and failure analysis honestly.

**Example C — Database**

```text
Review the Supabase schema for duplicate lead handling and data integrity. Use prewise-database.
```

Expected behavior: inspect `0001_init.sql` and backend access patterns, check unique identity constraints/indexes/RLS/status constraints, use a forward migration for any changes, avoid destructive operations, and report verification steps.

**Example D — Frontend**

```text
Improve the lead dashboard UI without changing backend behavior. Use prewise-frontend.
```

Expected behavior: keep static HTML/CSS/JS in `web/`, handle loading/empty/error states, escape untrusted lead content, keep admin tokens out of source, and avoid backend changes.

## Creating or updating future skills

1. Check global and project skills first to avoid duplication.
2. Create `.opencode/skills/<lowercase-hyphen-name>/SKILL.md`; the folder name must match the frontmatter `name`.
3. Include valid frontmatter with a specific `description` stating what the skill does and exact trigger keywords/files ("Use when ...").
4. Keep the body sections: Purpose, Activate this skill when, Read before working, Workflow, Technical rules and restrictions, Testing requirements, Common mistakes to avoid, Related files to inspect.
5. Keep content project-specific: reference Prewise decisions and file paths, not generic advice already covered elsewhere.
6. Update this guide when skills are added, renamed, or removed.
7. Restart OpenCode after changes.

## Verifying skills are loaded and followed

1. Restart OpenCode from the project root.
2. List skills with the CLI:

```powershell
opencode debug skill
```

Confirm `prewise-backend`, `prewise-database`, `prewise-evaluation`, `prewise-guardrails`, and `prewise-frontend` appear.
3. In a new session, ask a test prompt such as:

```text
Which project skills apply to adding a new lead ingestion endpoint? Load them and summarize their required workflow before editing any files.
```

4. Confirm the agent loads the right skills, reads the listed project files, follows the workflow, runs tests, and reports exact commands/output. If it skips a required test or guardrail, point to the named skill and ask it to follow that file.

## Source of truth order

1. `Project_Instruction.md` — standing rules and preferences
2. `PROJECT_CONTEXT.md` — current state, locked decisions, progress log
3. `Prewise_Implementation_Plan.md` — plan
4. Relevant `.opencode/skills/<name>/SKILL.md` — domain workflow
5. Original assignment PDF — requirements reference
