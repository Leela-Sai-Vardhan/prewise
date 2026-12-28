import { checkHealth, h, clear, closeModal } from "./js/core.js";
import { closeDetailDrawer } from "./js/lead-detail.js";
import overview from "./js/pages/overview.js";
import leads from "./js/pages/leads.js";
import review from "./js/pages/review.js";
import conversations from "./js/pages/conversations.js";
import automation from "./js/pages/automation.js";
import analytics from "./js/pages/analytics.js";
import evaluation from "./js/pages/evaluation.js";
import audit from "./js/pages/audit.js";
import settings from "./js/pages/settings.js";
import demo from "./js/pages/demo.js";

const PAGES = [overview, leads, review, conversations, automation, analytics, evaluation, audit, settings, demo];
const GROUP_ORDER = ["Monitor", "Operations", "Workspace", "Capture"];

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
      nav.append(h("a", { class: "nav-item", href: `#/${page.id}`, dataset: { nav: page.id } },
        icon(page.icon),
        h("span", { class: "nav-label" }, page.title)));
    }
  }
}

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [idPart, ...rest] = raw.split("/");
  return { id: idPart || "overview", params: rest.filter((part) => part !== "") };
}

let routeSeq = 0;

async function route() {
  const seq = ++routeSeq;
  const { id, params } = parseHash();
  let page = PAGES.find((item) => item.id === id);
  if (!page) {
    page = PAGES[0];
    history.replaceState(null, "", "#/overview");
  }
  closeDetailDrawer();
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
  try {
    await page.render(view, { params });
  } catch (err) {
    if (seq !== routeSeq) return;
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

function wireShell() {
  window.addEventListener("hashchange", route);
  document.getElementById("refreshPage").addEventListener("click", () => { route(); });
  document.getElementById("drawerClose").addEventListener("click", closeDrawerAndHash);
  document.getElementById("drawerBackdrop").addEventListener("click", closeDrawerAndHash);
  document.getElementById("modalClose").addEventListener("click", closeModal);
  const dialog = document.getElementById("modal");
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) closeModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.getElementById("drawer").hidden) {
      closeDrawerAndHash();
    }
  });
}

buildNav();
wireShell();
checkHealth();
route();
