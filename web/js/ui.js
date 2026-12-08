// Tiny DOM helpers. All server text goes through textContent / text nodes, never innerHTML.
export function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k === "style") Object.assign(el.style, v); // CSSOM, allowed by the CSP (no style attributes)
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return el;
}

const NS = "http://www.w3.org/2000/svg";
export function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.setAttribute("class", v);
    else if (k === "text") el.textContent = v;
    else if (k === "style") Object.assign(el.style, v);
    else el.setAttribute(k, v);
  }
  for (const c of kids.flat(Infinity)) if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}

export const f2 = (x) => (x == null ? "n/a" : Number(x).toFixed(2));
export const f3 = (x) => (x == null ? "n/a" : Number(x).toFixed(3));

// status -> [glyph, word, tone]; colour is never the only signal
const STATUS = {
  answered: ["✓", "Answered", "good"],
  insufficient_evidence: ["○", "Abstained", "warn"],
  blocked_input: ["✕", "Blocked at input", "bad"],
  citation_failed: ["✕", "Citation check failed", "bad"],
};
export function statusBadge(status) {
  const [glyph, word, tone] = STATUS[status] || ["?", status, "plain"];
  return h("span", { class: `badge ${tone}` }, h("span", { "aria-hidden": "true" }, glyph), word);
}
export function badge(text, tone = "plain", glyph = "") {
  return h("span", { class: `badge ${tone}` }, glyph ? h("span", { "aria-hidden": "true" }, glyph) : null, text);
}

export function skeleton(lines = 3) {
  return h("div", { class: "sk-lines", "aria-hidden": "true" }, Array.from({ length: lines }, () => h("div", { class: "skeleton" })));
}

export function scanner(text) {
  const svg = s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, s("path", { d: "M12 2 L14 10 L22 12 L14 14 L12 22 L10 14 L2 12 L10 10 Z", fill: "currentColor" }));
  return h("span", { class: "scan", role: "status" }, svg, text);
}

export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

// split an answer into text and citation chips
export function withCitations(text, valid = []) {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(/\[([A-Za-z0-9][A-Za-z0-9_-]*)\]/g)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const ok = valid.includes(m[1]);
    out.push(h("span", { class: `cite${ok ? "" : " bad"}`, title: ok ? "citation found in the retrieved evidence" : "citation NOT in the retrieved evidence" }, ok ? "✓ " : "✕ ", m[1]));
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// One shared hover/focus tooltip for chart marks (text only, positioned through the CSSOM).
let tipEl = null;
export function tip(el, text) {
  el.setAttribute("aria-label", text);
  const show = (x, y) => {
    if (!tipEl) { tipEl = h("div", { class: "tip", role: "presentation" }); document.body.append(tipEl); }
    tipEl.textContent = text; tipEl.dataset.on = "1";
    const w = tipEl.offsetWidth;
    tipEl.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, x + 12))}px`; tipEl.style.top = `${y + 14}px`;
  };
  const hide = () => { if (tipEl) tipEl.dataset.on = ""; };
  el.addEventListener("pointermove", (e) => show(e.clientX, e.clientY));
  el.addEventListener("pointerleave", hide);
  el.addEventListener("focus", () => { const b = el.getBoundingClientRect(); show(b.left, b.bottom); });
  el.addEventListener("blur", hide);
  return el;
}
