import {
  apiWithTotal,
  queryString,
  h,
  card,
  session,
  authGate,
  clear,
  fill,
  skeletonRows,
  errorState,
  badge,
  scoreBadge,
  statusBadge,
  humanize,
  timeEl,
  debounce,
} from "../core.js";
import { openDetailDrawer } from "../lead-detail.js";

const STATUSES = ["New", "Qualifying", "Scored", "Follow-up Sent", "Handed Over", "Nurture", "Opted-out", "Closed"];

function selectControl(label, options, value, onChange) {
  const select = h("select", { onChange: () => onChange(select.value) },
    ...options.map(([val, text]) => h("option", { value: val, selected: val === value }, text)));
  select.value = value;
  return h("label", { class: "field" }, h("span", null, label), select);
}

async function render(root, ctx = {}) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "Lead records and their AI audit trails are admin-only.",
      onSaved: () => { clear(root); render(root, ctx); },
    }));
    return;
  }
  const params = ctx.params || [];
  const state = {
    q: "",
    classification: "",
    source: "",
    status: "",
    confMin: "",
    sort: "updated_at|desc",
    offset: 0,
    limit: 20,
  };
  const tableHost = h("div", null, skeletonRows(6, "Loading leads"));
  let loadSeq = 0;
  const pageInfo = h("span", { class: "page-info" });
  const prevBtn = h("button", { class: "btn secondary small", type: "button", onClick: () => changePage(-1) }, "Previous");
  const nextBtn = h("button", { class: "btn secondary small", type: "button", onClick: () => changePage(1) }, "Next");
  let total = 0;

  function openLead(id) {
    history.replaceState(null, "", `#/leads/${encodeURIComponent(id)}`);
    openDetailDrawer(id, { onChanged: () => load() });
  }

  function changePage(direction) {
    const next = state.offset + direction * state.limit;
    if (next < 0) return;
    if (direction > 0 && next >= total) return;
    state.offset = next;
    load();
  }

  const search = h("input", {
    type: "search",
    placeholder: "Name, email, need, reason…",
    "aria-label": "Search leads",
    onInput: debounce((event) => {
      state.q = event.target.value.trim();
      state.offset = 0;
      load();
    }, 280),
  });
  const classification = selectControl("Score", [["", "All scores"], ["hot", "Hot"], ["warm", "Warm"], ["cold", "Cold"], ["unscored", "Unscored"]], state.classification, (value) => {
    state.classification = value; state.offset = 0; load();
  });
  const source = selectControl("Source", [["", "All sources"], ["website", "Website"], ["instagram", "Instagram"]], state.source, (value) => {
    state.source = value; state.offset = 0; load();
  });
  const status = selectControl("Status", [["", "All statuses"], ...STATUSES.map((item) => [item, item])], state.status, (value) => {
    state.status = value; state.offset = 0; load();
  });
  const confMin = selectControl("Min confidence", [["", "Any"], ["0.5", "≥ 50%"], ["0.7", "≥ 70%"], ["0.9", "≥ 90%"]], state.confMin, (value) => {
    state.confMin = value; state.offset = 0; load();
  });
  const sort = selectControl("Sort", [
    ["updated_at|desc", "Recently updated"],
    ["updated_at|asc", "Least recently updated"],
    ["created_at|desc", "Newest created"],
    ["created_at|asc", "Oldest created"],
    ["points|desc", "Highest points"],
    ["confidence|desc", "Highest confidence"],
    ["name|asc", "Name A → Z"],
    ["status|asc", "Status"],
    ["score|desc", "Score label"],
  ], state.sort, (value) => {
    state.sort = value; state.offset = 0; load();
  });

  const filtersCard = card({ title: "Find leads", subtitle: "Server-side filters, search, and pagination." },
    h("div", { class: "filters" },
      h("label", { class: "field grow" }, h("span", null, "Search"), search),
      classification, source, status, confMin, sort,
      h("button", {
        class: "btn ghost small",
        type: "button",
        onClick: () => {
          search.value = "";
          state.q = ""; state.classification = ""; state.source = ""; state.status = ""; state.confMin = "";
          state.sort = "updated_at|desc"; state.offset = 0;
          classification.querySelector("select").value = "";
          source.querySelector("select").value = "";
          status.querySelector("select").value = "";
          confMin.querySelector("select").value = "";
          sort.querySelector("select").value = "updated_at|desc";
          load();
        },
      }, "Reset filters")));

  const tableCard = card({
    title: "Leads",
    subtitle: "Click a row to open the lead drawer.",
    flush: true,
  },
  tableHost,
  h("div", { class: "pagination" }, pageInfo, h("span", { class: "spacer" }), prevBtn, nextBtn));

  clear(root);
  root.append(h("div", { class: "stack" }, filtersCard, tableCard));

  async function load() {
    const [sortKey, order] = state.sort.split("|");
    const qs = queryString({
      q: state.q,
      classification: state.classification,
      source: state.source,
      status: state.status,
      confidence_min: state.confMin,
      sort: sortKey,
      order,
      limit: state.limit,
      offset: state.offset,
    });
    const seq = ++loadSeq;
    fill(tableHost, skeletonRows(6, "Loading leads"));
    try {
      const result = await apiWithTotal(`/admin/leads${qs}`);
      if (seq !== loadSeq) return;
      total = result.total ?? result.data.length;
      drawTable(result.data);
    } catch (err) {
      if (seq !== loadSeq) return;
      fill(tableHost, errorState(err, load));
      pageInfo.textContent = "";
      prevBtn.disabled = true;
      nextBtn.disabled = true;
    }
  }

  function drawTable(leads) {
    if (!leads.length) {
      fill(tableHost, h("div", { class: "state-box" },
        h("strong", null, "No leads match these filters"),
        h("p", null, state.q || state.classification || state.source || state.status || state.confMin
          ? "Try widening the filters or resetting them."
          : "Capture a lead from Demo & Capture or POST to the webhook.")));
    } else {
      fill(tableHost, h("div", { class: "table-wrap" },
        h("table", { class: "table" },
          h("thead", null, h("tr", null,
            h("th", null, "Lead"),
            h("th", null, "Source"),
            h("th", null, "Score"),
            h("th", { class: "num" }, "Points"),
            h("th", null, "Status"),
            h("th", null, "Owner"),
            h("th", { class: "num" }, "Msgs"),
            h("th", null, "Updated"))),
          h("tbody", null,
            ...leads.map((lead) => h("tr", {
              class: "clickable",
              tabindex: "0",
              onClick: () => openLead(lead.id),
              onKeydown: (event) => { if (event.key === "Enter") openLead(lead.id); },
            },
              h("td", null,
                h("div", { class: "cell-main" }, lead.name || "Unnamed lead"),
                h("div", { class: "cell-sub" }, [lead.email, lead.ig_handle, lead.phone].filter(Boolean).join(" · ") || lead.id)),
              h("td", null, badge(humanize(lead.source || "—"), "outline")),
              h("td", null, scoreBadge(lead.score)),
              h("td", { class: "num" }, lead.points ?? "—"),
              h("td", null, statusBadge(lead.status)),
              h("td", null, lead.owner || "system"),
              h("td", { class: "num" }, `${lead.message_count ?? 0}/4`),
              h("td", { class: "nowrap" }, timeEl(lead.updated_at))))))));
    }
    const from = total === 0 ? 0 : state.offset + 1;
    const to = Math.min(state.offset + state.limit, total);
    pageInfo.textContent = `Showing ${from}–${to} of ${total} lead${total === 1 ? "" : "s"}`;
    prevBtn.disabled = state.offset <= 0;
    nextBtn.disabled = state.offset + state.limit >= total;
  }

  await load();
  if (params[0]) {
    const leadId = decodeURIComponent(params[0]);
    openDetailDrawer(leadId, {
      onChanged: () => load(),
    });
  }
}

export default {
  id: "leads",
  title: "Leads",
  subtitle: "Every lead captured by the workflow, with score, status, and ownership.",
  group: "Monitor",
  icon: "i-leads",
  render,
};
