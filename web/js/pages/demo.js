import {
  api,
  h,
  card,
  session,
  clear,
  fill,
  fmtDateTime,
  fmtPct,
  humanize,
  badge,
  statusBadge,
  toast,
  errText,
} from "../core.js";

function decisionCell(label, value) {
  return h("div", { class: "decision-cell" },
    h("p", { class: "eyebrow" }, label),
    h("div", { class: "value" }, value ?? "—"));
}

function decisionView(decision) {
  const score = decision.score || null;
  const guard = decision.guard || {};
  const guardBits = [];
  if (guard.opt_out) guardBits.push("opt-out detected");
  for (const reason of guard.sensitive_reasons || []) guardBits.push(`sensitive: ${humanize(reason)}`);
  for (const phrase of guard.injection_phrases || []) guardBits.push(`injection phrase: “${phrase}”`);
  const questions = decision.clarifying_questions || [];
  const hasGuard = guardBits.length > 0;
  return h("div", { class: "decision-card" },
    h("div", { class: "row" },
      badge(`Action: ${humanize(decision.action || "—")}`, decision.error ? "danger" : "brand"),
      badge(`Route: ${humanize(decision.route || "—")}`, "outline"),
      decision.status ? statusBadge(decision.status) : null,
      decision.duplicate_event ? badge("Duplicate event (idempotent replay)", "warning") : null,
      decision.duplicate_lead ? badge("Matched existing lead", "info") : null),
    h("div", { class: "decision-grid" },
      decisionCell("Score", score ? `${score.label} · ${score.points} pts` : "Not scored"),
      decisionCell("Confidence", score && score.confidence !== null && score.confidence !== undefined ? fmtPct(score.confidence) : "—"),
      decisionCell("Lead", decision.lead_id ? String(decision.lead_id).slice(0, 8) : "—"),
      decisionCell("Reason", score && score.reason ? score.reason : decision.error || "—")),
    hasGuard ? h("div", { class: "banner warn" }, h("span", null, h("strong", null, "Guardrail signal: "), guardBits.join(" · "))) : null,
    questions.length
      ? h("div", { class: "detail-block" },
          h("p", { class: "detail-title" }, `Clarifying questions (${questions.length}/2 max)`),
          h("ul", { class: "issue-list" }, ...questions.map((q) => h("li", null, q))))
      : null,
    decision.error ? h("div", { class: "error-box" }, decision.error) : null,
    h("div", { class: "form-actions" },
      h("span", { class: "small-text muted" }, "Inspect the lead, thread, and audit trail:"),
      h("a", { class: "btn ghost small", href: "#/leads" }, "Leads"),
      h("a", { class: "btn ghost small", href: "#/conversations" }, "Conversations"),
      h("a", { class: "btn ghost small", href: "#/review" }, "Human review")));
}

function instagramPreset(eventType) {
  const stamp = Date.now();
  if (eventType === "instagram_dm") {
    return {
      source: "instagram",
      event_type: "instagram_dm",
      source_event_id: `demo-dm-${stamp}`,
      name: "Maya Chen",
      ig_handle: "@mayachen_studio",
      message: "Hi! We're a 12-person branding studio in Austin. Our lead follow-up is a mess and we'd like help automating it this quarter. Budget is around $6k. Can we talk this week?",
      raw: { username: "mayachen_studio" },
    };
  }
  if (eventType === "instagram_comment") {
    return {
      source: "instagram",
      event_type: "instagram_comment",
      source_event_id: `demo-comment-${stamp}`,
      name: "Daniel Ruiz",
      ig_handle: "@danielbuilds",
      message: "How much does this cost? I run a small agency and we need better lead follow-up in the next 2 months.",
      raw: { comment_id: `demo-comment-${stamp}`, post_id: "demo-post-7" },
    };
  }
  return {
    source: "instagram",
    event_type: "instagram_lead_form",
    source_event_id: `demo-form-${stamp}`,
    name: "Priya Natarajan",
    email: "priya@northlightco.example",
    ig_handle: "@northlightco",
    message: "I own a 20-person ecommerce brand doing about $3M/yr. We want AI to qualify inbound leads and book calls. Timeline is ASAP, budget flexible. Please email me.",
    raw: { form_id: `demo-lead-form-${stamp}`, campaign: "spring-demo" },
  };
}

async function render(root) {
  /* ---------- Website lead form ---------- */
  const siteName = h("input", { type: "text", name: "name", placeholder: "Jordan Blake", maxlength: 200 });
  const siteEmail = h("input", { type: "email", name: "email", placeholder: "jordan@acme.example", maxlength: 200 });
  const sitePhone = h("input", { type: "tel", name: "phone", placeholder: "+1 555 0100", maxlength: 50 });
  const siteMessage = h("textarea", {
    name: "message",
    required: true,
    maxlength: 10000,
    placeholder: "Tell us what you need — e.g. We run a 15-person agency and need better lead follow-up before Q3. Budget around $5k.",
  });
  const siteFeedback = h("p", { class: "feedback", role: "status" });
  const siteResult = h("div", { class: "demo-result" });
  const siteSubmit = h("button", { class: "btn primary", type: "submit" }, "Send website lead");
  const siteForm = h("form", {
    class: "stack",
    onSubmit: async (event) => {
      event.preventDefault();
      const message = siteMessage.value.trim();
      if (!message) {
        siteFeedback.textContent = "Message is required.";
        siteFeedback.className = "feedback error";
        return;
      }
      const payload = {
        source: "website",
        event_type: "website_form",
        name: siteName.value.trim() || undefined,
        email: siteEmail.value.trim() || undefined,
        phone: sitePhone.value.trim() || undefined,
        message,
        raw: { page: "demo-console" },
      };
      siteSubmit.disabled = true;
      siteFeedback.textContent = "Sending to /webhooks/leads…";
      siteFeedback.className = "feedback";
      try {
        const decision = await api("/webhooks/leads", { method: "POST", body: payload, admin: false });
        siteFeedback.textContent = `Captured — decision: ${humanize(decision.action || "processed")}.`;
        siteFeedback.className = "feedback success";
        fill(siteResult, decisionView(decision));
        siteMessage.value = "";
        toast("Website lead captured.", "success");
      } catch (err) {
        siteFeedback.textContent = errText(err);
        siteFeedback.className = "feedback error";
        fill(siteResult);
      } finally {
        siteSubmit.disabled = false;
      }
    },
  },
  h("div", { class: "form-grid" },
    h("label", { class: "field" }, h("span", null, "Name"), siteName),
    h("label", { class: "field" }, h("span", null, "Email"), siteEmail),
    h("label", { class: "field" }, h("span", null, "Phone"), sitePhone)),
  h("label", { class: "field" }, h("span", null, "Message"), siteMessage),
  h("div", { class: "form-actions" }, siteSubmit, siteFeedback));

  /* ---------- Instagram simulator ---------- */
  const igText = h("textarea", { class: "pre-block", style: { minHeight: "190px" }, spellcheck: "false", "aria-label": "Instagram event JSON" });
  const igFeedback = h("p", { class: "feedback", role: "status" });
  const igResult = h("div", { class: "demo-result" });
  const igSubmit = h("button", { class: "btn primary", type: "submit" }, "Send Instagram event");
  const presetButtons = [
    ["instagram_dm", "Direct message"],
    ["instagram_comment", "Comment"],
    ["instagram_lead_form", "Lead form"],
  ].map(([type, label]) => h("button", {
    class: "chip",
    type: "button",
    onClick: () => {
      igText.value = JSON.stringify(instagramPreset(type), null, 2);
      igFeedback.textContent = `Loaded ${label} example (${type}). Edit the JSON or send as-is.`;
      igFeedback.className = "feedback";
      clear(igResult);
    },
  }, label));
  igText.value = JSON.stringify(instagramPreset("instagram_dm"), null, 2);
  const igForm = h("form", {
    class: "stack",
    onSubmit: async (event) => {
      event.preventDefault();
      let payload;
      try {
        payload = JSON.parse(igText.value);
      } catch (err) {
        igFeedback.textContent = `Invalid JSON: ${err.message}`;
        igFeedback.className = "feedback error";
        return;
      }
      igSubmit.disabled = true;
      igFeedback.textContent = "Sending to /webhooks/leads…";
      igFeedback.className = "feedback";
      try {
        const decision = await api("/webhooks/leads", { method: "POST", body: payload, admin: false });
        igFeedback.textContent = `Captured — decision: ${humanize(decision.action || "processed")}.`;
        igFeedback.className = "feedback success";
        fill(igResult, decisionView(decision));
        toast("Instagram event captured.", "success");
      } catch (err) {
        igFeedback.textContent = errText(err);
        igFeedback.className = "feedback error";
        fill(igResult);
      } finally {
        igSubmit.disabled = false;
      }
    },
  },
  h("div", { class: "stack-sm" },
    h("p", { class: "eyebrow" }, "Preset events"),
    h("div", { class: "chip-row" }, ...presetButtons)),
  h("label", { class: "field" }, h("span", null, "POST /webhooks/leads payload"), igText),
  h("div", { class: "form-actions" }, igSubmit, igFeedback));

  /* ---------- Demo controls ---------- */
  const clockFeedback = h("p", { class: "feedback", role: "status" });
  const clockHours = h("input", { type: "number", min: "0.5", max: "168", step: "0.5", value: "24" });
  const tickFeedback = h("p", { class: "feedback", role: "status" });
  const tickResult = h("div");

  function requireToken(feedback) {
    if (session.adminToken) return true;
    feedback.textContent = "Admin token required. Add it under Settings, then retry here.";
    feedback.className = "feedback error";
    toast("Admin token required for demo controls.", "error");
    return false;
  }

  const clockForm = h("form", {
    class: "row",
    onSubmit: async (event) => {
      event.preventDefault();
      if (!requireToken(clockFeedback)) return;
      const hours = Number(clockHours.value);
      if (!Number.isFinite(hours) || hours <= 0 || hours > 168) {
        clockFeedback.textContent = "Hours must be greater than 0 and at most 168.";
        clockFeedback.className = "feedback error";
        return;
      }
      clockFeedback.textContent = "Advancing demo clock…";
      clockFeedback.className = "feedback";
      try {
        const result = await api("/admin/clock/fast-forward", { method: "POST", body: { hours } });
        clockFeedback.textContent = `Demo clock advanced ${hours}h (offset ${result.offset_hours}h). Demo time is now ${fmtDateTime(result.now)}.`;
        clockFeedback.className = "feedback success";
        toast(`Demo clock advanced by ${hours}h.`, "success");
      } catch (err) {
        clockFeedback.textContent = errText(err);
        clockFeedback.className = "feedback error";
      }
    },
  },
  h("label", { class: "inline-field" }, "Advance by (hours)", clockHours),
  h("button", { class: "btn secondary", type: "submit" }, "Fast-forward clock"));

  const tickButton = h("button", {
    class: "btn primary",
    type: "button",
    onClick: async () => {
      if (!requireToken(tickFeedback)) return;
      tickButton.disabled = true;
      tickFeedback.textContent = "Running task tick…";
      tickFeedback.className = "feedback";
      clear(tickResult);
      try {
        const result = await api("/admin/tick", { method: "POST" });
        tickFeedback.textContent = "Task tick completed.";
        tickFeedback.className = "feedback success";
        fill(tickResult, h("div", { class: "kv" },
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Replies parsed"), h("span", { class: "kv-value" }, String(result.replies_parsed ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Replies processed"), h("span", { class: "kv-value" }, String(result.replies_processed ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Duplicate replies"), h("span", { class: "kv-value" }, String(result.duplicate_replies ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Reply errors"), h("span", { class: "kv-value" }, String(result.reply_errors ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Clarification timeouts"), h("span", { class: "kv-value" }, String(result.clarification_timeouts ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Handovers"), h("span", { class: "kv-value" }, String(result.handovers ?? 0))),
          h("div", { class: "kv-row" }, h("span", { class: "kv-key" }, "Closed"), h("span", { class: "kv-value" }, String(result.closed ?? 0)))));
        toast("Task tick completed.", "success");
      } catch (err) {
        tickFeedback.textContent = errText(err);
        tickFeedback.className = "feedback error";
      } finally {
        tickButton.disabled = false;
      }
    },
  }, "Run task tick");

  const controlsCard = card({
    title: "Demo controls",
    subtitle: "Admin-only helpers for moving the simulated clock and processing scheduled work.",
  },
  h("div", { class: "stack" },
    h("div", { class: "stack-sm" },
      h("p", { class: "eyebrow" }, "Simulated clock"),
      clockForm,
      clockFeedback),
    h("div", { class: "stack-sm", style: { borderTop: "1px solid var(--border)", paddingTop: "12px" } },
      h("p", { class: "eyebrow" }, "Scheduled tasks"),
      h("div", { class: "form-actions" },
        tickButton,
        h("span", { class: "small-text muted" }, "Processes due follow-ups, clarification timeouts, and retries.")),
      tickFeedback,
      tickResult)));

  const websiteCard = card({
    title: "Website lead form",
    subtitle: "Simulates a website enquiry. Posts to POST /webhooks/leads without an admin token.",
  }, siteForm, siteResult);

  const instagramCard = card({
    title: "Instagram simulator",
    subtitle: "Send a synthetic instagram_dm, instagram_comment, or instagram_lead_form event.",
  }, igForm, igResult);

  const stepsCard = card({
    title: "Suggested demo script",
    subtitle: "A short end-to-end run through the pipeline.",
  },
  h("ol", { class: "step-list" },
    h("li", null, "Send the website form or an Instagram preset and read the decision card (score, route, status, guards)."),
    h("li", null, "Open Leads to inspect extracted fields, evidence, scoring signals, and the AI audit trail."),
    h("li", null, "Use Demo controls → Run task tick, then Fast-forward clock to expire clarification windows or follow-ups."),
    h("li", null, "Run the tick again and check Human Review for timeouts, sensitive flags, or low-confidence leads."),
    h("li", null, "Claim, correct, requalify, or record an outcome in Human Review; verify each action in the Audit Log."),
    h("li", null, "Open Conversations to reply manually and watch message limits and opt-out suppression take effect.")));

  const header = card({
    title: "Capture & simulate",
    subtitle: "All events are synthetic. Outbound email stays dry-run unless the API is explicitly configured for delivery.",
  },
  h("div", { class: "row" },
    badge("Website", "info"),
    badge("Instagram DM", "violet"),
    badge("Instagram comment", "violet"),
    badge("Instagram lead form", "violet"),
    badge("Clock & tick", "outline")));

  clear(root);
  root.append(h("div", { class: "stack" },
    header,
    h("div", { class: "split-even" }, websiteCard, instagramCard),
    h("div", { class: "split-even" }, controlsCard, stepsCard)));
}

export default {
  id: "demo",
  title: "Demo & Capture",
  subtitle: "Capture test leads from the website form or Instagram simulator, and drive the demo clock and task tick.",
  group: "Capture",
  icon: "i-demo",
  render,
};
