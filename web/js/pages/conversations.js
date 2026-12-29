import {
  api,
  apiWithTotal,
  h,
  card,
  session,
  authGate,
  clear,
  fill,
  skeletonRows,
  errorState,
  scoreBadge,
  statusBadge,
  badge,
  timeEl,
  humanize,
} from "../core.js";
import { threadView, composer } from "../lead-detail.js";

async function render(root, ctx = {}) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "Conversation threads and manual replies are admin-only.",
      onSaved: () => { clear(root); render(root, ctx); },
    }));
    return;
  }
  const params = ctx.params || [];
  let selectedId = params[0] ? decodeURIComponent(params[0]) : null;
  let leads = [];
  let filterText = "";
  let threadSeq = 0;

  const listHost = h("div", null, skeletonRows(5, "Loading conversations"));
  const panelHost = h("section", { class: "card" }, h("div", { class: "state-box" },
    h("strong", null, "Select a lead"),
    h("p", null, "Pick a conversation to read the thread and send a manual reply.")));

  const searchInput = h("input", {
    type: "search",
    placeholder: "Filter loaded leads…",
    "aria-label": "Filter conversations",
    onInput: (event) => { filterText = event.target.value.trim().toLowerCase(); drawList(); },
  });

  const listCard = card({
    title: "Conversations",
    subtitle: "Most recently updated leads.",
    flush: true,
  },
  h("div", { style: { padding: "12px 14px 10px" } }, searchInput),
  listHost);

  clear(root);
  root.append(h("div", { class: "conversation-layout" }, listCard, panelHost));

  function leadLabel(lead) {
    return lead.name || lead.email || lead.ig_handle || lead.id.slice(0, 8);
  }

  function selectLead(id, { updateHash = true } = {}) {
    selectedId = id;
    if (updateHash) history.replaceState(null, "", `#/conversations/${encodeURIComponent(id)}`);
    drawList();
    loadThread(id);
  }

  function drawList() {
    if (!leads.length) {
      fill(listHost, h("div", { class: "empty" }, "No leads captured yet."));
      return;
    }
    const filter = (lead) => {
      if (!filterText) return true;
      const hay = [lead.name, lead.email, lead.ig_handle, lead.phone, lead.reason, lead.extracted && lead.extracted.need_summary]
        .filter(Boolean).join(" ").toLowerCase();
      return hay.includes(filterText);
    };
    const rows = leads.filter(filter);
    if (!rows.length) {
      fill(listHost, h("div", { class: "empty" }, "No loaded leads match that filter."));
      return;
    }
    fill(listHost, h("div", { class: "lead-list" },
      ...rows.map((lead) => {
        const need = (lead.extracted && lead.extracted.need_summary) || lead.reason || lead.id;
        return h("button", {
          type: "button",
          class: `lead-list-item${lead.id === selectedId ? " active" : ""}`,
          onClick: () => selectLead(lead.id),
        },
        h("span", { class: "lead-title" }, h("span", { class: "truncate" }, leadLabel(lead)), scoreBadge(lead.score)),
        h("span", { class: "lead-sub" }, need),
        h("span", { class: "lead-sub" }, `${lead.owner || "system"} · `, timeEl(lead.updated_at), ` · ${lead.message_count ?? 0}/4 msgs`));
      })));
  }

  async function loadLeads() {
    try {
      const result = await apiWithTotal("/admin/leads?limit=50&sort=updated_at&order=desc");
      leads = result.data || [];
      if (!selectedId && leads.length) {
        selectedId = leads[0].id;
        history.replaceState(null, "", `#/conversations/${encodeURIComponent(selectedId)}`);
      }
      drawList();
      if (!leads.length) {
        fill(panelHost, h("div", { class: "state-box" },
          h("strong", null, "No conversations yet"),
          h("p", null, "Capture a lead from Demo & Capture to start a thread.")));
      }
    } catch (err) {
      fill(listHost, errorState(err, loadLeads));
    }
  }

  async function loadThread(id) {
    const seq = ++threadSeq;
    fill(panelHost, skeletonRows(4, "Loading conversation"));
    try {
      const detail = await api(`/admin/leads/${encodeURIComponent(id)}`);
      if (seq !== threadSeq || selectedId !== id) return;
      const lead = detail.lead;
      const head = h("div", { class: "card-head" },
        h("div", null,
          h("h2", { class: "card-title" }, leadLabel(lead)),
          h("p", { class: "card-sub" }, [lead.email, lead.phone, lead.ig_handle].filter(Boolean).join(" · ") || lead.id)),
        h("div", { class: "row" },
          scoreBadge(lead.score),
          statusBadge(lead.status),
          badge(`Owner: ${lead.owner || "system"}`, "outline"),
          h("a", { class: "btn ghost small", href: `#/leads/${encodeURIComponent(lead.id)}` }, "Lead detail")));
      const summary = h("div", { class: "card-body", style: { paddingBottom: "10px", paddingTop: "12px" } },
        h("p", { class: "small-text muted" },
          `${humanize(lead.source || "lead")} · ${lead.reason || "No scoring reason yet."} · Updated `,
          timeEl(lead.updated_at)));
      clear(panelHost);
      panelHost.append(
        head,
        summary,
        threadView(detail.messages),
        composer(lead.id, async () => {
          await Promise.all([loadLeads(), loadThread(lead.id)]);
        }));
    } catch (err) {
      if (seq !== threadSeq || selectedId !== id) return;
      fill(panelHost, errorState(err, () => loadThread(id)));
    }
  }

  if (selectedId) {
    await Promise.all([loadLeads(), loadThread(selectedId)]);
  } else {
    await loadLeads();
    if (selectedId) await loadThread(selectedId);
  }
}

export default {
  id: "conversations",
  title: "Conversations",
  subtitle: "Inbound and outbound messages per lead, with manual reply (dry-run safe).",
  group: "Monitor",
  icon: "i-chat",
  render,
};
