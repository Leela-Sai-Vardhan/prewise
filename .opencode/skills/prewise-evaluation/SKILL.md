---
name: prewise-evaluation
description: AI prompt evaluation and workflow testing for Prewise. Use when creating or modifying evaluation datasets, improving extraction prompts, comparing prompt versions or models, computing lead qualification metrics, generating evaluation reports, or testing Hot, Warm, and Cold classification under eval/ or prompts/.
---

# Prewise Evaluation

## Purpose

Keep the Prewise evaluation rigorous, honest, and reproducible. Measure the actual workflow on a frozen hand-labelled dataset, protect the holdout split, compare prompt or model variants fairly, and report failures instead of hiding them.

## Activate this skill when

- Editing files under `eval/` (dataset, runner, metrics, reports).
- Editing or adding prompt versions under `prompts/v1/` or `prompts/v2/`.
- Changing the scoring rubric, confidence logic, extraction schema, or routing rules.
- Comparing prompt variants, LLM models, or pipeline changes on the dataset.
- Producing the evaluation report, comparison table, or failure analysis.

Pair with `prewise-guardrails` for injection, evidence, sensitive-case, and no-fabrication checks; `prewise-backend` when the runner or pipeline changes; `prewise-database` if the eval uses a test schema.

## Read before working

1. `PROJECT_CONTEXT.md` — dataset split, locked decisions, progress.
2. `Project_Instruction.md` — evaluation discipline and secrets rules.
3. `Prewise_Implementation_Plan.md` — sections 4, 6, 7, 9.
4. `eval/` dataset and runner, `prompts/` current versions and schemas.
5. `api/` pipeline, scoring, guards, and tests to ensure evaluation exercises the real workflow.
6. `docs/` existing evaluation report if present.

## Non-negotiables

- Dataset is 36 synthetic leads total: 6 hot, 6 warm, 6 cold, 6 ambiguous/incomplete, 4 duplicates/repeats, 5 adversarial/sensitive, 3 noisy (Hinglish, Telugu-English, typos).
- Exactly 8 of the 36 are tagged `holdout`. Holdout stays untouched during development and tuning.
- All labels and expected fields/routes are hand-written **before** any model run. Do not edit labels after seeing results; if a label is genuinely wrong, record the correction and reason in a versioned change before re-running, and preserve the earlier report.
- Never fabricate metrics, results, or costs. Never delete a failed run silently. Keep the first bad run for failure analysis.

## Workflow

1. Confirm the task: dataset change, prompt change, runner change, comparison, or reporting. Read the current dataset and labels first.
2. When creating or editing cases, keep category minimums and holdout tag separate. Store the label reason and expected fields/routing evidence so accuracy is checkable. Do not view or use holdout labels while tuning prompts; the runner may score holdout and report aggregates only.
3. Make the runner execute the real pipeline end to end in dry-run mode: email sending disabled, separate test schema, simulated clock, no real external side effects. Do not replace it with an isolated scoring function.
4. Keep comparisons fair: same dataset, same model conditions, same prompt schema inputs, same pipeline version except the variable under test. v1 is plain zero-shot; v2 adds evidence quotes and few-shot examples. Optional third column is a second model.
5. Cache LLM responses by `hash(model, prompt_version, input)` only when it does not hide differences; report whether latency is cached or uncached and report API usage within free-tier limits.
6. Compute and include: overall score accuracy, 3x3 confusion matrix for Hot/Warm/Cold, per-class precision and recall with support, Hot-lead recall, field-extraction accuracy, routing correctness, duplicate-handling correctness, latency per lead, and cost per lead (actual $0 plus paid-price estimate). Report development and holdout separately; include aggregate holdout results.
7. Compare variants in a table and justify the chosen variant with evidence. Write failure analysis: list each miss, its cause, and the fix. Keep the first bad run in the report.
8. Save `results.json` and `report.md` (or the project's documented equivalents), then update `PROJECT_CONTEXT.md` progress log. Run tests for metric calculations after changing code.

## Technical rules and restrictions

- No real email, no real customers, no real personal data; use synthetic cases and allowlisted/dry-run delivery only.
- Do not tune on or leak holdout cases. Do not print holdout labels in tuning discussions; only aggregate holdout metrics belong in the final report.
- Do not use the same run as both development and holdout evidence. If the dataset is changed, re-freeze and re-run all compared variants on the same new dataset.
- Do not change a prompt and a model at the same time in a single comparison column unless you explicitly label the confound.
- Do not add paid API usage or bypass free-tier limits with extra accounts.
- Do not hide missing data, crashed cases, or partial runs. Count skipped cases explicitly.
- Protect secrets and API keys; evaluation output must not include keys, tokens, or `.env` values.
- Keep a single source of truth for scoring rules in code; evaluation must not reimplement a divergent scoring formula.

## Testing requirements

- Unit-test metric calculations on a small hand-computed fixture (confusion matrix, precision, recall, Hot recall, routing correctness, duplicate correctness).
- Verify the runner fails loudly on missing labels or malformed dataset lines instead of skipping silently.
- Verify dry-run mode cannot send real email and does not point at the production schema.
- Run the runner on the full dataset for any changed prompt/model; verify `results.json` is valid JSON and `report.md` contains all required metrics.
- Run `python -m pytest -q` after code changes.
- State clearly in the report what was executed and what could not be verified.

## Common mistakes to avoid

- Tuning prompts on holdout cases or peeking at holdout labels.
- Changing ground-truth labels after seeing a bad result.
- Evaluating an isolated scoring function instead of the actual workflow.
- Comparing v1 and v2 on different datasets, model settings, or caching conditions.
- Reporting only overall accuracy without confusion matrix, per-class metrics, or Hot recall.
- Deleting or overwriting the first failed run.
- Reporting invented numbers, missing latency/cost, or claiming success without a run.
- Sending real email from an evaluation run.
- Reimplementing scoring logic in the evaluation script so it diverges from production.

## Related files to inspect

- `PROJECT_CONTEXT.md`
- `Project_Instruction.md`
- `Prewise_Implementation_Plan.md`
- `eval/` dataset, runner, reports
- `prompts/v1/`, `prompts/v2/`, schemas, design notes
- `api/` pipeline, scoring, guards, state machine
- `tests/`
- `docs/` evaluation report and rubric
