import {
  api,
  h,
  fill,
  clear,
  badge,
  scoreBadge,
  statusBadge,
  humanize,
  fmtDateTime,
  fmtMs,
  timeEl,
  toast,
  errText,
  skeletonRows,
  errorState,
} from "./core.js?v=20261229a";

export function actionVariant(action) {
  const key = String(action || "").toLowerCase();
  if (key.includes("opt_out") || key.includes("suppress") || key.includes("reject")) return "danger";
  if (key.includes("handover") || key.includes("book")) return "violet";
  if (key.includes("send") || key.includes("reply") || key.includes("clarif")) return "info";
  if (key.includes("nurture")) return "cold";
  if (key.includes("flag") || key.includes("review") || key.includes("human")) return "warning";
  if (key.includes("score") || key.includes("qualif")) return "brand";
  return "neutral";
}

function preBlock(label, value) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return h("div", { class: "detail-block" },
    h("p", { class: "detail-title" }, label),
    h("pre", { class: "pre-block" }, text === undefined || text === null ? "—" : text));
}

export function auditEntryView(entry, { open = false } = {}) {
  const tokens = entry.input_tokens !== null || entry.output_tokens !== null
    ? ` · ${entry.input_tokens ?? 0} in / ${entry.output_tokens ?? 0} out tokens`
    : "";
  const summary = h("summary", { class: "row", style: { cursor: "pointer", gap: "8px" } },
    badge(humanize(entry.action || "entry"), actionVariant(entry.action)),
    h("span", { class: "small-text muted" },
      `${entry.model || "—"} · ${entry.prompt_version || "—"} · ${fmtMs(entry.latency_ms)} · ${fmtDateTime(entry.created_at)}${tokens}`));
  const body = h("div", { class: "stack-sm", style: { marginTop: "10px" } },
    entry.lead_id ? h("p", { class: "small-text muted" }, `Lead ${entry.lead_id}${entry.event_id ? ` · Event ${entry.event_id}` : ""}`) : null,
    preBlock("Input (masked)", entry.input_masked ?? "—"),
    entry.model_output !== null ? preBlock("Model output", entry.model_output) : null,
    entry.decision !== null ? preBlock("Decision", entry.decision) : null);
  return h("details", { class: "failure-item", open: open || false }, summary, body);
}

export function threadView(messages) {
  const rows = [...(messages || [])].sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
  if (!rows.length) return h("div", { class: "empty" }, "No messages yet for this lead.");
  return h("div", { class: "thread" },
    ...rows.map((message) => {
      const direction = String(message.direction || "").toLowerCase();
      const meta = `${humanize(direction || "message")} · ${message.channel || "—"} · ${fmtDateTime(message.created_at)} · ${message.status || "—"}`;
      return h("div", { class: `bubble ${direction === "outbound" ? "out" : "in"}` },
        h("div", { class: "bubble-meta" }, meta),
        h("div", { class: "bubble-body" }, message.body || ""));
    }));
}

export function composer(leadId, onSent) {
  const area = h("textarea", { placeholder: "Write a manual reply…", "aria-label": "Reply message", maxlength: 10000, required: true });
  const feedback = h("p", { class: "feedback", role: "status" });
  const button = h("button", { class: "btn primary small", type: "submit" }, "Send reply");
  const form = h("form", {
    class: "composer",
    onSubmit: async (event) => {
      event.preventDefault();
      const message = area.value.trim();
      if (!message) return;
      button.disabled = true;
      feedback.textContent = "Sending…";
      feedback.className = "feedback";
      try {
        const decision = await api(`/admin/leads/${encodeURIComponent(leadId)}/reply`, {
          method: "POST",
          body: { message },
        });
        area.value = "";
        feedback.textContent = "";
        const detail = decision && decision.error ? ` — ${decision.error}` : "";
        toast(`Reply processed: ${humanize(decision.action || "recorded")}${detail}`, decision.error ? "error" : "success");
        if (onSent) await onSent(decision);
      } catch (err) {
        feedback.textContent = errText(err);
        feedback.className = "feedback error";
      } finally {
        button.disabled = false;
      }
    },
  }, area, h("div", { class: "form-actions" },
    button,
    h("span", { class: "muted small-text" }, "Outbound mail is dry-run unless delivery is configured and allowlisted."),
    feedback));
  return form;
}

function kv(rows) {
  return h("div", { class: "kv" },
    ...rows.map(([key, value]) => h("div", { class: "kv-row" },
      h("span", { class: "kv-key" }, key),
      h("span", { class: "kv-value" }, value ?? "—"))));
}

function extractedRows(extracted) {
  const ex = extracted || {};
  const flags = [];
  if (ex.spam) flags.push("spam");
  if (ex.student) flags.push("student");
  for (const flag of ex.sensitive_flags || []) flags.push(humanize(flag));
  const rows = [
    ["Need summary", ex.need_summary || "—"],
    ["Service fit", humanize(ex.service_fit || "unclear")],
    ["Budget", humanize(ex.budget || "unknown")],
    ["Timeline", humanize(ex.timeline || "unknown")],
    ["Decision maker", humanize(ex.decision_maker || "unknown")],
    ["Company", ex.company || "—"],
    ["Location", ex.location || "—"],
    ["Language", ex.language || "—"],
    ["Flags", flags.length ? flags.join(", ") : "none"],
  ];
  return rows;
}

function signalList(signals) {
  const rows = signals || [];
  if (!rows.length) return h("div", { class: "empty" }, "No scoring signals recorded.");
  return h("ul", { class: "signal-list" },
    ...rows.map((signal) => {
      const points = signal.points !== undefined ? `${signal.points}/${signal.max_points ?? "?"} pts` : "";
      const value = signal.value !== undefined && signal.value !== null ? humanize(signal.value) : "";
      const quotes = Array.isArray(signal.evidence) && signal.evidence.length
        ? h("div", { class: "small-text muted", style: { marginTop: "3px" } }, `“${signal.evidence.join("” · “")}”`)
        : null;
      return h("li", null,
        h("div", { class: "row", style: { gap: "6px" } },
          h("strong", null, humanize(signal.signal || signal.key || "signal")),
          value ? h("span", { class: "muted" }, value) : null,
          points ? h("span", { class: "badge outline" }, points) : null),
        quotes);
    }));
}

function detailSection(title, ...children) {
  return h("section", { class: "detail-block" },
    h("h3", { class: "detail-title" }, title),
    ...children);
}

export function detailBody(detail, { onChanged } = {}) {
  const lead = detail.lead;
  const extracted = lead.extracted || {};
  const evidence = Array.isArray(extracted.evidence) ? extracted.evidence : [];
  const activity = h("div", { class: "timeline" },
    ...(detail.activities || []).map((item) => {
      const detailText = item.detail && Object.keys(item.detail).length ? JSON.stringify(item.detail) : "";
      return h("div", { class: "timeline-item" },
        h("span", { class: "timeline-dot", "aria-hidden": "true" }),
        h("div", { class: "timeline-body" },
          h("div", { class: "timeline-title" }, humanize(item.type)),
          h("div", { class: "timeline-meta" }, `${item.actor || "system"} · ${fmtDateTime(item.created_at)}${detailText ? ` · ${detailText}` : ""}`)));
    }));
  const emptyActivity = !(detail.activities || []).length ? h("div", { class: "empty" }, "No activity recorded.") : null;
  const audit = (detail.audit || []).length
    ? h("div", null, ...detail.audit.map((entry, index) => auditEntryView(entry, { open: index === 0 })))
    : h("div", { class: "empty" }, "No audit entries for this lead.");

  return h("div", { class: "stack" },
    h("div", { class: "row" },
      scoreBadge(lead.score),
      statusBadge(lead.status),
      badge(`Owner: ${lead.owner || "system"}`, "outline"),
      lead.opted_out ? badge("Opted out", "danger") : null,
      badge(`${lead.message_count ?? 0}/4 messages`, messageVariant(lead.message_count)),
      badge(`${lead.questions_asked ?? 0}/2 questions`, "outline")),
    h("div", { class: "kv" },
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Score"), h("span", { class: "kv-value" },
        `${lead.points ?? "—"} pts${lead.confidence !== null && lead.confidence !== undefined ? ` · confidence ${(lead.confidence * 100).toFixed(0)}%` : ""}`)),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Reason"), h("span", { class: "kv-value" }, lead.reason || "—")),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Contact"), h("span", { class: "kv-value" },
        [lead.email, lead.phone, lead.ig_handle].filter(Boolean).join(" · ") || "—")),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Source / id"), h("span", { class: "kv-value mono" }, `${lead.source} · ${lead.id}`)),
      h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Updated"), h("span", { class: "kv-value" }, timeEl(lead.updated_at))),
    ),
    detailSection("Scoring signals", signalList(lead.signals)),
    detailSection("Extracted fields", kv(extractedRows(extracted))),
    detailSection("Evidence quotes", evidence.length
      ? h("ul", { class: "evidence-list" },
          ...evidence.map((item) => h("li", null,
            h("span", { class: "eyebrow" }, humanize(item.field)),
            h("div", { class: "evidence-quote" }, `“${item.quote}”`))))
      : h("div", { class: "empty" }, "No evidence quotes recorded.")),
    detailSection("Activity timeline", activity, emptyActivity),
    detailSection("AI audit trail", audit),
    detailSection("Messages", threadView(detail.messages)),
    composer(lead.id, onChanged));
}

function messageVariant(count) {
  if ((count ?? 0) >= 4) return "warning";
  return "outline";
}

let activeLeadId = null;
let activeHandlers = {};

export function closeDetailDrawer() {
  activeLeadId = null;
  activeHandlers = {};
  const drawer = document.getElementById("drawer");
  const backdrop = document.getElementById("drawerBackdrop");
  if (drawer) drawer.hidden = true;
  if (backdrop) backdrop.hidden = true;
}

async function loadDrawer(leadId) {
  const title = document.getElementById("drawerTitle");
  const body = document.getElementById("drawerBody");
  fill(body, skeletonRows(4, "Loading lead detail"));
  try {
    const detail = await api(`/admin/leads/${encodeURIComponent(leadId)}`);
    if (activeLeadId !== leadId) return;
    title.textContent = detail.lead.name || detail.lead.email || detail.lead.ig_handle || detail.lead.id.slice(0, 8);
    fill(body, detailBody(detail, {
      onChanged: async () => {
        await loadDrawer(leadId);
        if (activeHandlers.onChanged) activeHandlers.onChanged();
      },
    }));
  } catch (err) {
    if (activeLeadId !== leadId) return;
    title.textContent = "Lead detail";
    clear(body);
    body.append(errorState(err, () => loadDrawer(leadId)));
  }
}

export async function openDetailDrawer(leadId, { onChanged } = {}) {
  activeLeadId = leadId;
  activeHandlers = { onChanged };
  const drawer = document.getElementById("drawer");
  const backdrop = document.getElementById("drawerBackdrop");
  document.getElementById("drawerTitle").textContent = "Lead";
  drawer.hidden = false;
  backdrop.hidden = false;
  await loadDrawer(leadId);
}
