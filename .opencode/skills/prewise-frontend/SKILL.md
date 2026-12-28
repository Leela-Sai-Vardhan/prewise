---
name: prewise-frontend
description: Static HTML, CSS, and JavaScript frontend development for Prewise. Use when building or changing dashboard screens, lead forms, the Instagram simulator, chat view, lead score cards, filters/search, activity timelines, human review queue, audit views, or connecting static screens in web/ to backend APIs without a build step.
---

# Prewise Frontend

## Purpose

Build and maintain the Prewise demo UI as simple static HTML, CSS, and vanilla JavaScript. The UI should make the workflow easy to demonstrate: capture leads, show qualification results and routing, support human handover, and never expose backend credentials.

## Activate this skill when

- Adding or editing files under `web/`, such as `web/index.html`, CSS, or JS.
- Building the website lead form, Instagram-style simulator, conversation/chat view, dashboard, lead detail, review queue, audit view, or demo fast-forward controls.
- Displaying leads, scores, confidence, reasons, extracted signals, evidence, status, owner, or activity timelines.
- Implementing lead filters, search, loading states, empty states, error states, or confirmation dialogs.
- Connecting frontend screens to backend HTTP endpoints.

Pair with `prewise-backend` when the API contract must change, `prewise-guardrails` when displaying untrusted messages or handling admin tokens, and `prewise-evaluation` only if the UI exposes evaluation results.

## Read before working

1. `PROJECT_CONTEXT.md` — locked UI decision, current phase, API base details, progress log.
2. `Project_Instruction.md` — UI rule (static HTML/CSS/JS, no Flutter, no build step) and secrets rule.
3. `Prewise_Implementation_Plan.md` — UI phase, workflow, human handover, cut order.
4. `README.md` — setup, deployment, API URL notes.
5. `api/index.py`, `api/schemas.py`, and backend route modules to learn request/response shapes. Read them; do not modify backend code unless the task includes it.
6. `web/` existing files, if any.

## Workflow

1. Inspect existing `web/` and API contract first. Preserve existing working screens and behavior; do not restructure the frontend unless needed.
2. Keep the UI static: plain `index.html`, one or a few CSS/JS files, no npm build, no framework, no bundler. Deploy `web/` as a static Vercel project.
3. Get the API base URL at runtime (for example from a small gitignored `web/config.js`, query string, or an input the user sets). Never hardcode secrets or service-role keys.
4. Build screens from the demo flow:
   - Website lead form with fields mapping to the backend normalizer, including optional Instagram handle.
   - Instagram simulator with presets for `dm`, `comment`, and `lead_form` payloads and editable JSON/message fields.
   - Conversation/chat view showing inbound/outbound messages and reply input.
   - Leads dashboard showing source, name, contact, status, score, points, confidence, reason, signals, owner, and timestamps.
   - Lead detail with extracted fields, evidence quotes, activity history, and audit entries.
   - Human review queue with claim and outcome actions.
   - Demo controls for tick/fast-forward so timeouts can be shown without waiting.
5. Handle UI states explicitly: loading indicator, empty state, request error message, and success feedback. Disable submit buttons while a request is in flight to prevent accidental duplicates.
6. Validate user input client-side for obvious errors, but treat the backend as authoritative. Never compute final score, status, or routing in the frontend; display only what the API confirms.
7. Render untrusted lead text safely: use `textContent` or an escape helper for every message, name, handle, and quote. Never insert API data with raw `innerHTML`.
8. Admin actions: ask the user for the admin token at runtime, store it only as needed for the session, and send it in the request header. Never embed tokens in HTML/JS source or log them.
9. When the contract changes, coordinate with `prewise-backend` and update fakes/tests. Do not change backend behavior silently.
10. Verify in a browser or with a local check; update `PROJECT_CONTEXT.md` progress log for meaningful work.

## Technical rules and restrictions

- Static HTML/CSS/JS only. No Flutter, React, Vue, Svelte, Tailwind build, bundler, or npm dependency for v1.
- Keep components simple and reusable (for example small render helpers and shared CSS classes). Avoid unnecessary abstraction.
- Escape all untrusted data; do not put lead-supplied HTML into `innerHTML`, inline handlers, or URL attributes without sanitization.
- Never expose backend credentials, service-role keys, Gmail app passwords, Gemini keys, or cron secrets in frontend code, responses, or browser storage.
- The admin token is entered by the user at runtime; never ship a real token in static files.
- Do not bypass backend validation or state transitions with UI-only logic. The UI may disable invalid actions for convenience but must handle backend rejection.
- Keep the UI usable on a mobile-width viewport for demo recording; use clear labels, contrast, keyboard focus, and semantic buttons/forms.
- Do not add analytics, trackers, external scripts, or CDNs without need. Prefer a self-contained page.
- Avoid unrequested comments in code; explain flows in README/docs.

## Testing requirements

- Manually verify every changed screen in a browser against the local API if available; at minimum verify the page loads without console errors and renders with static/fake data.
- Test loading, empty, and error states for every API-backed screen.
- Test XSS safety: a lead message or name containing `<script>` or `<img onerror>` must render as text, never execute.
- Verify forms reject obvious invalid input and show backend errors; verify double-submit is prevented.
- Verify admin-token entry works and no token/secret appears in page source or local files.
- Check responsive basics at a narrow viewport for demo usability.
- Do not claim browser verification without actually performing it; state what was checked.

## Common mistakes to avoid

- Adding a framework, bundler, or npm build step.
- Embedding a hardcoded admin token, API key, or service-role key in frontend files.
- Rendering lead messages or names with raw `innerHTML`.
- Letting the UI decide scores, routes, status changes, or opt-out instead of the API.
- Forgetting loading/empty/error states or leaving buttons enabled during requests.
- Hardcoding a localhost API URL that breaks the deployed demo without a runtime config path.
- Modifying backend behavior to make a screen easier without coordinating with `prewise-backend`.
- Ignoring mobile layout or accessibility basics.

## Related files to inspect

- `PROJECT_CONTEXT.md`
- `Project_Instruction.md`
- `Prewise_Implementation_Plan.md`
- `README.md`
- `api/index.py`
- `api/schemas.py`
- `web/` existing files
- `.env.example`
- `docs/OPENCODE_SKILLS_GUIDE.md`
