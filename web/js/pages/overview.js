import {
  api,
  h,
  card,
  session,
  authGate,
  clear,
  loadingBox,
  errorState,
  fmtDateTime,
  fmtNum,
  timeEl,
  humanize,
  badge,
} from "../core.js";
import { trendChart, hbarList, donutChart } from "../charts.js";
import { auditEntryView } from "../lead-detail.js";

let cachedOverviewData = null;

function overviewSkeleton() {
  return h("div", { class: "stack", "aria-busy": "true", "aria-label": "Loading overview metrics" },
    h("div", { class: "kpi-grid" },
      h("div", { class: "card skeleton skeleton-kpi" }),
      h("div", { class: "card skeleton skeleton-kpi" }),
      h("div", { class: "card skeleton skeleton-kpi" }),
      h("div", { class: "card skeleton skeleton-kpi" })),
    h("div", { class: "split" },
      h("div", { class: "card skeleton skeleton-card" }),
      h("div", { class: "card skeleton skeleton-card" })),
    h("div", { class: "split-even" },
      h("div", { class: "card skeleton skeleton-card" }),
      h("div", { class: "card skeleton skeleton-card" })));
}

function kpiCard(kpi) {
  const key = String(kpi.key || "").toLowerCase();
  const tone = key.includes("hot") ? " hot" : key.includes("warm") ? " warm" : "";
  const sub = kpi.description || kpi.unit || "";
  return h("div", { class: "card kpi-card", title: sub },
    h("span", { class: "kpi-label" }, kpi.label),
    h("span", { class: `kpi-value${tone}` }, kpi.display),
    kpi.formula ? h("span", { class: "kpi-formula" }, kpi.formula) : null);
}

function reviewAlert(item) {
  const lead = item.lead || {};
  const title = lead.name || lead.email || lead.ig_handle || lead.id.slice(0, 8);
  return h("div", { class: "review-item" },
    h("div", { class: "review-head" },
      h("span", { class: "lead-name" }, title),
      badge(humanize(item.primary_category || "review"), "warning"),
      h("span", { class: "spacer" }),
      h("span", { class: "small-text muted" }, timeEl(item.awaiting_since))),
    h("p", { class: "review-summary" }, item.summary || lead.reason || "Awaiting human review."),
    item.last_message ? h("p", { class: "review-quote" }, item.last_message) : null,
    h("div", { role: "none" },
      h("a", { class: "btn secondary small", href: "#/review" }, "Open human review")));
}

function activityList(items) {
  if (!items.length) return h("div", { class: "empty" }, "No activity recorded yet.");
  return h("div", { class: "timeline" },
    ...items.map((item) => h("div", { class: "timeline-item" },
      h("span", { class: "timeline-dot", "aria-hidden": "true" }),
      h("div", { class: "timeline-body" },
        h("div", { class: "timeline-title" }, humanize(item.type)),
        h("div", { class: "timeline-meta" }, `${item.actor || "system"} · ${fmtDateTime(item.created_at)} · lead ${String(item.lead_id || "").slice(0, 8)}`)))));
}

async function render(root) {
  if (!session.adminToken) {
    cachedOverviewData = null;
    root.append(authGate({
      description: "Overview metrics are admin-only. Enter the token to load live pipeline health.",
      onSaved: () => { clear(root); render(root); },
    }));
    return;
  }
  const page = h("div", { class: "stack" });
  root.append(page);

  function draw(data) {
    const overview = data.overview;
    const windowLabel = `${fmtDateTime(data.range.start)} → ${fmtDateTime(data.range.end)} (${data.range.granularity} buckets)`;
    const alerts = overview.review_alerts || [];
    const activity = overview.recent_activity || [];
    const executions = overview.recent_executions || [];

    const kpiGrid = h("div", { class: "kpi-grid" }, ...overview.kpis.map(kpiCard));

    const trendCard = card({
      title: "Lead volume by score",
      subtitle: `Created leads · ${windowLabel}`,
    }, trendChart(overview.trend));

    const alertsCard = card({
      title: `Review alerts${alerts.length ? ` (${alerts.length})` : ""}`,
      subtitle: "Sensitive, low-confidence, or requested handovers awaiting a human.",
      actions: h("a", { class: "btn secondary small", href: "#/review" }, "Review queue"),
    }, alerts.length ? h("div", { class: "review-alerts-scroll" }, ...alerts.map(reviewAlert)) : h("div", { class: "empty" }, "Nothing awaiting review. Queue is clear."));

    const funnelCard = card({
      title: "Conversion funnel",
      subtitle: "Distinct leads reaching each tracked stage.",
    }, hbarList(overview.funnel, {
      value: (stage) => `${fmtNum(stage.count)}${stage.rate !== null && stage.rate !== undefined ? ` · ${(stage.rate * 100).toFixed(0)}%` : ""}`,
    }));

    const scoreTotal = (overview.score_distribution || []).reduce((sum, item) => sum + (Number(item.count) || 0), 0);
    const distCard = card({
      title: "Score & source mix",
      subtitle: "Share of leads in the window.",
    },
    h("div", { class: "stack" },
      h("div", null, h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, "Score mix"),
        donutChart(overview.score_distribution, { centerLabel: "Leads" })),
      h("div", null, h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, `Sources · ${fmtNum(scoreTotal)} leads`),
        hbarList(overview.source_distribution, { total: scoreTotal }))));

    const activityCard = card({
      title: "Recent activity",
      subtitle: "Latest workflow actions across all leads.",
      foot: h("a", { href: "#/leads" }, "Browse all leads →"),
    }, activityList(activity.slice(0, 8)));

    const executionCard = card({
      title: "Recent AI executions",
      subtitle: "Latest masked inputs, outputs, and decisions.",
      foot: h("a", { href: "#/audit" }, "Open full audit log →"),
    }, executions.length
      ? h("div", null, ...executions.slice(0, 4).map((entry) => auditEntryView(entry)))
      : h("div", { class: "empty" }, "No AI executions recorded yet."));

    clear(page);
    page.append(
      kpiGrid,
      h("div", { class: "split" }, trendCard, alertsCard),
      h("div", { class: "split-even" }, funnelCard, distCard),
      h("div", { class: "split-even" }, activityCard, executionCard));
  }

  if (cachedOverviewData) {
    draw(cachedOverviewData);
  } else {
    page.append(overviewSkeleton());
  }

  try {
    const data = await api("/admin/metrics");
    cachedOverviewData = data;
    if (page.isConnected) draw(data);
  } catch (err) {
    if (!cachedOverviewData && page.isConnected) {
      clear(page);
      page.append(errorState(err, () => { clear(root); render(root); }));
    }
  }
}

export default {
  id: "overview",
  title: "Overview",
  subtitle: "Live pipeline health, activity, and items awaiting a human.",
  group: "Monitor",
  icon: "i-overview",
  render,
};
