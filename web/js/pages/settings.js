import {
  apiBase,
  DEFAULT_API_BASE,
  saveApiBase,
  checkHealth,
  session,
  h,
  card,
  toast,
  errText,
} from "../core.js?v=20261229a";

async function render(root) {
  const apiState = h("span", { class: "feedback", role: "status" });
  const apiInput = h("input", {
    type: "url",
    value: apiBase(),
    placeholder: DEFAULT_API_BASE || (typeof location !== "undefined" ? location.origin : "Same origin"),
    spellcheck: "false",
    autocomplete: "off",
  });
  const reviewerInput = h("input", { type: "text", value: session.reviewer, maxlength: 100, autocomplete: "off" });

  const apiForm = h("form", {
    class: "stack",
    onSubmit: async (event) => {
      event.preventDefault();
      try {
        const saved = saveApiBase(apiInput.value);
        apiInput.value = saved;
        apiState.textContent = `Saved. Requests now go to ${saved || "same origin"}.`;
        apiState.className = "feedback success";
        toast("API base saved to localStorage.", "success");
        const ok = await checkHealth();
        apiState.textContent = ok
          ? `Saved. ${saved} responded to /health.`
          : `Saved, but ${saved} did not respond to /health.`;
        apiState.className = ok ? "feedback success" : "feedback error";
      } catch (err) {
        apiState.textContent = errText(err);
        apiState.className = "feedback error";
      }
    },
  },
  h("label", { class: "field" }, h("span", null, "API base URL"), apiInput,
    h("span", { class: "hint" }, `Default: ${DEFAULT_API_BASE || "same origin"} · stored in localStorage under prewise_api_base`)),
  h("div", { class: "form-actions" },
    h("button", { class: "btn primary", type: "submit" }, "Save API base"),
    h("button", {
      class: "btn secondary",
      type: "button",
      onClick: async () => {
        apiState.textContent = "Checking /health…";
        apiState.className = "feedback";
        const ok = await checkHealth();
        apiState.textContent = ok ? `Healthy: ${apiBase()} responded to /health.` : `Unreachable: ${apiBase()} did not respond to /health.`;
        apiState.className = ok ? "feedback success" : "feedback error";
        toast(ok ? "API health check passed." : "API health check failed.", ok ? "success" : "error");
      },
    }, "Test connection")),
  apiState);

  const reviewerForm = h("form", {
    class: "stack",
    onSubmit: (event) => {
      event.preventDefault();
      const value = reviewerInput.value.trim();
      if (!value) {
        toast("Reviewer name cannot be empty.", "error");
        return;
      }
      session.reviewer = value;
      toast(`Reviewer set to ${value} for this tab.`, "success");
    },
  },
  h("label", { class: "field" }, h("span", null, "Reviewer identity"), reviewerInput,
    h("span", { class: "hint" }, "Sent with claim, assign, correct, requalify, and outcome actions. Kept in memory for this tab.")),
  h("div", { class: "form-actions" }, h("button", { class: "btn secondary", type: "submit" }, "Use this reviewer")));

  const safetyCard = card({
    title: "Safety posture",
    subtitle: "Guardrails enforced by the backend on every request.",
  },
  h("ul", { class: "issue-list" },
    h("li", null, "Deterministic code owns scoring, routing, status transitions, sending, and message limits."),
    h("li", null, "Opt-out requests are suppressed before any outbound message; limits cap threads at 4 messages and 2 clarifying questions."),
    h("li", null, "Outbound email stays in dry-run unless delivery is explicitly configured and the recipient is allowlisted."),
    h("li", null, "This demo console is open for reviewers; audit log inputs are masked before storage."),
    h("li", null, "The console runs on synthetic demo data only — do not paste real customer PII.")));

  const resetCard = card({
    title: "Demo data",
    subtitle: "Destructive reset is intentionally not exposed here.",
  },
  h("div", { class: "stack" },
    h("p", { class: "small-text muted" },
      "The API has no destructive reset endpoint, so this console does not offer a reset button. To start from a clean demo dataset, restart the API process (in-memory store) or reseed through the evaluation/demo tooling."),
    h("div", { class: "form-actions" },
      h("button", { class: "btn danger-soft", type: "button", disabled: true, title: "No destructive reset endpoint exists" }, "Reset demo data (unavailable)"),
      h("span", { class: "small-text muted" }, "Disabled: would require a destructive backend endpoint."))));

  root.append(h("div", { class: "stack" },
    card({ title: "API connection", subtitle: "Where requests are sent." }, apiForm),
    card({ title: "Reviewer", subtitle: "Name recorded against human review actions." }, reviewerForm),
    h("div", { class: "split-even" }, safetyCard, resetCard)));
}

export default {
  id: "settings",
  title: "Settings",
  subtitle: "API connection, reviewer identity, and safety posture.",
  group: "Workspace",
  icon: "i-settings",
  render,
};
