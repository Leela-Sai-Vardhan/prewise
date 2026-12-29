export const API_STORAGE_KEY = "prewise_api_base";
export const DEFAULT_API_BASE = "";

export const session = {
  adminToken: "",
  reviewer: "demo-reviewer",
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function apiBase() {
  try {
    const param = (new URLSearchParams(location.search).get("api") || "").trim().replace(/\/+$/, "");
    if (param && /^https?:\/\//i.test(param)) return param;
  } catch {
    // location unavailable
  }
  try {
    const stored = (localStorage.getItem(API_STORAGE_KEY) || "").trim();
    if (stored) return stored.replace(/\/+$/, "");
  } catch {
    // storage unavailable: fall back to default
  }
  return DEFAULT_API_BASE;
}

export function saveApiBase(value) {
  const clean = String(value || "").trim().replace(/\/+$/, "");
  if (clean && !/^https?:\/\//i.test(clean)) {
    throw new ApiError("API base must start with http:// or https://", 0);
  }
  clearCache();
  if (clean) {
    localStorage.setItem(API_STORAGE_KEY, clean);
  } else {
    localStorage.removeItem(API_STORAGE_KEY);
  }
  return clean || DEFAULT_API_BASE;
}

function setConnection(state, text) {
  const pill = document.getElementById("connPill");
  if (!pill) return;
  pill.className = state ? `conn-pill ${state}` : "conn-pill";
  pill.textContent = text;
}

const responseCache = new Map();
const inFlight = new Map();
let cacheGeneration = 0;
let lastAdminToken = "";

export function clearCache() {
  responseCache.clear();
  inFlight.clear();
  cacheGeneration += 1;
}

function syncAuthScope() {
  if (session.adminToken !== lastAdminToken) {
    lastAdminToken = session.adminToken;
    clearCache();
  }
}

async function performRequest(path, { method = "GET", body, admin = true, timeoutMs } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (admin) {
    if (!session.adminToken) {
      throw new ApiError("Admin token is not set. Open Settings to add it.", 401);
    }
    headers["X-Admin-Token"] = session.adminToken;
  }
  const effectiveTimeout = timeoutMs ?? (/\/(webhooks\/leads|requalify|tick)$/.test(path) ? 50000 : 25000);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), effectiveTimeout);
  let res;
  try {
    res = await fetch(apiBase() + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (err) {
    clearTimeout(timer);
    if (err && err.name === "AbortError") {
      if (admin) setConnection("warn", "Request timed out");
      throw new ApiError(`Request timed out after ${Math.round(effectiveTimeout / 1000)}s. Please retry.`, 408);
    }
    if (admin) setConnection("err", "API unreachable");
    throw new ApiError(`Network error: could not reach ${apiBase() || location.origin}. Check the API base in Settings.`, 0);
  }
  clearTimeout(timer);
  const text = await res.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    let message = typeof data === "string" && data ? data : `Request failed (${res.status})`;
    if (data && typeof data === "object" && data.detail !== undefined) {
      message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    }
    if (res.status === 401) message = "Admin token rejected. Check the token in Settings.";
    if (admin) setConnection(res.status === 401 ? "warn" : "err", res.status === 401 ? "Auth required" : "API error");
    throw new ApiError(message, res.status);
  }
  if (admin) setConnection("ok", "Connected");
  const rawTotal = res.headers.get("X-Total-Count");
  const total = rawTotal !== null && rawTotal !== "" && Number.isFinite(Number(rawTotal)) ? Number(rawTotal) : null;
  return { data, total };
}

async function request(path, options = {}) {
  const { method = "GET", admin = true, cache = true, ttlMs } = options;
  syncAuthScope();
  const cacheable = String(method).toUpperCase() === "GET" && cache !== false;
  if (!cacheable) {
    const result = await performRequest(path, options);
    if (String(method).toUpperCase() !== "GET" && admin) clearCache();
    return result;
  }
  const key = `${admin ? "a" : "p"}:${path}`;
  const hit = responseCache.get(key);
  if (hit && hit.expires > Date.now()) return { data: hit.data, total: hit.total };
  const pending = inFlight.get(key);
  if (pending) return pending;
  const generation = cacheGeneration;
  const ttl = ttlMs ?? (admin ? 15000 : 60000);
  const promise = performRequest(path, options)
    .then((result) => {
      if (generation === cacheGeneration) {
        responseCache.set(key, { data: result.data, total: result.total, expires: Date.now() + ttl });
      }
      return result;
    })
    .finally(() => {
      if (inFlight.get(key) === promise) inFlight.delete(key);
    });
  inFlight.set(key, promise);
  return promise;
}

export async function api(path, options = {}) {
  return (await request(path, options)).data;
}

export async function apiWithTotal(path, options = {}) {
  return request(path, options);
}

export async function checkHealth() {
  try {
    await api("/health", { admin: false, cache: false });
    if (!session.adminToken) setConnection("ok", "API online");
    return true;
  } catch {
    setConnection("err", "API offline");
    return false;
  }
}

export function queryString(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/* ---------- DOM helpers (text nodes only, never HTML strings) ---------- */

function appendChild(parent, child) {
  if (child === null || child === undefined || child === false || child === true) return;
  if (Array.isArray(child)) {
    for (const item of child) appendChild(parent, item);
    return;
  }
  if (child instanceof Node) {
    parent.appendChild(child);
    return;
  }
  parent.appendChild(document.createTextNode(String(child)));
}

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key === "style") Object.assign(el.style, value);
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (["value", "checked", "disabled", "selected", "hidden", "textContent"].includes(key)) el[key] = value;
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  appendChild(el, children);
  return el;
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

export function fill(el, ...children) {
  clear(el);
  appendChild(el, children);
  return el;
}

export function card({ title, subtitle, actions, flush = false, foot, className = "" } = {}, ...body) {
  const head = title || subtitle || actions
    ? h("div", { class: "card-head" },
        h("div", null,
          title ? h("h2", { class: "card-title" }, title) : null,
          subtitle ? h("p", { class: "card-sub" }, subtitle) : null),
        actions || null)
    : null;
  return h("section", { class: `card ${className}`.trim() },
    head,
    h("div", { class: flush ? "card-body flush" : "card-body" }, ...body),
    foot ? h("div", { class: "card-foot" }, foot) : null);
}

export function loadingBox(text = "Loading…") {
  return h("div", { class: "loading-row" }, h("span", { class: "spinner", "aria-hidden": "true" }), text);
}

export function peekCache(path, { admin = true } = {}) {
  syncAuthScope();
  const hit = responseCache.get(`${admin ? "a" : "p"}:${path}`);
  return hit && hit.expires > Date.now() ? hit.data : undefined;
}

export function skeletonRows(count = 4, label = "Loading list") {
  return h("div", { class: "skeleton-rows", "aria-busy": "true", "aria-label": label },
    ...Array.from({ length: count }, () => h("div", { class: "skeleton skeleton-row" })));
}

export function pageSkeleton(label = "Loading") {
  return h("div", { class: "stack", "aria-busy": "true", "aria-label": label },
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

export function errorState(err, onRetry) {
  const isAuth = err && err.status === 401;
  return h("section", { class: "card" },
    h("div", { class: "state-box" },
      h("strong", null, "Could not load this view"),
      h("p", null, errText(err)),
      isAuth ? h("p", null, "Add or re-enter the admin token under Settings, then retry.") : null,
      onRetry ? h("button", { class: "btn secondary small", type: "button", onClick: onRetry }, "Retry") : null));
}

export function authGate({ title = "Admin session required", description = "Enter the admin token to load this view.", onSaved } = {}) {
  const input = h("input", {
    type: "password",
    name: "admin-token",
    autocomplete: "off",
    placeholder: "X-Admin-Token",
    required: true,
  });
  const feedback = h("p", { class: "feedback", role: "status" });
  const form = h("form", {
    class: "stack",
    onSubmit: async (event) => {
      event.preventDefault();
      const value = input.value.trim();
      if (!value) {
        feedback.textContent = "Enter the admin token.";
        feedback.className = "feedback error";
        return;
      }
      session.adminToken = value;
      feedback.textContent = "Checking token against the API…";
      feedback.className = "feedback";
      try {
        await api("/admin/leads?limit=1");
        feedback.textContent = "";
        setConnection("ok", "Connected");
        toast("Admin token accepted (kept in memory only).", "success");
        if (onSaved) onSaved();
      } catch (err) {
        if (err instanceof ApiError && err.status === 0) {
          feedback.textContent = err.message;
          feedback.className = "feedback error";
          return;
        }
        session.adminToken = "";
        feedback.textContent = errText(err);
        feedback.className = "feedback error";
      }
    },
  });
  form.append(
    h("label", { class: "field" }, h("span", null, "Admin token (X-Admin-Token)"), input),
    h("div", { class: "form-actions" },
      h("button", { class: "btn primary", type: "submit" }, "Unlock view"),
      h("a", { class: "btn ghost", href: "#/settings" }, "Connection settings")),
    feedback,
    h("ul", { class: "gate-steps" },
      h("li", null, "The token is held in memory for this tab only and is cleared on reload."),
      h("li", null, `Requests go to ${apiBase()}. Change this under Settings if needed.`),
      h("li", null, "Read-only demo data is synthetic; no real customer records.")));
  return h("div", { class: "gate" },
    h("section", { class: "card gate-card" },
      h("div", { class: "card-head" },
        h("div", null, h("h2", { class: "card-title" }, title), h("p", { class: "card-sub" }, description))),
      h("div", { class: "card-body" }, form)));
}

/* ---------- Formatting ---------- */

const DATE_TIME = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const DATE_ONLY = new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short", day: "numeric" });

export function fmtDateTime(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : DATE_TIME.format(d);
}

export function fmtDate(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : DATE_ONLY.format(d);
}

export function timeAgo(value) {
  const t = new Date(value).getTime();
  if (Number.isNaN(t)) return "—";
  const diff = Date.now() - t;
  const abs = Math.abs(diff);
  const units = [["y", 31536000000], ["mo", 2592000000], ["d", 86400000], ["h", 3600000], ["m", 60000]];
  for (const [suffix, ms] of units) {
    if (abs >= ms) {
      const n = Math.round(abs / ms);
      return diff >= 0 ? `${n}${suffix} ago` : `in ${n}${suffix}`;
    }
  }
  return "just now";
}

export function timeEl(value) {
  const full = value ? new Date(value).toLocaleString() : "—";
  return h("span", { title: full }, timeAgo(value));
}

export function fmtPct(value, digits = 1) {
  return typeof value === "number" && Number.isFinite(value) ? `${(value * 100).toFixed(digits)}%` : "—";
}

export function fmtNum(value) {
  return typeof value === "number" && Number.isFinite(value) ? new Intl.NumberFormat().format(value) : String(value ?? "—");
}

export function fmtMs(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(2)} s`;
  return `${Math.round(value)} ms`;
}

export function fmtUsd(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `$${value < 0.01 && value > 0 ? value.toFixed(4) : value.toFixed(2)}`;
}

export function humanize(key) {
  return String(key ?? "")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function weightedPct(part, whole) {
  return whole > 0 ? part / whole : 0;
}

/* ---------- Badges ---------- */

export function badge(text, variant = "neutral") {
  return h("span", { class: `badge ${variant}` }, text);
}

export function scoreBadge(score) {
  if (!score) return badge("Unscored", "outline");
  const key = String(score).toLowerCase();
  const variant = key === "hot" ? "hot" : key === "warm" ? "warm" : key === "cold" ? "cold" : "neutral";
  const label = key.charAt(0).toUpperCase() + key.slice(1);
  return badge(label, variant);
}

const STATUS_VARIANTS = {
  new: "neutral",
  qualifying: "brand",
  scored: "outline",
  "follow-up sent": "info",
  "handed over": "violet",
  nurture: "cold",
  "opted-out": "danger",
  closed: "neutral",
};

export function statusBadge(status) {
  const text = status || "—";
  const variant = STATUS_VARIANTS[String(text).toLowerCase()] || "neutral";
  return badge(text, variant);
}

export function errText(err) {
  if (!err) return "Unknown error";
  return err.message || String(err);
}

/* ---------- Toast & modal ---------- */

export function toast(message, kind = "info") {
  const box = document.getElementById("toasts");
  if (!box) return;
  const node = h("div", { class: `toast ${kind}`, role: "status" }, message);
  box.append(node);
  setTimeout(() => node.remove(), 4200);
}

export function openModal({ title, body = [], actions = [] }) {
  const dialog = document.getElementById("modal");
  document.getElementById("modalTitle").textContent = title;
  fill(document.getElementById("modalBody"), body);
  const actionsEl = document.getElementById("modalActions");
  clear(actionsEl);
  for (const action of actions) {
    const button = h("button", {
      type: action.type || "button",
      class: `btn ${action.kind || "secondary"}`,
      onClick: async () => {
        if (!action.onClick) {
          closeModal();
          return;
        }
        button.disabled = true;
        try {
          await action.onClick(closeModal);
        } finally {
          button.disabled = false;
        }
      },
    }, action.label);
    actionsEl.append(button);
  }
  if (!dialog.open) dialog.showModal();
}

export function closeModal() {
  const dialog = document.getElementById("modal");
  if (dialog && dialog.open) dialog.close();
}

export function modalError(message) {
  return h("div", { class: "error-box", role: "alert" }, message);
}

export function debounce(fn, ms = 250) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}
