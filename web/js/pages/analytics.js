import {
  api,
  h,
  card,
  session,
  authGate,
  clear,
  pageSkeleton,
  errorState,
  fmtDateTime,
  fmtNum,
  fmtMs,
  fmtUsd,
  humanize,
} from "../core.js";
import { trendChart, hbarList, donutChart } from "../charts.js";

const STATUS_COLORS = {
  "new": "slate",
  "qualifying": "blue",
  "scored": "slate",
  "follow-up sent": "blue",
  "handed over": "violet",
  "nurture": "slate",
  "opted-out": "red",
  "closed": "slate",
};

function kpiCard(kpi) {
  const key = String(kpi.key || "").toLowerCase();
  const tone = key.includes("hot") ? " hot" : key.includes("warm") ? " warm" : "";
  return h("div", { class: "card kpi-card", title: kpi.description || kpi.unit || "" },
    h("span", { class: "kpi-label" }, kpi.label),
    h("span", { class: `kpi-value${tone}` }, kpi.display),
    kpi.formula ? h("span", { class: "kpi-formula" }, kpi.formula) : null);
}

function kv(rows) {
  return h("div", { class: "kv" }, ...rows.map(([key, value]) => h("div", { class: "kv-row" },
    h("span", { class: "kv-key" }, key),
    h("span", { class: "kv-value" }, value))));
}

async function render(root) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "Analytics are computed server-side from synthetic workflow data and require admin access.",
      onSaved: () => { clear(root); render(root); },
    }));
    return;
  }
  const page = h("div", { class: "stack" }, pageSkeleton("Loading analytics"));
  clear(root);
  root.append(page);
  try {
    const data = await api("/admin/metrics");
    const a = data.analytics;
    const windowLabel = `${fmtDateTime(data.range.start)} → ${fmtDateTime(data.range.end)} · ${data.range.granularity} buckets · ${data.range.timezone}`;
    const statusItems = (a.status_distribution || []).map((item) => ({
      ...item,
      color: STATUS_COLORS[String(item.label || item.key).toLowerCase()] || "slate",
    }));
    const latency = a.latency || {};
    const usage = a.usage || {};

    const kpis = h("div", { class: "kpi-grid" }, ...(a.kpis || []).map(kpiCard));

    const trendCard = card({
      title: "Lead volume & score mix",
      subtitle: windowLabel,
    }, trendChart(a.trend));

    const funnelCard = card({
      title: "Funnel & score distribution",
      subtitle: "Stage conversion and scored label share.",
    },
    h("div", { class: "stack" },
      hbarList(a.funnel, {
        value: (stage) => `${fmtNum(stage.count)}${stage.rate !== null && stage.rate !== undefined ? ` · ${(stage.rate * 100).toFixed(0)}%` : ""}`,
      }),
      h("div", { style: { borderTop: "1px solid var(--border)", paddingTop: "12px" } },
        donutChart(a.score_distribution, { centerLabel: "Scored" }))));

    const routingCard = card({
      title: "Routing decisions",
      subtitle: "Where leads were sent by deterministic routing.",
    }, hbarList(a.routing_distribution));

    const channelCard = card({
      title: "Message channels",
      subtitle: "Inbound and outbound messages by channel.",
    }, hbarList(a.channel_distribution));

    const statusCard = card({
      title: "Status & source mix",
      subtitle: "Workflow state and capture source for leads in the window.",
    },
    h("div", { class: "stack" },
      h("div", null, h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, "Lead status"),
        hbarList(statusItems)),
      h("div", { style: { borderTop: "1px solid var(--border)", paddingTop: "12px" } },
        h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, "Source"),
        hbarList(a.source_distribution))));

    const latencyCard = card({
      title: "AI response latency",
      subtitle: "Measured across recorded model calls.",
    }, kv([
      ["Samples", fmtNum(latency.count ?? 0)],
      ["Mean", fmtMs(latency.mean_ms)],
      ["p50", fmtMs(latency.p50_ms)],
      ["p95", fmtMs(latency.p95_ms)],
      ["Max", fmtMs(latency.max_ms)],
    ]));

    const basis = `$${usage.input_usd_per_mtok ?? 0.1} / 1M input · $${usage.output_usd_per_mtok ?? 0.4} / 1M output`;
    const usageCard = card({
      title: "AI usage & cost estimate",
      subtitle: "Token usage recorded in audit entries; paid-price estimate.",
    }, kv([
      ["Model calls", fmtNum(usage.calls ?? 0)],
      ["Input tokens", fmtNum(usage.input_tokens ?? 0)],
      ["Output tokens", fmtNum(usage.output_tokens ?? 0)],
      ["Estimated cost", fmtUsd(usage.estimated_cost_usd ?? 0)],
      ["Price basis", basis],
    ]));

    clear(page);
    page.append(
      kpis,
      h("div", { class: "split" }, trendCard, funnelCard),
      h("div", { class: "split-even" }, routingCard, channelCard),
      h("div", { class: "split-even" }, statusCard, h("div", { class: "stack" }, latencyCard, usageCard)));
  } catch (err) {
    clear(page);
    page.append(errorState(err, () => { clear(root); render(root); }));
  }
}

export default {
  id: "analytics",
  title: "Analytics",
  subtitle: "Score, routing, status, latency, and AI usage over the tracked window.",
  group: "Operations",
  icon: "i-analytics",
  render,
};
