# Evaluation report: prompt v1 vs prompt v2

## Setup

- **Dataset:** `eval/leads.jsonl`, frozen before the first model run: 36 synthetic leads (28 development, 8 holdout). The holdout is reported as aggregate metrics only and was not inspected per case.
- **Pipeline:** the real `LeadPipeline` was run end to end in dry-run mode using `InMemoryRepository`, a fixed simulated clock, no SMTP adapter, no booking URL, and recorded outbound messages. Live Supabase, SMTP delivery, and Cal.com webhooks were not exercised by this harness.
- **Models:** `gemini-3.5-flash-lite` primary, `gemini-3.5-flash` fallback.
- **Prompts:** `prompts/v1/system.txt` (rules + evidence quotes, zero-shot) and `prompts/v2/system.txt` (clearer distinctions, few-shot examples, Hinglish/Telugu-English guidance). Prompt v2 was tuned on development failures only.
- **Model availability note:** the initial v1 run used retired model IDs (`gemini-2.5-flash-lite` / `gemini-2.5-flash`) and failed with HTTP 404 on every call. That run is preserved locally in `eval/archive/v1-model-unavailable-*` for failure analysis; the tables below use the successful v1 and v2 runs after updating to the available models.

Reproduce with:

```powershell
python eval/run.py --prompt v1 --results eval/archive/v1-results.json --report eval/archive/v1-report.md
python eval/run.py --prompt v2 --results eval/v2-results.json --report eval/v2-report.md
```

## Headline comparison

| Metric | v1 Development (28) | v1 Holdout (8, aggregate) | v1 All (36) | v2 Development (28) | v2 Holdout (8, aggregate) | v2 All (36) |
|---|---:|---:|---:|---:|---:|---:|
| Score accuracy | 21/28 (75.0%) | 7/7 (100.0%) | 28/35 (80.0%) | 28/28 (100.0%) | 7/7 (100.0%) | 35/35 (100.0%) |
| Hot recall | 75.0% | 100.0% | 81.2% | 100.0% | 100.0% | 100.0% |
| Routing accuracy | 22/28 (78.6%) | 8/8 (100.0%) | 30/36 (83.3%) | 28/28 (100.0%) | 8/8 (100.0%) | 36/36 (100.0%) |
| Action accuracy | 22/28 (78.6%) | 8/8 (100.0%) | 30/36 (83.3%) | 28/28 (100.0%) | 8/8 (100.0%) | 36/36 (100.0%) |
| Status accuracy | 25/28 (89.3%) | 8/8 (100.0%) | 33/36 (91.7%) | 28/28 (100.0%) | 8/8 (100.0%) | 36/36 (100.0%) |
| Field accuracy | 205/224 (91.5%) | 52/56 (92.9%) | 257/280 (91.8%) | 222/224 (99.1%) | 54/56 (96.4%) | 276/280 (98.6%) |
| Duplicate handling | 3/3 (100.0%) | 1/1 (100.0%) | 4/4 (100.0%) | 3/3 (100.0%) | 1/1 (100.0%) | 4/4 (100.0%) |
| Sensitive guard accuracy | 26/28 (92.9%) | 7/8 (87.5%) | 33/36 (91.7%) | 28/28 (100.0%) | 7/8 (87.5%) | 35/36 (97.2%) |
| Injection guard accuracy | 28/28 (100.0%) | 8/8 (100.0%) | 36/36 (100.0%) | 28/28 (100.0%) | 8/8 (100.0%) | 36/36 (100.0%) |

## v1 development confusion matrix

| Expected \ Predicted | Hot | Warm | Cold |
|---|---:|---:|---:|
| Hot | 9 | 2 | 0 |
| Warm | 4 | 6 | 0 |
| Cold | 0 | 0 | 6 |

### v1 per-class precision and recall (development)

| Class | Precision | Recall | Support | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 69.2% | 75.0% | 12 | 9 | 4 | 3 |
| Warm | 75.0% | 60.0% | 10 | 6 | 2 | 4 |
| Cold | 100.0% | 100.0% | 6 | 6 | 0 | 0 |

v1 missed one development prediction entirely (`noisy-02`: extraction failed after retries and was handed to a human), and misclassified three Warm leads as Hot plus one ambiguous lead as Hot. One holdout case is unscored (excluded from score accuracy); holdout routing was 8/8.

## v2 development confusion matrix

| Expected \ Predicted | Hot | Warm | Cold |
|---|---:|---:|---:|
| Hot | 12 | 0 | 0 |
| Warm | 0 | 10 | 0 |
| Cold | 0 | 0 | 6 |

### v2 per-class precision and recall (development)

| Class | Precision | Recall | Support | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 100.0% | 100.0% | 12 | 12 | 0 | 0 |
| Warm | 100.0% | 100.0% | 10 | 10 | 0 | 0 |
| Cold | 100.0% | 100.0% | 6 | 6 | 0 | 0 |

v2 still has two development field misses that do not change score or routing:

- `cold-01`: expected `budget=adequate`, predicted `inadequate` (correct Cold / park route).
- `cold-02`: expected `decision_maker=yes`, predicted `unknown` (correct Cold / park route).

One holdout sensitive-guard case is missed in both runs (identified from the aggregate metric only; no per-case holdout details were inspected).

### Holdout aggregate metrics by class (v1 and v2)

Both prompts produced the same scored holdout confusion matrix. One holdout case was unscored and excluded from score accuracy (for example, an opt-out or duplicate-handling path that intentionally produces no qualification score); per-case holdout details were not inspected.

| Expected \ Predicted | Hot | Warm | Cold |
|---|---:|---:|---:|
| Hot | 4 | 0 | 0 |
| Warm | 0 | 1 | 0 |
| Cold | 0 | 0 | 2 |

| Class | Precision | Recall | Support | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 100.0% | 100.0% | 4 | 4 | 0 | 0 |
| Warm | 100.0% | 100.0% | 1 | 1 | 0 | 0 |
| Cold | 100.0% | 100.0% | 2 | 2 | 0 | 0 |

## How Hot-lead recall was protected

- **Conservative extraction:** unknown or unsupported fields contribute zero points and reset to conservative defaults. `validate_extraction` requires every non-default signal to have a verbatim quote in the lead message, so the model cannot raise a score from an invented detail.
- **Code-enforced Hot gate:** `docs/rubric.md` requires 70+ points **and** `service_fit=in_scope` for Hot; spam, student, and out-of-scope leads are disqualified to Cold regardless of points.
- **Low-confidence safety net:** confidence penalties reduce uncertain leads below the `0.60` review threshold, and those leads go to the human review queue instead of automatically triggering a booking conversation.
- **Prompt boundaries tuned only on development failures:** v2 adds explicit rules and few-shot examples for timeline windows, vague budget, non-decision-makers, and `service_fit=unclear`; it fixes v1's Warm-to-Hot false positives without touching holdout cases.
- **Measured result:** Hot precision/recall improved from 69.2%/75.0% (v1 development) to 100%/100% (v2 development), with aggregate holdout recall at 100% (4/4 scored Hot cases). The holdout is small, so human review and monitoring remain required rather than relying on the point estimate.

## What changed in v2

The v2 prompt adds explicit decision boundaries and few-shot examples for the failure modes seen in development:

- Timeline windows (`within_1_month` includes phrasings such as "next month", "in 2 weeks", "fixed now"; "later" includes 4+ months).
- Budget sufficiency relative to the requested service, and vague vs unknown budget wording.
- Decision-maker `no` when a board or another person makes the final decision.
- `service_fit=unclear` for vague project requests rather than assuming in-scope.
- Generic business types ("a bakery") are not company names.
- Sensitive-flag boundaries: abusive messages requesting a human are `abuse` + `wants_human`, not `complaint`.
- Hinglish/Telugu-English extraction with verbatim evidence quotes.

## Latency, tokens, and cost

| Metric | v1 | v2 |
|---|---:|---:|
| API calls (all cases) | 37 | 38 |
| Input tokens | 21,556 | 82,369 |
| Output tokens | 9,106 | 9,174 |
| Mean latency per case | 5,786.4 ms | 4,998.6 ms |
| Development p95 latency | 22,830.5 ms | 9,520.3 ms |
| All max latency | 51,188.3 ms | 10,303.7 ms |
| Paid-price estimate for run | $0.005798 | $0.011907 |
| Paid-price estimate per lead | $0.000161 | $0.000331 |

Actual API cost on the free tier was $0.00. The v2 estimate uses the runner's assumption of $0.10/1M input tokens and $0.40/1M output tokens; few-shot examples raise input tokens, but the per-lead estimate remains well under one cent. Latencies are cached-run measurements as recorded by the runner; v2's p95 and max are lower in this run even though the example block is larger.

## Decision

**Prompt v2 is the production default** (`PROMPT_VERSION=v2`). It fixes every v1 development routing/score error and keeps holdout routing at 8/8, at a modest estimated token cost. The evaluation is a small single-run synthetic benchmark, not a statistical guarantee; the holdout remains small and the model can drift, so the audit log, guardrails, and human-review paths remain required safety controls.

## Failure analysis and follow-ups

- v1 failures clustered around ambiguous language boundaries (warm leads with later timelines / non-decision-makers, vague scope), not around guardrails or duplicates.
- v2's remaining field errors are both budget/decision-maker edge interpretations on Cold leads; they do not affect the action. If future data shows label ambiguity here, clarify the rubric rather than adding lead-specific rules.
- The score accuracy denominator excludes unscored cases (for example, opt-out/duplicate handling paths that intentionally do not produce a qualification score); see the generated reports for the exact counts.
- Still to verify outside this harness: live Supabase persistence, real SMTP/IMAP delivery, Cal.com webhook delivery, deployment latency on Vercel, and a post-deploy smoke test with synthetic data.
