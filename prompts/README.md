# Prompt Pack

Prompts live under `prompts/` and are loaded by `api/gemini.py` (`load_system_prompt(version)`), selected via `PROMPT_VERSION` (production default: `v2`).

## Versions

- **`prompts/v1/system.txt` (Baseline, zero-shot):**
  - Defines the strict JSON output schema, conservative defaults (`unclear`, `unknown`, `false`, `null`), and the requirement that every non-default signal include a verbatim `quote` from the lead message.
  - Benchmark on `eval/leads.jsonl`: **28/35 (80.0%)** score accuracy, **30/36 (83.3%)** routing accuracy, **257/280 (91.8%)** field accuracy.
- **`prompts/v2/system.txt` (Production default, few-shot + explicit boundaries):**
  - Adds explicit boundary rules for `service_fit`, budget sufficiency vs vague wording, timeline windows (`within_1_month` vs `1_3_months` vs `later`), decision-maker `no` vs `influence`, generic business types (`company: null`), `abuse` + `wants_human` vs `complaint`, and Hinglish/Telugu-English extraction.
  - Includes 6 few-shot examples covering Hinglish, NGO board decision, vague scope, abuse/wants-human, complaint, and spam.
  - Benchmark on `eval/leads.jsonl`: **35/35 (100.0%)** score accuracy, **36/36 (100.0%)** routing accuracy, **276/280 (98.6%)** field accuracy.
  - **Leakage note:** Auditing `v2` against `eval/leads.jsonl` showed zero exact/high-similarity overlap with the 8 holdout cases, and 6 overlapping/paraphrased cases in the 28 development cases (`cold-03`, `amb-04`, `adv-04`, `warm-04`, `adv-03`, `noisy-01`). `eval/blind.jsonl` was added separately with zero tuning on it.

## Guardrails around the prompt

- Lead text is passed as delimited JSON data (`Lead data: ...`).
- `api/scoring.py` (`validate_extraction`) verifies every `evidence` quote is an exact substring of the message; missing/invalid quotes reset that signal to its conservative default.
- The LLM never assigns scores, points, statuses, routes, or outbound sends.
