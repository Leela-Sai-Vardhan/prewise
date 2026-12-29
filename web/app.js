import { checkHealth, h, clear, clearCache, closeModal, pageSkeleton } from "./js/core.js?v=20261229a";
import { closeDetailDrawer } from "./js/lead-detail.js?v=20261229a";

const PAGES = [
  { id: "overview", title: "Overview", subtitle: "Live pipeline health, activity, and items awaiting a human.", group: "Monitor", icon: "i-overview", load: () => import("./js/pages/overview.js?v=20261229a") },
  { id: "leads", title: "Leads", subtitle: "Search, filter, sort, and inspect every captured lead.", group: "Monitor", icon: "i-leads", load: () => import("./js/pages/leads.js?v=20261229a") },
  { id: "review", title: "Human Review", subtitle: "Claim, correct, requalify, and resolve escalated leads.", group: "Operations", icon: "i-review", load: () => import("./js/pages/review.js?v=20261229a") },
  { id: "conversations", title: "Conversations", subtitle: "Inbound and outbound messages per lead, with manual reply (dry-run safe).", group: "Monitor", icon: "i-chat", load: () => import("./js/pages/conversations.js?v=20261229a") },
  { id: "automation", title: "Automation", subtitle: "Guardrails, outbound limits, scheduler status, and error queue.", group: "Operations", icon: "i-automation", load: () => import("./js/pages/automation.js?v=20261229a") },
  { id: "analytics", title: "Analytics", subtitle: "Lead volume, conversion funnel, and score trends over time.", group: "Monitor", icon: "i-analytics", load: () => import("./js/pages/analytics.js?v=20261229a") },
  { id: "evaluation", title: "Evaluation", subtitle: "Frozen 36-case benchmark comparing prompt v1 and v2.", group: "Workspace", icon: "i-evaluation", load: () => import("./js/pages/evaluation.js?v=20261229a") },
  { id: "audit", title: "Audit Log", subtitle: "Masked LLM inputs, outputs, latency, tokens, and decisions.", group: "Operations", icon: "i-audit", load: () => import("./js/pages/audit.js?v=20261229a") },
  { id: "settings", title: "Settings", subtitle: "API connection, reviewer identity, and safety posture.", group: "Workspace", icon: "i-settings", load: () => import("./js/pages/settings.js?v=20261229a") },
  { id: "demo", title: "Demo & Capture", subtitle: "Simulate website and Instagram leads, and advance the demo clock.", group: "Capture", icon: "i-demo", load: () => import("./js/pages/demo.js?v=20261229a") },
];
const GROUP_ORDER = ["Monitor", "Operations", "Workspace", "Capture"];
const PAGE_CACHE = new Map();
const SIDEBAR_KEY = "prewise_sidebar_collapsed";
const THEME_KEY = "prewise_theme";

function icon(symbolId) {
  return h("svg", { class: "icon", "aria-hidden": "true" }, h("use", { href: `#${symbolId}` }));
}

function buildNav() {
  const nav = document.getElementById("nav");
  clear(nav);
  for (const group of GROUP_ORDER) {
    const pages = PAGES.filter((page) => page.group === group);
    if (!pages.length) continue;
    nav.append(h("p", { class: "nav-section" }, group));
    for (const page of pages) {
      const link = h("a", { class: "nav-item", href: `#/${page.id}`, title: `${page.title} — ${page.group}`, dataset: { nav: page.id } },
        icon(page.icon),
        h("span", { class: "nav-label" }, page.title));
      link.addEventListener("mouseenter", () => { loadPageModule(page).catch(() => {}); }, { once: true });
      link.addEventListener("focus", () => { loadPageModule(page).catch(() => {}); }, { once: true });
      nav.append(link);
    }
  }
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [idPart, ...rest] = raw.split("/");
  return { id: idPart || "overview", params: rest.filter((part) => part !== "") };
}

let routeSeq = 0;

async function loadPageModule(page) {
  if (!PAGE_CACHE.has(page.id)) {
    PAGE_CACHE.set(page.id, page.load().then((mod) => mod.default));
  }
  return PAGE_CACHE.get(page.id);
}

async function route() {
  const seq = ++routeSeq;
  const { id, params } = parseHash();
  let page = PAGES.find((item) => item.id === id);
  if (!page) {
    page = PAGES[0];
    history.replaceState(null, "", "#/overview");
  }
  closeDetailDrawer();
  document.getElementById("pageGroup").textContent = page.group;
  document.getElementById("pageIcon").querySelector("use").setAttribute("href", `#${page.icon}`);
  document.getElementById("pageTitle").textContent = page.title;
  document.getElementById("pageSubtitle").textContent = page.subtitle || "";
  document.title = `${page.title} · Prewise Lead Automation`;
  for (const link of document.querySelectorAll("#nav .nav-item")) {
    const active = link.dataset.nav === page.id;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const view = document.getElementById("view");
  clear(view);
  view.append(pageSkeleton(`Loading ${page.title}`));
  try {
    const mod = await loadPageModule(page);
    if (seq !== routeSeq) return;
    clear(view);
    await mod.render(view, { params });
  } catch (err) {
    if (seq !== routeSeq) return;
    PAGE_CACHE.delete(page.id);
    clear(view);
    view.append(h("div", { class: "error-box" }, `Unexpected error while rendering this view: ${err && err.message ? err.message : String(err)}`));
  }
  if (seq === routeSeq) window.scrollTo(0, 0);
}

function closeDrawerAndHash() {
  closeDetailDrawer();
  if (/^#\/(leads|conversations)\/.+/.test(location.hash)) {
    history.replaceState(null, "", location.hash.replace(/\/[^/]+\/?$/, ""));
  }
}

function applySidebarCollapsed(shell, toggle, collapsed, persist) {
  shell.classList.toggle("sidebar-collapsed", collapsed);
  const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
  toggle.setAttribute("aria-expanded", String(!collapsed));
  toggle.setAttribute("aria-label", label);
  toggle.title = `${label} ( [ )`;
  if (persist) {
    try { localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0"); } catch (_) { /* storage unavailable */ }
  }
}

function currentTheme() {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

function applyTheme(theme, persist) {
  const dark = theme === "dark";
  if (dark) document.documentElement.dataset.theme = "dark";
  else delete document.documentElement.dataset.theme;
  const button = document.getElementById("themeToggle");
  if (button) {
    const label = dark ? "Switch to light theme" : "Switch to dark theme";
    button.setAttribute("aria-label", label);
    button.title = label;
    button.setAttribute("aria-pressed", String(dark));
  }
  if (persist) {
    try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (_) { /* storage unavailable */ }
  }
}

function wireShell() {
  window.addEventListener("hashchange", route);
  document.getElementById("refreshPage").addEventListener("click", () => { clearCache(); route(); });
  const themeToggle = document.getElementById("themeToggle");
  applyTheme(currentTheme(), false);
  themeToggle.addEventListener("click", () => {
    applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
  });
  document.getElementById("drawerClose").addEventListener("click", closeDrawerAndHash);
  document.getElementById("drawerBackdrop").addEventListener("click", closeDrawerAndHash);
  document.getElementById("modalClose").addEventListener("click", closeModal);
  const dialog = document.getElementById("modal");
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) closeModal();
  });
  const shell = document.querySelector(".app-shell");
  const sidebarToggle = document.getElementById("sidebarToggle");
  let collapsed = false;
  try { collapsed = localStorage.getItem(SIDEBAR_KEY) === "1"; } catch (_) { /* storage unavailable */ }
  applySidebarCollapsed(shell, sidebarToggle, collapsed, false);
  sidebarToggle.addEventListener("click", () => {
    applySidebarCollapsed(shell, sidebarToggle, !shell.classList.contains("sidebar-collapsed"), true);
  });
  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const typing = target instanceof Element && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
    if (event.key === "[" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      applySidebarCollapsed(shell, sidebarToggle, !shell.classList.contains("sidebar-collapsed"), true);
      return;
    }
    if (event.key === "Escape" && !document.getElementById("drawer").hidden) {
      closeDrawerAndHash();
    }
  });
}

buildNav();
wireShell();
checkHealth();
route();
