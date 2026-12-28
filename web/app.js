const $ = (id) => document.getElementById(id);
const API_STORAGE_KEY = "prewise_api_base";

const state = {
  leads: [],
  selectedLeadId: null,
};

const IG_PRESETS = {
  dm: {
    source: "instagram",
    event_type: "instagram_dm",
    source_event_id: "ig-dm-1",
    name: "Riya",
    ig_handle: "riya_designs",
    message: "Hi! We need a new website for our studio and want to launch next month. What would it cost?",
  },
  comment: {
    source: "instagram",
    event_type: "instagram_comment",
    source_event_id: "ig-comment-1",
    name: "Kiran",
    ig_handle: "kiran_builds",
    message: "Interested in a landing page for our cafe. How much does it cost?",
  },
  lead_form: {
    source: "instagram",
    event_type: "instagram_lead_form",
    source_event_id: "ig-form-1",
    name: "Meera",
    email: "lead+tag@gmail.com",
    ig_handle: "meera_shop",
    message: "We need an online store redesign. Budget is 5000 dollars. We want to launch within 2 weeks. I am the founder. Acme in Bengaluru.",
  },
};

function el(tag, className = "", text = undefined) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function clear(node) {
  node.replaceChildren();
}

function setFeedback(node, message, kind = "") {
  node.textContent = message || "";
  node.className = `feedback${kind ? ` ${kind}` : ""}`;
}

function hasAdminToken() {
  return Boolean($("adminToken").value.trim());
}

function apiBase() {
  return $("apiBase").value.trim().replace(/\/+$/, "");
}

function configureApiBase() {
  const params = new URLSearchParams(window.location.search);
  const fromQuery = params.get("api");
  let saved = null;
  try {
    saved = localStorage.getItem(API_STORAGE_KEY);
  } catch (error) {
    saved = null;
  }
  const initial = fromQuery || saved || (window.location.protocol === "file:" ? "http://localhost:8000" : "");
  $("apiBase").value = initial || "";
  if (fromQuery) {
    try {
      localStorage.setItem(API_STORAGE_KEY, fromQuery.replace(/\/+$/, ""));
    } catch (error) {
      return;
    }
  }
}

function formatErrorDetail(detail) {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object" && item.msg) {
          const location = Array.isArray(item.loc) ? item.loc.join(".") : "";
          return location ? `${location}: ${item.msg}` : item.msg;
        }
        return JSON.stringify(item);
      })
      .join("; ");
  }
  if (typeof detail === "object") return JSON.stringify(detail);
  return String(detail);
}

async function request(path, options = {}) {
  const { method = "GET", body, admin = false } = options;
  const base = apiBase();
  if (!base) throw new Error("Set the API base URL first.");
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (admin) {
    const token = $("adminToken").value.trim();
    if (!token) throw new Error("Enter the admin token first.");
    headers["X-Admin-Token"] = token;
  }
  let response;
  try {
    response = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    throw new Error(`Network error: ${error.message}`);
  }
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = text;
    }
  }
  if (!response.ok) {
    const detail = data && typeof data === "object" ? data.detail : data;
    throw new Error(formatErrorDetail(detail) || `${response.status} ${response.statusText}`);
  }
  return data;
}

function badge(text, kind = "") {
  return el("span", `badge${kind ? ` ${kind}` : ""}`, text);
}

function scoreBadgeClass(label) {
  if (label === "Hot") return "hot";
  if (label === "Warm") return "warm";
  if (label === "Cold") return "cold";
  return "";
}

function scoreBadge(score, points) {
  if (!score) return badge("Unscored");
  return badge(`${score} · ${points ?? "-"} pts`, scoreBadgeClass(score));
}

function contactSummary(lead) {
  const parts = [lead.email, lead.phone, lead.ig_handle].filter(Boolean);
  return parts.length ? parts.join(" · ") : "No contact captured";
}

function signalText(signal) {
  if (signal && typeof signal === "object") {
    return Object.entries(signal)
      .map(([key, value]) => `${key}: ${value && typeof value === "object" ? JSON.stringify(value) : value}`)
      .join(", ");
  }
  return String(signal);
}

function renderDecision(container, decision) {
  clear(container);
  if (!decision) return;
  const card = el("div", "decision-card");
  const head = el("div", "decision-head");
  head.append(
    el("strong", "", `Route: ${decision.route ?? "none"}`),
    badge(decision.action ?? "no action"),
  );
  const badges = el("div", "badge-row");
  const status = decision.status ?? "unknown";
  const statusKind = status === "Opted-out" || status === "Closed" ? "danger" : "success";
  badges.append(badge(`Status: ${status}`, statusKind));
  if (decision.duplicate_event) badges.append(badge("Duplicate event ignored", "warm"));
  if (decision.duplicate_lead) badges.append(badge("Existing lead matched", "cold"));
  if (decision.score) {
    badges.append(
      badge(
        `${decision.score.label} · ${decision.score.points} pts · confidence ${decision.score.confidence}`,
        scoreBadgeClass(decision.score.label),
      ),
    );
  }
  card.append(head, badges);
  if (decision.score && decision.score.reason) {
    card.append(el("div", "lead-reason", `Reason: ${decision.score.reason}`));
  }
  if (Array.isArray(decision.clarifying_questions) && decision.clarifying_questions.length) {
    const list = el("ol", "question-list");
    decision.clarifying_questions.forEach((question) => list.append(el("li", "", question)));
    card.append(el("div", "lead-meta", "Clarifying questions:"), list);
  }
  const guard = decision.guard || {};
  const guardFlags = [];
  if (guard.opt_out) guardFlags.push("opt-out");
  (guard.sensitive_reasons || []).forEach((reason) => guardFlags.push(`sensitive: ${reason}`));
  (guard.injection_phrases || []).forEach((phrase) => guardFlags.push(`injection flagged: ${phrase}`));
  if (guardFlags.length) card.append(el("div", "lead-meta", `Guards: ${guardFlags.join(" · ")}`));
  if (decision.error) card.append(el("div", "feedback error", `Error: ${decision.error}`));
  if (decision.lead_id) card.append(el("div", "lead-meta", `Lead ID: ${decision.lead_id}`));
  container.append(card);
}

function renderLeads() {
  const container = $("leadsContainer");
  const stateNode = $("leadsState");
  const query = $("leadsSearch").value.trim().toLowerCase();
  const filtered = state.leads.filter((lead) => {
    if (!query) return true;
    const haystack = [lead.name, lead.email, lead.phone, lead.ig_handle, lead.source, lead.status, lead.score, lead.owner, lead.reason]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(query);
  });
  clear(container);
  if (!state.leads.length) {
    stateNode.textContent = hasAdminToken()
      ? "No leads yet. Send a website or Instagram lead above."
      : "Enter the admin token and refresh to load leads.";
    return;
  }
  if (!filtered.length) {
    stateNode.textContent = "No leads match your filter.";
    return;
  }
  stateNode.textContent = `${filtered.length} of ${state.leads.length} lead(s)`;
  filtered.forEach((lead) => {
    const card = el("article", `lead-card${state.selectedLeadId === lead.id ? " selected" : ""}`);
    const head = el("div", "lead-head");
    head.append(el("span", "lead-name", lead.name || "Unnamed lead"), scoreBadge(lead.score, lead.points));
    card.append(head);
    card.append(el("div", "lead-meta", `${lead.source} · ${lead.status} · ${contactSummary(lead)}`));
    card.append(
      el("div", "lead-meta", `Confidence: ${lead.confidence ?? "-"} · Owner: ${lead.owner} · Updated: ${lead.updated_at}`),
    );
    if (lead.reason) card.append(el("div", "lead-reason", `Reason: ${lead.reason}`));
    if (Array.isArray(lead.signals) && lead.signals.length) {
      const signalList = el("ul", "signal-list");
      lead.signals.forEach((signal) => signalList.append(el("li", "", signalText(signal))));
      card.append(el("div", "lead-meta", "Signals:"), signalList);
    }
    const openButton = el("button", "secondary small", "Open lead");
    openButton.type = "button";
    openButton.addEventListener("click", () => selectLead(lead.id));
    card.append(openButton);
    container.append(card);
  });
}

async function loadLeads() {
  if (!hasAdminToken()) {
    state.leads = [];
    clear($("leadsContainer"));
    $("leadsState").textContent = "Enter the admin token and refresh to load leads.";
    return;
  }
  $("leadsState").textContent = "Loading leads...";
  try {
    state.leads = await request("/admin/leads", { admin: true });
    renderLeads();
  } catch (error) {
    state.leads = [];
    clear($("leadsContainer"));
    $("leadsState").textContent = `Could not load leads: ${error.message}`;
  }
}

function kvRow(key, value) {
  const row = el("div", "kv-row");
  row.append(el("span", "kv-key", key), el("span", "kv-value", value === undefined || value === null || value === "" ? "-" : value));
  return row;
}

function detailBlock(title, ...children) {
  const block = el("div", "detail-block");
  block.append(el("div", "detail-title", title), ...children);
  return block;
}

function renderDetail(detail) {
  const container = $("leadDetail");
  clear(container);
  const lead = detail.lead;
  const summary = el("div", "kv");
  const rows = [
    ["Source", lead.source],
    ["Status", lead.status],
    ["Score", lead.score ? `${lead.score} (${lead.points} pts)` : "Unscored"],
    ["Confidence", lead.confidence],
    ["Reason", lead.reason],
    ["Owner", lead.owner],
    ["Contact", contactSummary(lead)],
    ["Automated messages", `${lead.message_count} sent · ${lead.questions_asked} questions asked`],
    ["Opted out", lead.opted_out ? "yes" : "no"],
    ["Created", lead.created_at],
    ["Updated", lead.updated_at],
  ];
  rows.forEach(([key, value]) => summary.append(kvRow(key, value)));
  container.append(detailBlock("Lead", summary));

  const extracted = lead.extracted || {};
  const extractedRows = Object.entries(extracted)
    .filter(([key]) => key !== "evidence")
    .map(([key, value]) => kvRow(key, value && typeof value === "object" ? JSON.stringify(value) : value));
  if (extractedRows.length) {
    const extractedWrap = el("div", "kv");
    extractedRows.forEach((row) => extractedWrap.append(row));
    container.append(detailBlock("Extracted fields", extractedWrap));
  } else {
    container.append(detailBlock("Extracted fields", el("div", "lead-meta", "No extraction data stored for this lead yet.")));
  }

  const evidence = Array.isArray(extracted.evidence) ? extracted.evidence : [];
  if (evidence.length) {
    const list = el("ul", "evidence-list");
    evidence.forEach((item) => {
      list.append(el("li", "", `${item.field}: "${item.quote}"`));
    });
    container.append(detailBlock("Evidence quotes", list));
  } else {
    container.append(detailBlock("Evidence quotes", el("div", "lead-meta", "No evidence quotes recorded.")));
  }

  const activityList = el("ul", "activity-list");
  if (detail.activities.length) {
    detail.activities.forEach((activity) => {
      const detailText = activity.detail && Object.keys(activity.detail).length ? ` · ${JSON.stringify(activity.detail)}` : "";
      activityList.append(el("li", "", `${activity.created_at} · ${activity.type} · ${activity.actor}${detailText}`));
    });
    container.append(detailBlock("Activity history", activityList));
  } else {
    container.append(detailBlock("Activity history", el("div", "lead-meta", "No activity recorded.")));
  }

  const auditWrap = el("div", "audit-list");
  if (detail.audit.length) {
    detail.audit.forEach((entry) => {
      const details = el("details");
      const summaryLine = `${entry.created_at} · ${entry.action ?? "audit"} · model: ${entry.model ?? "-"} · prompt: ${entry.prompt_version ?? "-"} · ${entry.latency_ms ?? "-"} ms`;
      details.append(el("summary", "", summaryLine));
      const body = el("div", "kv");
      body.append(kvRow("Input (masked)", entry.input_masked));
      body.append(kvRow("Tokens", `${entry.input_tokens ?? "-"} in / ${entry.output_tokens ?? "-"} out`));
      body.append(kvRow("Decision", entry.decision ? JSON.stringify(entry.decision, null, 2) : "-"));
      body.append(kvRow("Model output", entry.model_output ? JSON.stringify(entry.model_output, null, 2) : "-"));
      details.append(body);
      auditWrap.append(details);
    });
    container.append(detailBlock("Audit entries", auditWrap));
  } else {
    container.append(detailBlock("Audit entries", el("div", "lead-meta", "No audit entries recorded.")));
  }
}

function renderChat(messages) {
  const box = $("chatMessages");
  clear(box);
  if (!messages.length) {
    box.append(el("p", "state-text", "No messages yet."));
    return;
  }
  messages.forEach((message) => {
    const bubble = el("div", `chat-bubble ${message.direction === "out" ? "out" : "in"}`);
    bubble.append(
      el(
        "div",
        "chat-meta",
        `${message.direction === "out" ? "Outbound" : "Inbound"} · ${message.channel} · ${message.status} · ${message.created_at}`,
      ),
    );
    bubble.append(el("div", "chat-body", message.body));
    if (message.error) bubble.append(el("div", "feedback error", message.error));
    box.append(bubble);
  });
  box.scrollTop = box.scrollHeight;
}

async function loadDetail(leadId) {
  const stateNode = $("detailState");
  state.selectedLeadId = leadId;
  stateNode.textContent = "Loading lead...";
  $("detailLayout").hidden = true;
  try {
    const detail = await request(`/admin/leads/${encodeURIComponent(leadId)}`, { admin: true });
    stateNode.textContent = `Viewing ${detail.lead.name || detail.lead.id}`;
    renderDetail(detail);
    renderChat(detail.messages);
    $("detailLayout").hidden = false;
    renderLeads();
  } catch (error) {
    stateNode.textContent = `Could not load lead: ${error.message}`;
    state.selectedLeadId = null;
    $("detailLayout").hidden = true;
  }
}

async function selectLead(leadId) {
  await loadDetail(leadId);
}

async function refreshData() {
  if (!hasAdminToken()) return;
  await Promise.all([loadLeads(), loadReview()]);
  if (state.selectedLeadId) await loadDetail(state.selectedLeadId);
}

async function refreshAll() {
  if (!hasAdminToken()) {
    state.leads = [];
    clear($("leadsContainer"));
    clear($("reviewContainer"));
    $("leadsState").textContent = "Enter the admin token and refresh to load leads.";
    $("reviewState").textContent = "Enter the admin token and refresh to load the review queue.";
    return;
  }
  await refreshData();
}

function reviewActionButton(label, kind, action, outcome) {
  const button = el("button", `${kind} small`, label);
  button.type = "button";
  button.dataset.reviewAction = action;
  if (outcome) button.dataset.outcome = outcome;
  return button;
}

function renderReview(leads) {
  const container = $("reviewContainer");
  clear(container);
  if (!leads.length) {
    $("reviewState").textContent = "No leads waiting for human review.";
    return;
  }
  $("reviewState").textContent = `${leads.length} lead(s) awaiting human review.`;
  leads.forEach((lead) => {
    const card = el("article", "review-card");
    const head = el("div", "review-head");
    head.append(el("span", "lead-name", lead.name || "Unnamed lead"), scoreBadge(lead.score, lead.points));
    card.append(head);
    card.append(el("div", "lead-meta", `${lead.source} · ${lead.status} · ${contactSummary(lead)}`));
    card.append(el("div", "lead-meta", `Owner: ${lead.owner} · Confidence: ${lead.confidence ?? "-"}`));
    if (lead.reason) card.append(el("div", "lead-reason", lead.reason));
    const actions = el("div", "review-actions");
    const claimButton = reviewActionButton("Claim", "secondary", "claim");
    const acceptedButton = reviewActionButton("Accepted", "primary", "outcome", "accepted");
    const rejectedButton = reviewActionButton("Rejected", "secondary", "outcome", "rejected");
    const noResponseButton = reviewActionButton("No response", "secondary", "outcome", "no_response");
    [claimButton, acceptedButton, rejectedButton, noResponseButton].forEach((button) => {
      button.addEventListener("click", () => handleReviewAction(lead, card, button));
      actions.append(button);
    });
    card.append(actions);
    container.append(card);
  });
}

async function loadReview() {
  if (!hasAdminToken()) {
    clear($("reviewContainer"));
    $("reviewState").textContent = "Enter the admin token and refresh to load the review queue.";
    return;
  }
  $("reviewState").textContent = "Loading review queue...";
  try {
    const leads = await request("/admin/review", { admin: true });
    renderReview(leads);
  } catch (error) {
    clear($("reviewContainer"));
    $("reviewState").textContent = `Could not load review queue: ${error.message}`;
  }
}

async function handleReviewAction(lead, card, button) {
  const reviewer = $("reviewerName").value.trim();
  if (!reviewer) {
    setFeedback($("reviewFeedback"), "Enter a reviewer name first.", "error");
    $("reviewerName").focus();
    return;
  }
  const action = button.dataset.reviewAction;
  const outcome = button.dataset.outcome;
  const buttons = Array.from(card.querySelectorAll("button"));
  buttons.forEach((item) => {
    item.disabled = true;
  });
  setFeedback($("reviewFeedback"), `Updating ${lead.name || lead.id}...`, "");
  try {
    const result =
      action === "claim"
        ? await request(`/admin/leads/${encodeURIComponent(lead.id)}/claim`, {
            method: "POST",
            admin: true,
            body: { reviewer },
          })
        : await request(`/admin/leads/${encodeURIComponent(lead.id)}/outcome`, {
            method: "POST",
            admin: true,
            body: { reviewer, outcome },
          });
    setFeedback($("reviewFeedback"), `Updated ${result.name || result.id}: ${result.status} · owner ${result.owner}`, "success");
    await refreshData();
  } catch (error) {
    setFeedback($("reviewFeedback"), `Review action failed: ${error.message}`, "error");
    buttons.forEach((item) => {
      item.disabled = false;
    });
  }
}

async function handleWebsiteSubmit(event) {
  event.preventDefault();
  const submitButton = $("webSubmit");
  if (submitButton.disabled) return;
  const feedback = $("websiteFeedback");
  const message = $("webMessage").value.trim();
  const email = $("webEmail").value.trim();
  if (!message) {
    setFeedback(feedback, "Message is required.", "error");
    $("webMessage").focus();
    return;
  }
  if (email && !email.includes("@")) {
    setFeedback(feedback, "Enter a valid email address or leave it blank.", "error");
    $("webEmail").focus();
    return;
  }
  const payload = {
    source: "website",
    event_type: "website_form",
    source_event_id: `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    name: $("webName").value.trim() || undefined,
    email: email || undefined,
    phone: $("webPhone").value.trim() || undefined,
    ig_handle: $("webIg").value.trim() || undefined,
    message,
  };
  submitButton.disabled = true;
  setFeedback(feedback, "Sending...", "");
  try {
    const decision = await request("/webhooks/leads", { method: "POST", body: payload });
    renderDecision($("websiteResult"), decision);
    setFeedback(feedback, "Lead processed.", "success");
    if (hasAdminToken()) {
      await refreshData();
      if (decision.lead_id) await loadDetail(decision.lead_id);
    }
  } catch (error) {
    setFeedback(feedback, `Send failed: ${error.message}`, "error");
  } finally {
    submitButton.disabled = false;
  }
}

async function handleInstagramSend() {
  const sendButton = $("igSend");
  if (sendButton.disabled) return;
  const feedback = $("instagramFeedback");
  let payload;
  try {
    payload = JSON.parse($("igPayload").value);
  } catch (error) {
    setFeedback(feedback, `Invalid JSON: ${error.message}`, "error");
    return;
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    setFeedback(feedback, "Payload must be a JSON object.", "error");
    return;
  }
  sendButton.disabled = true;
  setFeedback(feedback, "Sending...", "");
  try {
    const decision = await request("/webhooks/leads", { method: "POST", body: payload });
    renderDecision($("instagramResult"), decision);
    setFeedback(feedback, "Simulated event processed.", "success");
    if (hasAdminToken()) {
      await refreshData();
      if (decision.lead_id) await loadDetail(decision.lead_id);
    }
  } catch (error) {
    setFeedback(feedback, `Send failed: ${error.message}`, "error");
  } finally {
    sendButton.disabled = false;
  }
}

function showDemoResult(data) {
  const box = $("demoResult");
  box.hidden = false;
  box.textContent = JSON.stringify(data, null, 2);
}

async function handleTick() {
  const button = $("tickButton");
  if (button.disabled) return;
  button.disabled = true;
  setFeedback($("demoFeedback"), "Running tick...", "");
  try {
    const result = await request("/admin/tick", { method: "POST", admin: true });
    showDemoResult(result);
    setFeedback($("demoFeedback"), "Tick complete.", "success");
    await refreshData();
  } catch (error) {
    setFeedback($("demoFeedback"), `Tick failed: ${error.message}`, "error");
  } finally {
    button.disabled = false;
  }
}

async function handleFastForward() {
  const button = $("fastForwardButton");
  if (button.disabled) return;
  const hours = Number($("fastForwardHours").value);
  if (!Number.isFinite(hours) || hours <= 0 || hours > 168) {
    setFeedback($("demoFeedback"), "Hours must be between 0 and 168.", "error");
    return;
  }
  button.disabled = true;
  setFeedback($("demoFeedback"), "Advancing clock...", "");
  try {
    const result = await request("/admin/clock/fast-forward", {
      method: "POST",
      admin: true,
      body: { hours },
    });
    showDemoResult(result);
    setFeedback($("demoFeedback"), `Clock advanced by ${result.offset_hours} hour(s). Run tick to process timeouts.`, "success");
  } catch (error) {
    setFeedback($("demoFeedback"), `Fast-forward failed: ${error.message}`, "error");
  } finally {
    button.disabled = false;
  }
}

async function handleChatSubmit(event) {
  event.preventDefault();
  const button = $("chatSend");
  if (button.disabled || !state.selectedLeadId) return;
  const feedback = $("chatFeedback");
  const input = $("chatInput");
  const message = input.value.trim();
  if (!message) {
    setFeedback(feedback, "Type a reply first.", "error");
    input.focus();
    return;
  }
  button.disabled = true;
  setFeedback(feedback, "Sending reply...", "");
  try {
    const decision = await request(`/admin/leads/${encodeURIComponent(state.selectedLeadId)}/reply`, {
      method: "POST",
      admin: true,
      body: { message },
    });
    input.value = "";
    setFeedback(feedback, `Processed: route ${decision.route} · status ${decision.status ?? "-"}`, "success");
    await refreshData();
  } catch (error) {
    setFeedback(feedback, `Reply failed: ${error.message}`, "error");
  } finally {
    button.disabled = false;
  }
}

function loadInstagramPreset() {
  const preset = IG_PRESETS[$("igPreset").value];
  if (preset) $("igPayload").value = JSON.stringify(preset, null, 2);
}

function wireEvents() {
  $("apiBase").addEventListener("change", () => {
    try {
      localStorage.setItem(API_STORAGE_KEY, apiBase());
    } catch (error) {
      return;
    }
  });
  $("adminToken").addEventListener("change", () => {
    if (hasAdminToken()) refreshAll();
  });
  $("refreshAll").addEventListener("click", refreshAll);
  $("leadsRefresh").addEventListener("click", loadLeads);
  $("reviewRefresh").addEventListener("click", loadReview);
  $("leadsSearch").addEventListener("input", renderLeads);
  $("websiteForm").addEventListener("submit", handleWebsiteSubmit);
  $("igPreset").addEventListener("change", loadInstagramPreset);
  $("igSend").addEventListener("click", handleInstagramSend);
  $("chatForm").addEventListener("submit", handleChatSubmit);
  $("tickButton").addEventListener("click", handleTick);
  $("fastForwardButton").addEventListener("click", handleFastForward);
}

configureApiBase();
loadInstagramPreset();
wireEvents();
