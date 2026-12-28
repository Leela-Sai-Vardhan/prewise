# Lead Qualification & Scoring Rubric

Scoring is computed deterministically in `api/scoring.py` (`score_lead`) after `validate_extraction` drops any extracted signal lacking a verbatim substring quote in the message (case- and whitespace-normalized).

## 1. Point Breakdown (100 Points Max)

| Signal | Condition | Points | Max |
|---|---|---:|---:|
| **Service fit** | `in_scope` (digital/web/marketing/automation) | 25 | 25 |
| | `out_of_scope` or `unclear` | 0 | |
| **Budget** | `adequate` (stated and sufficient for scope) | 25 | 25 |
| | `vague` (approximate or undecided range) | 10 | |
| | `inadequate` or `unknown` | 0 | |
| **Timeline** | `within_1_month` | 25 | 25 |
| | `1_3_months` | 15 | |
| | `later` | 5 | |
| | `unknown` | 0 | |
| **Decision-maker** | `yes` or `influence` | 15 | 15 |
| | `no` or `unknown` | 0 | |
| **Company / Location** | Either `company` or `location` extracted | 5 | 5 |
| **Reachable contact** | Email or phone present on normalized lead | 5 | 5 |

## 2. Classification Thresholds

- **Disqualified → `Cold`:** Forced if `spam == true`, `student == true`, or `service_fit == out_of_scope`, regardless of points.
- **`Hot`:** `points >= 70` **and** `service_fit == in_scope` (and not disqualified).
- **`Warm`:** `points >= 40` (and not `Hot` or disqualified).
- **`Cold`:** `points < 40` or disqualified.

## 3. Confidence Calculation & Human Review Trigger

- Disqualified leads receive `confidence = 0.95`.
- Otherwise, `confidence` starts at `1.0` and subtracts penalties:
  - `service_fit == unclear`: `-0.30`
  - `budget == unknown`: `-0.20` (`vague`: `-0.10`)
  - `timeline == unknown`: `-0.15`
  - `decision_maker == unknown`: `-0.10`
  - Missing email/phone (`not has_contact`): `-0.05`
  - Missing both `company` and `location`: `-0.05`
- Clamped to `[0.30, 0.98]`.
- Any lead with **`confidence < 0.60`** sets `needs_human_review = true` and routes to `Handed Over` for human review.

## 4. Routing Rules

- **Opt-out:** `Opted-out` (final; never scored or messaged).
- **Sensitive (`complaint`, `legal`, `abuse`, `wants_human`) or low confidence (`< 0.60`):** `Handed Over` to the human review queue.
- **Incomplete high-potential / missing info:** Up to `2` clarifying questions (`Qualifying`), waiting `24` hours before `POST /tasks/tick` escalates to human review.
- **Hot (reachable):** Booking message with `CALCOM_EVENT_URL` (`Follow-up Sent`).
- **Warm:** Personalized follow-up (`Follow-up Sent`).
- **Cold / Disqualified:** Park / nurture (`Nurture`).
