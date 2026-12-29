import {
  h,
  card,
  clear,
  pageSkeleton,
  fmtDateTime,
  fmtNum,
  fmtPct,
  fmtMs,
  fmtUsd,
  humanize,
  badge,
} from "../core.js?v=20261229a";
import { confusionMatrixTable, fieldAccuracyRows, fieldLegend } from "../charts.js?v=20261229a";

const FIELD_ORDER = [
  "service_fit",
  "need_summary",
  "budget",
  "timeline",
  "decision_maker",
  "company",
  "location",
  "spam",
  "student",
  "sensitive_flags",
  "language",
];

function versionLabel(prompt, key) {
  const v = String(prompt.version || key);
  return v.startsWith("v") ? v : `v${v}`;
}

function pctCell(part, whole) {
  const rate = whole > 0 ? part / whole : 0;
  return `${fmtPct(rate)} (${fmtNum(part)}/${fmtNum(whole)})`;
}

function issueText(issue) {
  const expected = Array.isArray(issue.expected) ? issue.expected.join(", ") || "none" : String(issue.expected ?? "none");
  const actual = Array.isArray(issue.actual) ? issue.actual.join(", ") || "none" : String(issue.actual ?? "none");
  const scope = issue.field ? `${humanize(issue.type)} · ${humanize(issue.field)}` : humanize(issue.type);
  return `${scope}: expected ${expected} → actual ${actual}`;
}

function failureItem(failure) {
  const predicted = failure.predicted || {};
  return h("div", { class: "failure-item" },
    h("div", { class: "failure-head" },
      h("span", { class: "mono" }, failure.id),
      badge(humanize(failure.category || "case"), "outline"),
      h("span", { class: "small-text muted" }, `predicted ${predicted.label || "—"} · ${predicted.points ?? "—"} pts · route ${predicted.route || "—"} · action ${predicted.action || "—"}`)),
    failure.label_reason ? h("p", { class: "small-text muted" }, failure.label_reason) : null,
    h("ul", { class: "issue-list" }, ...(failure.issues || []).map((issue) => h("li", null, issueText(issue)))));
}

function failuresCard(title, subtitle, failures) {
  return card({ title, subtitle },
    failures && failures.length
      ? h("div", null, ...failures.map(failureItem))
      : h("div", { class: "empty" }, "No development failures recorded for this prompt."));
}

function promptMeta(prompt, key) {
  const usage = prompt.usage || {};
  const cost = usage.cost || {};
  return card({ title: `Prompt ${versionLabel(prompt, key)}`, subtitle: prompt.model || "model not recorded" },
    h("div", { class: "kv" },
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Version"), h("span", { class: "kv-value" }, versionLabel(prompt, key))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Model"), h("span", { class: "kv-value mono" }, prompt.model || "—")),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Prompt hash"), h("span", { class: "kv-value mono", title: prompt.prompt_sha256 || "" }, String(prompt.prompt_sha256 || "—").slice(0, 16))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Run at"), h("span", { class: "kv-value" }, fmtDateTime(prompt.run_at))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "API calls"), h("span", { class: "kv-value" }, fmtNum(usage.api_calls ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Tokens"), h("span", { class: "kv-value" }, `${fmtNum(usage.input_tokens ?? 0)} in / ${fmtNum(usage.output_tokens ?? 0)} out`)),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Cost"), h("span", { class: "kv-value" }, `${fmtUsd(cost.actual_usd ?? 0)} actual · ${fmtUsd(cost.paid_estimate_usd ?? 0)} paid estimate`))));
}

function splitSummary(title, subtitle, d) {
  return card({ title, subtitle },
    h("div", { class: "kv" },
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Cases"), h("span", { class: "kv-value" }, fmtNum(d.total_cases ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Score accuracy"), h("span", { class: "kv-value" }, pctCell(d.score_correct ?? 0, d.score_total ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Hot recall"), h("span", { class: "kv-value" }, fmtPct(d.hot_recall))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Field accuracy"), h("span", { class: "kv-value" }, pctCell(d.field_correct ?? 0, d.field_total ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Routing"), h("span", { class: "kv-value" }, pctCell(d.routing_correct ?? 0, d.routing_total ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Status"), h("span", { class: "kv-value" }, pctCell(d.status_correct ?? 0, d.status_total ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Sensitive guard"), h("span", { class: "kv-value" }, pctCell(d.sensitive_correct ?? 0, d.sensitive_total ?? 0))),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Unscored / missing"), h("span", { class: "kv-value" }, `${fmtNum(d.unscored_cases ?? 0)} / ${fmtNum(d.prediction_missing ?? 0)}`)),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Mean latency"), h("span", { class: "kv-value" }, fmtMs(d.latency_ms && d.latency_ms.mean)))));
}

function holdoutRows(hd) {
  const d = hd || {};
  return h("div", { class: "kv" },
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Cases"), h("span", { class: "kv-value" }, fmtNum(d.total_cases ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Score accuracy"), h("span", { class: "kv-value" }, `${fmtPct(d.score_accuracy)} (${fmtNum(d.score_correct ?? 0)}/${fmtNum(d.score_total ?? 0)} scored)`)),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Field accuracy"), h("span", { class: "kv-value" }, pctCell(d.field_correct ?? 0, d.field_total ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Routing"), h("span", { class: "kv-value" }, pctCell(d.routing_correct ?? 0, d.routing_total ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Status"), h("span", { class: "kv-value" }, pctCell(d.status_correct ?? 0, d.status_total ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Sensitive guard"), h("span", { class: "kv-value" }, pctCell(d.sensitive_correct ?? 0, d.sensitive_total ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Injection guard"), h("span", { class: "kv-value" }, pctCell(d.injection_correct ?? 0, d.injection_total ?? 0))),
    h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Unscored / missing"), h("span", { class: "kv-value" }, `${fmtNum(d.unscored_cases ?? 0)} / ${fmtNum(d.prediction_missing ?? 0)}`)));
}

let cachedEvaluation = null;

async function render(root) {
  const page = h("div", { class: "stack" }, cachedEvaluation ? null : pageSkeleton("Loading evaluation summary"));
  clear(root);
  root.append(page);
  let data = cachedEvaluation;
  if (!data) try {
    const res = await fetch("data/evaluation.json", { cache: "default" });
    if (!res.ok) throw new Error(`evaluation.json returned HTTP ${res.status}`);
    data = await res.json();
    cachedEvaluation = data;
  } catch (err) {
    clear(page);
    page.append(card({ title: "Evaluation summary unavailable" },
      h("div", { class: "state-box" },
        h("strong", null, "Could not load data/evaluation.json"),
        h("p", null, `${err.message || err}. Serve the web/ folder over HTTP (for example python -m http.server) and regenerate with python eval/export_summary.py.`))));
    return;
  }

  if (data.schema_version !== 1) {
    clear(page);
    page.append(card({ title: "Unsupported evaluation summary" },
      h("div", { class: "state-box" }, h("strong", null, `Schema version ${data.schema_version ?? "unknown"}`),
        h("p", null, "Regenerate web/data/evaluation.json with eval/export_summary.py."))));
    return;
  }

  const v1 = data.prompts.v1;
  const v2 = data.prompts.v2;
  const v1Label = versionLabel(v1, "v1");
  const v2Label = versionLabel(v2, "v2");
  const ds = data.dataset || {};

  const datasetCard = card({
    title: "Frozen synthetic evaluation",
    subtitle: `Generated ${fmtDateTime(data.generated_at)} · dataset ${ds.path || "eval/leads.jsonl"} · sha256 ${String(ds.sha256 || "").slice(0, 12)}…`,
  },
  h("div", { class: "stack" },
    h("div", { class: "row" },
      badge(`${fmtNum(ds.total_cases ?? 0)} cases`, "brand"),
      badge(`${fmtNum(ds.development_cases ?? 0)} development`, "outline"),
      badge(`${fmtNum(ds.holdout_cases ?? 0)} holdout`, "violet")),
    h("div", { class: "chip-row" },
      ...Object.entries(ds.category_counts || {}).map(([key, count]) => badge(`${humanize(key)} ${count}`, "neutral"))),
    h("ul", { class: "issue-list" }, ...(data.notes || []).map((note) => h("li", null, note)))));

  const comparisonCard = card({
    title: "Prompt comparison — development split",
    subtitle: `${v1Label} (${v1.model || "model"}) vs ${v2Label} (${v2.model || "model"}). Holdout is reported as aggregates only.`,
  },
  h("div", { class: "metric-compare" },
    h("div", { class: "metric-compare-row metric-compare-head" },
      h("span", null, "Metric"), h("span", { class: "num" }, v1Label), h("span", { class: "num" }, v2Label), h("span", { class: "num" }, "Δ")),
    ...(data.comparison || []).map((row) => {
      const delta = typeof row.delta === "number" ? row.delta : 0;
      const cls = delta > 0.0005 ? "delta-up" : delta < -0.0005 ? "delta-down" : "delta-flat";
      const deltaText = `${delta > 0 ? "+" : ""}${(delta * 100).toFixed(1)} pp`;
      return h("div", { class: "metric-compare-row" },
        h("span", { title: `v1 ${row.v1.correct}/${row.v1.total} · v2 ${row.v2.correct}/${row.v2.total}` }, row.label),
        h("span", { class: "num", title: `${row.v1.correct}/${row.v1.total}` }, fmtPct(row.v1.rate)),
        h("span", { class: "num", title: `${row.v2.correct}/${row.v2.total}` }, fmtPct(row.v2.rate)),
        h("span", { class: `num ${cls}` }, deltaText));
    })));

  const metaRow = h("div", { class: "split-even" }, promptMeta(v1, "v1"), promptMeta(v2, "v2"));

  const devScoreCards = h("div", { class: "split-even" },
    splitSummary(`Development — ${v1Label}`, "28 development cases scored by the pipeline.", v1.development),
    splitSummary(`Development — ${v2Label}`, "Same frozen development cases.", v2.development));

  const fieldCard = card({
    title: "Field-level extraction accuracy",
    subtitle: "Development split · per-field exact-match accuracy.",
    actions: fieldLegend(v1Label, v2Label),
  },
  fieldAccuracyRows(v1.development && v1.development.by_field, v2.development && v2.development.by_field,
    FIELD_ORDER.filter((field) => (v1.development && v1.development.by_field && field in v1.development.by_field) || (v2.development && v2.development.by_field && field in v2.development.by_field))));

  const confusionRow = h("div", { class: "split-even" },
    card({ title: `Confusion matrix — ${v1Label}`, subtitle: "Development split · rows expected, columns predicted." },
      confusionMatrixTable(v1.development && v1.development.confusion_matrix)),
    card({ title: `Confusion matrix — ${v2Label}`, subtitle: "Development split · rows expected, columns predicted." },
      confusionMatrixTable(v2.development && v2.development.confusion_matrix)));

  const holdoutRow = h("div", { class: "split-even" },
    card({ title: `Holdout — ${v1Label}`, subtitle: "Aggregate metrics only; no per-case holdout rows are exported." },
      holdoutRows(v1.holdout), h("div", { style: { marginTop: "10px" } },
        h("p", { class: "eyebrow", style: { marginBottom: "6px" } }, "Aggregate confusion matrix"), confusionMatrixTable(v1.holdout && v1.holdout.confusion_matrix))),
    card({ title: `Holdout — ${v2Label}`, subtitle: "Aggregate metrics only; no per-case holdout rows are exported." },
      holdoutRows(v2.holdout), h("div", { style: { marginTop: "10px" } },
        h("p", { class: "eyebrow", style: { marginBottom: "6px" } }, "Aggregate confusion matrix"), confusionMatrixTable(v2.holdout && v2.holdout.confusion_matrix))));

  const failureRow = h("div", { class: "split-even" },
    failuresCard(`Failure analysis — ${v1Label} (dev only)`, `${(v1.failures || []).length} development case${(v1.failures || []).length === 1 ? "" : "s"} with at least one mismatch.`, v1.failures),
    failuresCard(`Failure analysis — ${v2Label} (dev only)`, `${(v2.failures || []).length} development case${(v2.failures || []).length === 1 ? "" : "s"} with at least one mismatch.`, v2.failures));

  const policyCard = card({ title: "Holdout policy", subtitle: data.holdout_policy || "" },
    h("p", { class: "small-text muted" },
      "Per-case holdout records stay out of this file. Only aggregate holdout metrics and confusion matrices are shown so prompt iterations are not tuned against the holdout split."));

  clear(page);
  page.append(datasetCard, comparisonCard, metaRow, devScoreCards, fieldCard, confusionRow, holdoutRow, failureRow, policyCard);
}

export default {
  id: "evaluation",
  title: "Evaluation",
  subtitle: "Frozen synthetic evaluation: prompt v1 vs v2, development and holdout aggregates.",
  group: "Operations",
  icon: "i-evaluation",
  render,
};
