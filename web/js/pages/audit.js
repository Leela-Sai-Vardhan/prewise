import {
  api,
  queryString,
  h,
  card,
  session,
  authGate,
  clear,
  fill,
  skeletonRows,
  errorState,
  fmtDateTime,
  fmtNum,
  fmtMs,
  humanize,
  badge,
} from "../core.js";
import { actionVariant } from "../lead-detail.js";

function jsonPre(label, value) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return h("div", { class: "detail-block" },
    h("p", { class: "detail-title" }, label),
    h("pre", { class: "pre-block" }, text === undefined || text === null ? "—" : text));
}

function isoFromLocal(value) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString();
}

async function render(root) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "The audit log contains masked AI inputs and decisions and is admin-only.",
      onSaved: () => { clear(root); render(root); },
    }));
    return;
  }
  const state = { lead_id: "", action: "", model: "", prompt_version: "", from: "", to: "", offset: 0, limit: 50 };
  const tableHost = h("div", null, skeletonRows(6, "Loading audit log"));
  const pageInfo = h("span", { class: "page-info" });
  let total = 0;
  let loadSeq = 0;

  const leadInput = h("input", { type: "text", placeholder: "Lead id", maxlength: 100 });
  const actionInput = h("input", { type: "text", placeholder: "e.g. send_reply", maxlength: 100 });
  const modelInput = h("input", { type: "text", placeholder: "e.g. gemini-…", maxlength: 100 });
  const versionInput = h("input", { type: "text", placeholder: "e.g. v2", maxlength: 50 });
  const fromInput = h("input", { type: "datetime-local", "aria-label": "From (local time)" });
  const toInput = h("input", { type: "datetime-local", "aria-label": "To (local time)" });

  function syncState() {
    state.lead_id = leadInput.value.trim();
    state.action = actionInput.value.trim();
    state.model = modelInput.value.trim();
    state.prompt_version = versionInput.value.trim();
    state.from = isoFromLocal(fromInput.value);
    state.to = isoFromLocal(toInput.value);
    state.offset = 0;
  }

  const prevBtn = h("button", { class: "btn secondary small", type: "button", onClick: () => changePage(-1) }, "Previous");
  const nextBtn = h("button", { class: "btn secondary small", type: "button", onClick: () => changePage(1) }, "Next");

  function changePage(direction) {
    const next = state.offset + direction * state.limit;
    if (next < 0) return;
    if (direction > 0 && next >= total) return;
    state.offset = next;
    load();
  }

  const filterForm = h("form", {
    class: "filters",
    onSubmit: (event) => {
      event.preventDefault();
      syncState();
      load();
    },
  },
  h("label", { class: "field" }, h("span", null, "Lead id"), leadInput),
  h("label", { class: "field" }, h("span", null, "Action"), actionInput),
  h("label", { class: "field" }, h("span", null, "Model"), modelInput),
  h("label", { class: "field" }, h("span", null, "Prompt version"), versionInput),
  h("label", { class: "field" }, h("span", null, "From"), fromInput),
  h("label", { class: "field" }, h("span", null, "To"), toInput),
  h("div", { class: "form-actions" },
    h("button", { class: "btn primary small", type: "submit" }, "Apply filters"),
    h("button", {
      class: "btn ghost small",
      type: "button",
      onClick: () => {
        for (const input of [leadInput, actionInput, modelInput, versionInput, fromInput, toInput]) input.value = "";
        syncState();
        load();
      },
    }, "Reset")));

  const filterCard = card({
    title: "Audit log",
    subtitle: "Masked inputs, model outputs, deterministic decisions, and token usage. Newest first.",
  }, filterForm);

  const tableCard = card({ flush: true },
    tableHost,
    h("div", { class: "pagination" }, pageInfo, h("span", { class: "spacer" }), prevBtn, nextBtn));

  clear(root);
  root.append(h("div", { class: "stack" }, filterCard, tableCard));

  function detailBlocks(entry) {
    const parts = [];
    if (entry.lead_id || entry.event_id) {
      parts.push(h("p", { class: "small-text muted" },
        `Lead ${entry.lead_id || "—"}${entry.event_id ? ` · Event ${entry.event_id}` : ""}`));
    }
    parts.push(jsonPre("Input (masked)", entry.input_masked ?? "—"));
    if (entry.model_output !== null && entry.model_output !== undefined) parts.push(jsonPre("Model output", entry.model_output));
    if (entry.decision !== null && entry.decision !== undefined) parts.push(jsonPre("Decision", entry.decision));
    return h("div", { class: "stack" }, ...parts);
  }

  function entryRows(entry) {
    const detailRow = h("tr", { hidden: true },
      h("td", { colspan: "7" }, detailBlocks(entry)));
    const toggle = h("button", { class: "btn ghost small", type: "button" }, "Inspect");
    const toggleDetail = () => {
      detailRow.hidden = !detailRow.hidden;
      toggle.textContent = detailRow.hidden ? "Inspect" : "Hide";
    };
    toggle.addEventListener("click", (event) => {
      event.stopPropagation();
      toggleDetail();
    });
    const row = h("tr", { class: "clickable", onClick: toggleDetail },
      h("td", { class: "nowrap" }, fmtDateTime(entry.created_at)),
      h("td", null, badge(humanize(entry.action || "entry"), actionVariant(entry.action))),
      h("td", { class: "mono" }, String(entry.lead_id || "—").slice(0, 10)),
      h("td", null,
        h("div", { class: "cell-main small-text" }, entry.model || "—"),
        h("div", { class: "cell-sub" }, entry.prompt_version || "—")),
      h("td", { class: "num" }, fmtMs(entry.latency_ms)),
      h("td", { class: "num" }, entry.input_tokens !== null || entry.output_tokens !== null
        ? `${fmtNum(entry.input_tokens ?? 0)} / ${fmtNum(entry.output_tokens ?? 0)}`
        : "—"),
      h("td", { class: "actions-cell" }, toggle));
    return [row, detailRow];
  }

  async function load() {
    const qs = queryString({
      lead_id: state.lead_id,
      action: state.action,
      model: state.model,
      prompt_version: state.prompt_version,
      from: state.from,
      to: state.to,
      limit: state.limit,
      offset: state.offset,
    });
    const seq = ++loadSeq;
    fill(tableHost, skeletonRows(6, "Loading audit log"));
    try {
      const pageData = await api(`/admin/audit${qs}`);
      if (seq !== loadSeq) return;
      const items = pageData.items || [];
      total = pageData.total ?? items.length;
      if (!items.length) {
        fill(tableHost, h("div", { class: "state-box" },
          h("strong", null, "No audit entries match"),
          h("p", null, "Try widening the filters or capture a lead to generate audit entries.")));
      } else {
        fill(tableHost, h("div", { class: "table-wrap" },
          h("table", { class: "table" },
            h("thead", null, h("tr", null,
              h("th", null, "Time"), h("th", null, "Action"), h("th", null, "Lead"),
              h("th", null, "Model / prompt"), h("th", { class: "num" }, "Latency"),
              h("th", { class: "num" }, "Tokens in/out"), h("th", { class: "actions-cell" }, ""))),
            h("tbody", null, ...items.flatMap(entryRows)))));
      }
      const from = total === 0 ? 0 : state.offset + 1;
      const to = Math.min(state.offset + state.limit, total);
      pageInfo.textContent = `Showing ${from}–${to} of ${total} entr${total === 1 ? "y" : "ies"}`;
      prevBtn.disabled = state.offset <= 0;
      nextBtn.disabled = state.offset + state.limit >= total;
    } catch (err) {
      if (seq !== loadSeq) return;
      fill(tableHost, errorState(err, load));
      pageInfo.textContent = "";
      prevBtn.disabled = true;
      nextBtn.disabled = true;
    }
  }

  await load();
}

export default {
  id: "audit",
  title: "Audit Log",
  subtitle: "AI inputs (masked), model outputs, decisions, and token usage.",
  group: "Workspace",
  icon: "i-audit",
  render,
};
