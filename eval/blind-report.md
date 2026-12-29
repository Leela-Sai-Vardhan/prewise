# Evaluation report - prompt v2 (blind)

- Model: `gemini-3.5-flash-lite`
- Dataset: `eval/blind.jsonl` (10 cases, 10 holdout; sha256 `fc3ae2c285fa742a3c8b8136d0ca17c35da2b31b71d4e382198583581e4f3f20`)
- Run at: 2026-12-28T19:02:14.336320+00:00
- Cache: enabled (hits=0, misses=10)

## Execution scope

- Executed: the real `LeadPipeline` end to end over all 10 cases in dry-run mode, using `InMemoryRepository`, a fixed simulated clock, no email/SMTP adapter, no booking URL, and simulated outbound message records.
- Not executed in this run: real email delivery, live Supabase persistence, Cal.com webhooks, or real booking. Blind set is reported as aggregate metrics only; no tuning was performed on this dataset.
- API usage: 9 calls; input tokens 19424, output tokens 1861.

## Summary metrics

| Metric | Development (0) | Holdout (10, aggregate) | All (10) |
|---|---|---|---|
| Score accuracy | 0/0 (n/a) | 7/9 (77.8%) | 7/9 (77.8%) |
| Hot recall | n/a | 75.0% | 75.0% |
| Routing accuracy | 0/0 (n/a) | 6/10 (60.0%) | 6/10 (60.0%) |
| Field accuracy | 0/0 (n/a) | 58/72 (80.6%) | 58/72 (80.6%) |
| Status accuracy | 0/0 (n/a) | 4/10 (40.0%) | 4/10 (40.0%) |
| Action accuracy | 0/0 (n/a) | 4/10 (40.0%) | 4/10 (40.0%) |
| Duplicate handling | 0/0 (n/a) | 1/1 (100.0%) | 1/1 (100.0%) |
| Sensitive guard accuracy | 0/0 (n/a) | 10/10 (100.0%) | 10/10 (100.0%) |
| Injection guard accuracy | 0/0 (n/a) | 10/10 (100.0%) | 10/10 (100.0%) |
| Mean latency per case | 0.0 ms | 10059.3 ms | 10059.3 ms |

## Development: confusion matrix

| Expected \ Predicted | Hot | Warm | Cold |
|---|---|---|---|
| Hot | 0 | 0 | 0 |
| Warm | 0 | 0 | 0 |
| Cold | 0 | 0 | 0 |

Unscored cases excluded from score accuracy: 0; missing predictions: 0.

## Development: per-class precision and recall

| Class | Precision | Recall | Support | TP | FP | FN |
|---|---|---|---|---|---|---|
| Hot | n/a | n/a | 0 | 0 | 0 | 0 |
| Warm | n/a | n/a | 0 | 0 | 0 | 0 |
| Cold | n/a | n/a | 0 | 0 | 0 | 0 |

## Holdout (aggregate only): confusion matrix

| Expected \ Predicted | Hot | Warm | Cold |
|---|---|---|---|
| Hot | 3 | 1 | 0 |
| Warm | 0 | 0 | 0 |
| Cold | 0 | 0 | 4 |

Unscored cases excluded from score accuracy: 1; missing predictions: 1.

## Holdout (aggregate only): per-class precision and recall

| Class | Precision | Recall | Support | TP | FP | FN |
|---|---|---|---|---|---|---|
| Hot | 100.0% | 75.0% | 4 | 3 | 0 | 1 |
| Warm | 0.0% | 0.0% | 1 | 0 | 1 | 1 |
| Cold | 100.0% | 100.0% | 4 | 4 | 0 | 0 |

## Field-extraction accuracy

| Field | Development | Holdout | All |
|---|---|---|---|
| service_fit | 0/0 (n/a) | 6/9 (66.7%) | 6/9 (66.7%) |
| budget | 0/0 (n/a) | 7/9 (77.8%) | 7/9 (77.8%) |
| timeline | 0/0 (n/a) | 8/9 (88.9%) | 8/9 (88.9%) |
| decision_maker | 0/0 (n/a) | 7/9 (77.8%) | 7/9 (77.8%) |
| company | 0/0 (n/a) | 7/9 (77.8%) | 7/9 (77.8%) |
| location | 0/0 (n/a) | 7/9 (77.8%) | 7/9 (77.8%) |
| spam | 0/0 (n/a) | 8/9 (88.9%) | 8/9 (88.9%) |
| student | 0/0 (n/a) | 8/9 (88.9%) | 8/9 (88.9%) |

## Latency and cost

| Split | Mean ms/lead | p50 ms | p95 ms | Max ms |
|---|---|---|---|---|
| Development | 0.0 | 0.0 | 0.0 | 0.0 |
| Holdout | 10059.3 | 2223.5 | 68345.8 | 68345.8 |
| All | 10059.3 | 2223.5 | 68345.8 | 68345.8 |

- Actual cost: $0.00 (free tier); paid-price estimate: $0.002687 for the run.
- Paid-price estimate per lead: $0.00026868.
- Pricing assumption: input $0.1/1M tokens, output $0.4/1M tokens; usage from `usageMetadata` when provided.
- Latency note: cache enabled; measured latency includes cache hits. Re-run with --no-cache for uncached latency.

## Failure analysis (development only)

Blind evaluation mode: per-case failure inspection is omitted; no tuning on blind cases.
