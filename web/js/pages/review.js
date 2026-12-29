import {
  api,
  h,
  card,
  session,
  authGate,
  clear,
  fill,
  pageSkeleton,
  errorState,
  badge,
  scoreBadge,
  statusBadge,
  humanize,
  timeEl,
  toast,
  errText,
  openModal,
  modalError,
} from "../core.js";

const OUTCOMES = [
  ["accepted", "Accepted"],
  ["rejected", "Rejected"],
  ["no_response", "No response"],
  ["resolved", "Resolved"],
];

function actionModal({ title, intro, fields, submitLabel, onSubmit }) {
  const feedbackHost = h("div");
  openModal({
    title,
    body: [
      intro ? h("p", { class: "muted small-text" }, intro) : null,
      ...fields,
      feedbackHost,
    ],
    actions: [
      { label: "Cancel", kind: "secondary" },
      {
        label: submitLabel,
        kind: "primary",
        onClick: async (close) => {
          clear(feedbackHost);
          try {
            await onSubmit();
            close();
          } catch (err) {
            feedbackHost.append(modalError(errText(err)));
          }
        },
      },
    ],
  });
}

let cachedReviewQueue = null;

async function render(root) {
  if (!session.adminToken) {
    root.append(authGate({
      description: "Human review actions are admin-only and recorded in the audit log.",
      onSaved: () => { clear(root); render(root); },
    }));
    return;
  }
  const host = h("div", { class: "stack" }, cachedReviewQueue ? null : pageSkeleton("Loading review queue"));
  clear(root);
  root.append(host);
  let activeCategory = "all";

  function leadName(item) {
    const lead = item.lead || {};
    return lead.name || lead.email || lead.ig_handle || lead.id.slice(0, 8);
  }

  async function runAction(button, request, label) {
    if (button) button.disabled = true;
    try {
      await request();
      toast(label, "success");
      await load();
    } catch (err) {
      toast(errText(err), "error");
      if (button) button.disabled = false;
    }
  }

  function assignModal(item) {
    const lead = item.lead;
    const input = h("input", { type: "text", placeholder: "Reviewer name", maxlength: 100, required: true });
    actionModal({
      title: `Assign ${leadName(item)}`,
      intro: `Assigned by ${session.reviewer}. The owner is recorded in the audit log.`,
      fields: [h("label", { class: "field" }, h("span", null, "Assignee"), input)],
      submitLabel: "Assign lead",
      onSubmit: async () => {
        const assignee = input.value.trim();
        if (!assignee) throw new Error("Assignee is required.");
        await api(`/admin/leads/${encodeURIComponent(lead.id)}/assign`, {
          method: "POST",
          body: { reviewer: session.reviewer, assignee },
        });
        toast(`Assigned ${leadName(item)} to ${assignee}.`, "success");
        await load();
      },
    });
  }

  function correctModal(item) {
    const lead = item.lead;
    const score = h("select", null,
      h("option", { value: "" }, "Keep current score"),
      h("option", { value: "hot" }, "Hot"),
      h("option", { value: "warm" }, "Warm"),
      h("option", { value: "cold" }, "Cold"));
    score.value = "";
    const points = h("input", { type: "number", min: "0", max: "100", step: "1", placeholder: lead.points ?? "0-100" });
    const reason = h("input", { type: "text", maxlength: 500, placeholder: "Corrected scoring reason" });
    const notes = h("textarea", { maxlength: 500, placeholder: "Reviewer notes (optional)" });
    actionModal({
      title: `Correct ${leadName(item)}`,
      intro: "Overrides are recorded with the reviewer name and notes in the audit trail.",
      fields: [
        h("div", { class: "form-grid" },
          h("label", { class: "field" }, h("span", null, "Score"), score),
          h("label", { class: "field" }, h("span", null, "Points"), points)),
        h("label", { class: "field" }, h("span", null, "Reason"), reason),
        h("label", { class: "field" }, h("span", null, "Notes"), notes),
      ],
      submitLabel: "Save correction",
      onSubmit: async () => {
        const body = { reviewer: session.reviewer };
        if (score.value) body.score = score.value;
        if (points.value !== "") body.points = Number(points.value);
        if (reason.value.trim()) body.reason = reason.value.trim();
        if (notes.value.trim()) body.notes = notes.value.trim();
        if (Object.keys(body).length === 1) throw new Error("Provide at least one correction: score, points, reason, or notes.");
        await api(`/admin/leads/${encodeURIComponent(lead.id)}/correct`, { method: "POST", body });
        toast(`Correction saved for ${leadName(item)}.`, "success");
        await load();
      },
    });
  }

  function outcomeModal(item) {
    const lead = item.lead;
    const select = h("select", null, ...OUTCOMES.map(([value, label]) => h("option", { value }, label)));
    select.value = "accepted";
    const reason = h("textarea", { maxlength: 500, placeholder: "Reason (required when rejecting)" });
    actionModal({
      title: `Record outcome · ${leadName(item)}`,
      intro: "Accepted and resolved leads close as Handed Over; rejected leads close as Closed.",
      fields: [
        h("label", { class: "field" }, h("span", null, "Outcome"), select),
        h("label", { class: "field" }, h("span", null, "Reason"), reason),
      ],
      submitLabel: "Record outcome",
      onSubmit: async () => {
        const body = { reviewer: session.reviewer, outcome: select.value };
        if (reason.value.trim()) body.reason = reason.value.trim();
        await api(`/admin/leads/${encodeURIComponent(lead.id)}/outcome`, { method: "POST", body });
        toast(`Outcome recorded for ${leadName(item)}.`, "success");
        await load();
      },
    });
  }

  function itemView(item) {
    const lead = item.lead || {};
    const id = encodeURIComponent(lead.id);
    const claimed = lead.owner && lead.owner !== "system";
    return h("article", { class: `review-item${claimed ? " owned" : ""}` },
      h("div", { class: "review-head" },
        h("span", { class: "lead-name" }, leadName(item)),
        scoreBadge(lead.score),
        statusBadge(lead.status),
        badge(`Owner: ${lead.owner || "system"}`, claimed ? "brand" : "outline"),
        h("span", { class: "spacer" }),
        h("span", { class: "small-text muted" }, "Awaiting ", timeEl(item.awaiting_since))),
      h("div", { class: "chip-row" },
        ...(item.categories || []).map((category) => badge(humanize(category), "warning"))),
      h("p", { class: "review-summary" }, item.summary || lead.reason || "Needs a human decision."),
      item.last_message ? h("p", { class: "review-quote" }, item.last_message) : null,
      h("div", { class: "review-actions" },
        h("button", {
          class: "btn primary small",
          type: "button",
          onClick: (event) => runAction(event.currentTarget, () => api(`/admin/leads/${id}/claim`, {
            method: "POST",
            body: { reviewer: session.reviewer },
          }), `Claimed ${leadName(item)} as ${session.reviewer}.`),
        }, "Claim"),
        h("button", { class: "btn secondary small", type: "button", onClick: () => assignModal(item) }, "Assign"),
        h("button", { class: "btn secondary small", type: "button", onClick: () => correctModal(item) }, "Correct"),
        h("button", {
          class: "btn secondary small",
          type: "button",
          onClick: (event) => runAction(event.currentTarget, () => api(`/admin/leads/${id}/requalify`, {
            method: "POST",
            body: { reviewer: session.reviewer },
          }), `Requalified ${leadName(item)}.`),
        }, "Requalify"),
        h("button", { class: "btn secondary small", type: "button", onClick: () => outcomeModal(item) }, "Record outcome"),
        h("a", { class: "btn ghost small", href: `#/leads/${id}` }, "Open lead")));
  }

  function draw(queue) {
    cachedReviewQueue = queue;
    const items = queue.items || [];
    const categories = queue.categories || [];
    const visible = activeCategory === "all"
      ? items
      : items.filter((item) => (item.categories || []).includes(activeCategory));
    const pick = (key) => { activeCategory = key; draw(queue); };
    const chips = h("div", { class: "chip-row", role: "group", "aria-label": "Filter by review category" },
      h("button", {
        class: `chip${activeCategory === "all" ? " active" : ""}`,
        type: "button",
        onClick: () => pick("all"),
      }, "All", h("span", { class: "chip-count" }, String(queue.total ?? items.length))),
      ...categories.map((category) => h("button", {
        class: `chip${activeCategory === category.key ? " active" : ""}`,
        type: "button",
        onClick: () => pick(category.key),
      }, category.label, h("span", { class: "chip-count" }, String(category.count)))));
    const header = card({
      title: `Human review${queue.total ? ` · ${queue.total} awaiting` : ""}`,
      subtitle: `Acting as ${session.reviewer} · change the reviewer name under Settings. Actions never send real email.`,
    }, chips);
    const list = visible.length
      ? h("div", null, ...visible.map(itemView))
      : card({}, h("div", { class: "empty" }, activeCategory === "all"
          ? "Review queue is clear. Sensitive, conflicting, or low-confidence leads will land here."
          : "No leads in this category right now."));
    clear(host);
    host.append(header, list);
  }

  async function load() {
    if (!cachedReviewQueue) fill(host, pageSkeleton("Loading review queue"));
    try {
      const queue = await api("/admin/review/queue");
      draw(queue);
    } catch (err) {
      fill(host, errorState(err, load));
    }
  }

  if (cachedReviewQueue) draw(cachedReviewQueue);
  await load();
}

export default {
  id: "review",
  title: "Human Review",
  subtitle: "Claim, assign, correct, requalify, and resolve leads that need a human decision.",
  group: "Monitor",
  icon: "i-review",
  render,
};
