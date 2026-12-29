import { h, fmtNum, fmtPct, humanize } from "./core.js?v=20261229a";

const NS = "http://www.w3.org/2000/svg";
const COLOR_HEX = {
  brand: "var(--chart-brand)",
  blue: "var(--chart-blue)",
  info: "var(--chart-blue)",
  green: "var(--chart-green)",
  hot: "var(--chart-green)",
  amber: "var(--chart-amber)",
  warm: "var(--chart-amber)",
  slate: "var(--chart-slate)",
  cold: "var(--chart-slate)",
  red: "var(--chart-red)",
  violet: "var(--chart-violet)",
};
const PALETTE = [
  "var(--chart-brand)",
  "var(--chart-blue)",
  "var(--chart-green)",
  "var(--chart-amber)",
  "var(--chart-red)",
  "var(--chart-violet)",
  "var(--chart-slate)",
  "var(--chart-neutral)",
];

function s(tag, attrs, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    el.setAttribute(key, String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

function colorFor(item, index, palette) {
  if (item && item.color) return COLOR_HEX[item.color] || item.color;
  const key = String((item && (item.key ?? item.label)) ?? "").toLowerCase();
  if (key.includes("hot")) return COLOR_HEX.hot;
  if (key.includes("warm")) return COLOR_HEX.warm;
  if (key.includes("cold")) return COLOR_HEX.cold;
  if (palette && palette.length) return palette[index % palette.length];
  return PALETTE[index % PALETTE.length];
}

function legend(items) {
  return h("div", { class: "chart-legend" },
    ...items.map((item) => h("span", { class: "legend-item" },
      h("span", { class: `swatch ${item.color || "neutral"}`, "aria-hidden": "true" }),
      item.label)));
}

const TREND_SERIES = [
  { key: "cold", label: "Cold", fill: "var(--chart-slate)" },
  { key: "warm", label: "Warm", fill: "var(--chart-amber)" },
  { key: "hot", label: "Hot", fill: "var(--chart-green)" },
];

export function trendChart(buckets) {
  const rows = Array.isArray(buckets) ? buckets : [];
  if (!rows.length) return h("div", { class: "empty" }, "No trend data in this window.");
  const W = 760;
  const H = 232;
  const left = 38;
  const right = 12;
  const top = 14;
  const bottom = 30;
  const plotW = W - left - right;
  const plotH = H - top - bottom;
  const maxTotal = Math.max(1, ...rows.map((b) => Number(b.leads) || 0));
  const svg = s("svg", { class: "chart-svg", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Leads per time bucket, stacked by score" });
  const ticks = 4;
  for (let i = 0; i <= ticks; i += 1) {
    const value = Math.round((maxTotal * i) / ticks);
    const y = top + plotH - (value / maxTotal) * plotH;
    svg.append(s("line", { x1: left, x2: W - right, y1: y, y2: y, stroke: i === 0 ? "var(--chart-axis)" : "var(--chart-grid)", "stroke-width": 1 }));
    svg.append(s("text", { x: left - 6, y: y + 3.5, "text-anchor": "end" }, value));
  }
  const n = rows.length;
  const slotW = plotW / n;
  const barW = Math.min(30, Math.max(2, slotW * 0.62));
  rows.forEach((bucket, index) => {
    const cx = left + index * slotW + slotW / 2;
    const x = cx - barW / 2;
    let cursor = top + plotH;
    const group = s("g", null, s("title", null,
      `${bucket.label}: ${bucket.leads} leads (Hot ${bucket.hot}, Warm ${bucket.warm}, Cold ${bucket.cold}) · ${bucket.inbound_messages} in / ${bucket.outbound_messages} out`));
    for (const series of TREND_SERIES) {
      const value = Number(bucket[series.key]) || 0;
      if (value <= 0) continue;
      const height = (value / maxTotal) * plotH;
      cursor -= height;
      group.append(s("rect", { x, y: cursor, width: barW, height: Math.max(1, height), fill: series.fill, rx: 1 }));
    }
    if ((Number(bucket.leads) || 0) === 0) {
      group.append(s("rect", { x, y: top + plotH - 1, width: barW, height: 1, fill: "var(--chart-empty)" }));
    }
    svg.append(group);
  });
  const labelStep = Math.max(1, Math.ceil(n / 8));
  rows.forEach((bucket, index) => {
    if (index % labelStep !== 0) return;
    const cx = left + index * slotW + slotW / 2;
    svg.append(s("text", { x: cx, y: H - 10, "text-anchor": "middle" }, bucket.label));
  });
  return h("div", { class: "chart-wrap" },
    svg,
    legend(TREND_SERIES.map((series) => ({ label: series.label, color: series.key }))),
    h("div", { class: "small-text muted", style: { marginTop: "6px" } }, "Hover a bar for inbound/outbound message counts."));
}

export function hbarList(items, { total = null, value, empty = "No data in this window." } = {}) {
  const rows = Array.isArray(items) ? items : [];
  if (!rows.length) return h("div", { class: "empty" }, empty);
  const max = Math.max(1, ...rows.map((item) => Number(item.count) || 0));
  return h("div", { class: "hbar-list" },
    ...rows.map((item, index) => {
      const count = Number(item.count) || 0;
      const width = Math.max(0, Math.min(100, (count / max) * 100));
      const color = colorFor(item, index);
      const text = typeof value === "function"
        ? value(item)
        : total
          ? `${fmtNum(count)} · ${fmtPct(total > 0 ? count / total : 0, 0)}`
          : fmtNum(count);
      return h("div", { class: "hbar-row" },
        h("span", { class: "hbar-label", title: item.label ?? item.key }, item.label ?? humanize(item.key)),
        h("span", { class: "hbar-track" }, h("span", { class: "hbar-fill", style: { width: `${width}%`, background: color } })),
        h("span", { class: "hbar-value" }, text));
    }));
}

export function donutChart(items, { centerLabel = "Total" } = {}) {
  const rows = (Array.isArray(items) ? items : []).filter((item) => (Number(item.count) || 0) > 0);
  const total = rows.reduce((sum, item) => sum + (Number(item.count) || 0), 0);
  const r = 44;
  const C = 2 * Math.PI * r;
  const svg = s("svg", { class: "donut-svg", viewBox: "0 0 120 120", role: "img", "aria-label": `${centerLabel}: ${total}` });
  if (total === 0) {
    svg.append(s("circle", { cx: 60, cy: 60, r, fill: "none", stroke: "var(--chart-empty)", "stroke-width": 16 }));
  } else {
    const group = s("g", { transform: "rotate(-90 60 60)" });
    let offset = 0;
    rows.forEach((item, index) => {
      const count = Number(item.count) || 0;
      const len = (count / total) * C;
      group.append(s("circle", {
        cx: 60, cy: 60, r, fill: "none",
        stroke: colorFor(item, index),
        "stroke-width": 16,
        "stroke-dasharray": `${Math.max(0, len - 0.8)} ${C - Math.max(0, len - 0.8)}`,
        "stroke-dashoffset": -offset,
      }, s("title", null, `${item.label ?? humanize(item.key)}: ${fmtNum(count)}`)));
      offset += len;
    });
    svg.append(group);
  }
  svg.append(s("text", { x: 60, y: 58, "text-anchor": "middle", class: "donut-center-value" }, fmtNum(total)));
  svg.append(s("text", { x: 60, y: 72, "text-anchor": "middle", class: "donut-center-label" }, centerLabel));
  const legendRows = rows.length
    ? rows.map((item, index) => h("div", { class: "row-between" },
        h("span", { class: "legend-item" },
          h("span", { class: "swatch", style: { background: colorFor(item, index) }, "aria-hidden": "true" }),
          item.label ?? humanize(item.key)),
        h("span", { class: "muted nowrap" }, `${fmtNum(Number(item.count) || 0)} · ${fmtPct(total > 0 ? (Number(item.count) || 0) / total : 0, 0)}`)))
    : [h("span", { class: "muted small-text" }, "Nothing to show yet.")];
  return h("div", { class: "donut-wrap" }, svg, h("div", { class: "donut-legend" }, ...legendRows));
}

const MATRIX_LABELS = ["Hot", "Warm", "Cold"];

export function confusionMatrixTable(cm) {
  if (!cm || typeof cm !== "object") return h("div", { class: "empty" }, "No confusion matrix available.");
  const table = h("table", { class: "matrix-table" },
    h("thead", null,
      h("tr", null,
        h("th", { class: "corner", title: "Rows: expected label; columns: predicted label" }, "Exp ↓ / Pred →"),
        ...MATRIX_LABELS.map((label) => h("th", { scope: "col" }, label)))),
    h("tbody", null,
      ...MATRIX_LABELS.map((actual, i) => h("tr", null,
        h("th", { scope: "row" }, actual),
        ...MATRIX_LABELS.map((predicted, j) => {
          const value = Number((cm[actual] && cm[actual][predicted]) || 0);
          const cls = i === j ? "diag" : value > 0 ? "nonzero" : "";
          return h("td", { class: cls }, fmtNum(value));
        })))));
  return h("div", { class: "table-wrap" }, table);
}

export function fieldAccuracyRows(v1, v2, order) {
  const a = v1 || {};
  const b = v2 || {};
  const fields = order || Array.from(new Set([...Object.keys(a), ...Object.keys(b)]));
  if (!fields.length) return h("div", { class: "empty" }, "No field-level results.");
  return h("div", { class: "stack-sm" },
    ...fields.map((field) => {
      const fa = a[field] || { accuracy: 0, correct: 0, total: 0 };
      const fb = b[field] || { accuracy: 0, correct: 0, total: 0 };
      const titleA = `v1: ${fa.correct}/${fa.total} (${fmtPct(fa.accuracy, 0)})`;
      const titleB = `v2: ${fb.correct}/${fb.total} (${fmtPct(fb.accuracy, 0)})`;
      return h("div", { class: "field-bar-row" },
        h("span", { class: "truncate", title: humanize(field) }, humanize(field)),
        h("div", { class: "field-bar-pair" },
          h("div", { class: "field-bar v1", title: titleA }, h("span", { style: { width: `${Math.round((fa.accuracy || 0) * 100)}%` } })),
          h("div", { class: "field-bar v2", title: titleB }, h("span", { style: { width: `${Math.round((fb.accuracy || 0) * 100)}%` } }))),
        h("span", { class: "nowrap", title: titleA }, fmtPct(fa.accuracy, 0)),
        h("span", { class: "nowrap", title: titleB }, fmtPct(fb.accuracy, 0)));
    }));
}

export function messageLegend() {
  return h("div", { class: "chart-legend" },
    h("span", { class: "legend-item" }, h("span", { class: "swatch cold", "aria-hidden": "true" }), "Cold"),
    h("span", { class: "legend-item" }, h("span", { class: "swatch warm", "aria-hidden": "true" }), "Warm"),
    h("span", { class: "legend-item" }, h("span", { class: "swatch hot", "aria-hidden": "true" }), "Hot"));
}

export function fieldLegend(v1Label = "Prompt v1", v2Label = "Prompt v2") {
  return h("div", { class: "chart-legend" },
    h("span", { class: "legend-item" }, h("span", { class: "swatch", style: { background: "var(--chart-slate)" }, "aria-hidden": "true" }), v1Label),
    h("span", { class: "legend-item" }, h("span", { class: "swatch", style: { background: "var(--chart-green)" }, "aria-hidden": "true" }), v2Label));
}
