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
  timeEl,
  humanize,
  badge,
} from "../core.js";
import { hbarList } from "../charts.js";
import { auditEntryView } from "../lead-detail.js";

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

const STATUS_TEXT = {
  ok: "Healthy",
  attention: "Needs attention",
  idle: "Idle",
  unconfigured: "Not configured",
};

function statTile(label, value, tone = "") {
  return h("div", { class: "card kpi-card" },
    h("span", { class: "kpi-label" }, label),
    h("span", { class: `kpi-value${tone}` }, fmtNum(value)));
}

function capCard(label, enabled, onText, offText) {
  return h("div", { class: `cap-card ${enabled ? "on" : "off"}` },
    h("div", { class: "row", style: { gap: "6px" } },
      h("strong", null, label),
      badge(enabled ? "On" : "Off", enabled ? "success" : "warning")),
    h("span", { class: "muted" }, enabled ? onText : offText));
}

function stageCard(stage) {
  return h("div", { class: `stage-card ${stage.status}` },
    h("div", { class: "stage-top" },
      h("span", { class: "stage-label" }, stage.label),
      h("span", { class: "row", style: { gap: "5px" } },
        h("span", { class: `status-dot ${stage.status}`, "aria-hidden": "true" }),
        h("span", { class: `small-text status-text-${stage.status}` }, STATUS_TEXT[stage.status] || stage.status))),
    h("p", { class: "stage-summary" }, stage.summary),
    h("div", { class: "stage-nums" },
      h("span", null, `Events ${fmtNum(stage.count)}`),
      h("span", null, `Errors ${fmtNum(stage.errors)}`)));
}

async function render(root) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "Automation health and the retry queue are admin-only.",
      onSaved: () => { clear(root); render(root); },
    }));
    return;
  }
  const page = h("div", { class: "stack" }, pageSkeleton("Loading automation health"));
  clear(root);
  root.append(page);
  try {
    const data = await api("/admin/automation");
    const counts = data.counts || {};
    const caps = data.capabilities || {};
    const windowLabel = `${fmtDateTime(data.range.start)} → ${fmtDateTime(data.range.end)}`;

    const capsCard = card({
      title: "Capabilities & delivery mode",
      subtitle: `${windowLabel} · ${data.range.granularity} buckets`,
    },
    h("div", { class: "stack" },
      h("div", { class: "cap-grid" },
        capCard("Email delivery", caps.email_delivery_configured, "Real outbound email is enabled for allowlisted recipients.", "Dry-run only: replies are stored, not emailed."),
        capCard("Cal.com booking", caps.calcom_configured, "Booking links are included in handovers.", "Booking handover runs without a live scheduling link."),
        capCard("Manual retry", caps.manual_retry_supported, "Operators can retry failed jobs from the console.", "Not exposed by the API — recovery happens on the task tick.")),
      h("p", { class: "small-text muted" }, caps.note || "")));

    const countsGrid = h("div", { class: "kpi-grid" },
      statTile("Webhook events", counts.webhook_events_total),
      statTile("Events processed", counts.webhook_events_processed),
      statTile("Events failed", counts.webhook_events_failed, counts.webhook_events_failed ? " cold" : ""),
      statTile("Errors pending", counts.errors_pending, counts.errors_pending ? " warm" : ""),
      statTile("Inbound messages", counts.messages_inbound),
      statTile("Outbound messages", counts.messages_outbound),
      statTile("Failed messages", counts.messages_failed, counts.messages_failed ? " warm" : ""),
      statTile("AI calls", counts.ai_calls));

    const stagesCard = card({
      title: "Pipeline stage health",
      subtitle: "Capture, processing, and delivery status for the tracked window.",
    }, h("div", { class: "stage-grid" }, ...(data.stages || []).map(stageCard)));

    const errorQueue = data.error_queue || [];
    const errorCard = card({
      title: `Retry queue${errorQueue.length ? ` (${errorQueue.length})` : ""}`,
      subtitle: "Failures waiting for the next task tick.",
      flush: true,
    }, errorQueue.length
      ? h("div", { class: "table-wrap" },
          h("table", { class: "table table-compact" },
            h("thead", null, h("tr", null,
              h("th", null, "Stage"), h("th", null, "State"), h("th", { class: "num" }, "Attempts"),
              h("th", null, "Last error"), h("th", null, "Next retry"), h("th", null, "Created"))),
            h("tbody", null, ...errorQueue.map((item) => h("tr", null,
              h("td", null, badge(humanize(item.stage), "warning")),
              h("td", null, humanize(item.state)),
              h("td", { class: "num" }, fmtNum(item.attempts)),
              h("td", null, h("span", { class: "small-text" }, item.last_error || "—")),
              h("td", { class: "nowrap" }, fmtDateTime(item.next_retry_at)),
              h("td", { class: "nowrap" }, timeEl(item.created_at)))))))
      : h("div", { class: "empty" }, "No pending errors. Failed jobs would appear here with retry timing."));

    const statusItems = (data.status_distribution || []).map((item) => ({
      ...item,
      color: STATUS_COLORS[String(item.label || item.key).toLowerCase()] || "slate",
    }));
    const distCard = card({
      title: "Queues & status mix",
      subtitle: "Message outcomes and lead status distribution.",
    },
    h("div", { class: "stack" },
      h("div", null,
        h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, "Outbound message status"),
        hbarList(data.message_status || [], { empty: "No outbound messages in this window." })),
      h("div", null,
        h("p", { class: "eyebrow", style: { marginBottom: "8px" } }, "Lead status"),
        hbarList(statusItems, { empty: "No leads in this window." }))));

    const executions = data.recent_executions || [];
    const execCard = card({
      title: "Recent executions",
      subtitle: "Newest first — expand to inspect masked inputs and decisions.",
      foot: h("a", { href: "#/audit" }, "Open full audit log →"),
    }, executions.length
      ? h("div", null, ...executions.slice(0, 6).map((entry) => auditEntryView(entry)))
      : h("div", { class: "empty" }, "No executions recorded in this window."));

    clear(page);
    page.append(
      capsCard,
      countsGrid,
      stagesCard,
      errorCard,
      h("div", { class: "split-even" }, distCard, execCard));
  } catch (err) {
    clear(page);
    page.append(errorState(err, () => { clear(root); render(root); }));
  }
}

export default {
  id: "automation",
  title: "Automation",
  subtitle: "Pipeline stages, capture health, delivery capabilities, and retryable failures.",
  group: "Operations",
  icon: "i-automation",
  render,
};
