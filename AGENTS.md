# AGENTS.md — Prewise Lead Automation

Read these before any work, in order:

1. `PROJECT_CONTEXT.md` — current state, locked decisions, account status, progress log
2. `Project_Instruction.md` — standing rules and working preferences
3. `graphify-out/GRAPH_REPORT.md` (and `graphify-out/graph.json`) — persistent knowledge graph memory of codebase & docs (use `/graphify query` or `graphify` skill before broad file reads)
4. `Prewise_Implementation_Plan.md` — implementation plan
5. `README.md` — setup, status, and deployment notes
6. `AI_Engineer_Assignment_Lead_Automation_Candidate.pdf` — assignment brief

## Project skills

Project-specific OpenCode skills live in `.opencode/skills/` and load on demand. Before a specialized task, load the relevant skill(s) and read their `SKILL.md` before implementing:

- `prewise-backend` — FastAPI/Python endpoints, ingestion, workflows, email/IMAP, retries, backend tests
- `prewise-database` — Supabase/PostgreSQL schema, migrations, RLS, de-duplication, audit/activity storage
- `prewise-evaluation` — frozen dataset, prompt/model comparison, metrics, reports, failure analysis
- `prewise-guardrails` — injection resistance, evidence, deterministic scoring/routing, opt-out, limits, escalation, PII/secrets
- `prewise-frontend` — static HTML/CSS/JS UI in `web/`

Rules:

- Use relevant skills before starting specialized tasks; read the skill instructions before implementing.
- Combine skills when a task crosses multiple areas: for example, an ingestion endpoint uses `prewise-backend` + `prewise-database` + `prewise-guardrails`.
- Do not load unrelated skills.
- Follow all skill-specific testing and security rules in addition to `Project_Instruction.md`.
- Apply the full workflow, constraints, and verification steps defined in each loaded skill.

See `docs/OPENCODE_SKILLS_GUIDE.md` for activation examples, manual invocation, and verification.

## Non-negotiables

- No application source changes as part of a skills-only task.
- Never commit secrets or `.env` values; environment variables only.
- Follow `Project_Instruction.md` for testing, git, evaluation, and memory-update rules.
- Restart OpenCode after adding or editing any file under `.opencode/`.
