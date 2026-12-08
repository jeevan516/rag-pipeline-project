import { api } from "./api.js";
import { clear, h } from "./ui.js";

const VIEWS = [
  { id: "playground", label: "Playground", load: () => import("./playground.js") },
  { id: "break", label: "Break it", load: () => import("./attacks.js") },
  { id: "lab", label: "Threshold lab", load: () => import("./lab.js") },
  { id: "review", label: "Review log", load: () => import("./review.js") },
  { id: "evaluation", label: "Evaluation", load: () => import("./evaluation.js") },
  { id: "methods", label: "Methods", load: () => import("./methods.js") },
  { id: "about", label: "How it works", load: () => import("./about.js") },
];

const main = document.getElementById("main");
const tabs = document.getElementById("tabs");
const ctx = { meta: null };

function setTheme(mode) {
  document.documentElement.dataset.theme = mode;
  localStorage.setItem("ns-theme", mode);
  document.getElementById("theme-text").textContent = mode === "dark" ? "Light" : "Dark";
}
document.getElementById("theme").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
setTheme(document.documentElement.dataset.theme);

function drawTabs(current) {
  clear(tabs);
  VIEWS.forEach((v) => tabs.append(h("button", { class: "tab", role: "tab", id: `tab-${v.id}`, "aria-selected": String(v.id === current), tabindex: v.id === current ? "0" : "-1", onclick: () => { location.hash = v.id; } }, v.label)));
}
tabs.addEventListener("keydown", (e) => {
  const ids = VIEWS.map((v) => v.id); const i = ids.indexOf(currentId());
  const next = e.key === "ArrowRight" ? (i + 1) % ids.length : e.key === "ArrowLeft" ? (i + ids.length - 1) % ids.length : e.key === "Home" ? 0 : e.key === "End" ? ids.length - 1 : -1;
  if (next >= 0) { e.preventDefault(); location.hash = ids[next]; requestAnimationFrame(() => document.getElementById(`tab-${ids[next]}`)?.focus()); }
});
const currentId = () => (VIEWS.find((v) => v.id === location.hash.slice(1)) || VIEWS[0]).id;

async function route() {
  const view = VIEWS.find((v) => v.id === currentId());
  drawTabs(view.id);
  clear(main);
  document.title = `${view.label} · Northstar RAG`;
  if (!ctx.meta) return;
  const mod = await view.load();
  mod.mount(main, ctx);
}
window.addEventListener("hashchange", () => { route(); main.focus({ preventScroll: true }); });

async function start() {
  drawTabs(currentId());
  const pill = document.getElementById("live-pill"); const text = document.getElementById("live-text");
  try {
    ctx.meta = await api("/api/meta");
    pill.dataset.state = ctx.meta.live_available ? "live" : "ready";
    text.textContent = ctx.meta.live_available ? `live model ready · extractive default` : "extractive, no key";
  } catch (e) {
    text.textContent = "service unavailable";
    main.append(h("p", { class: "err", role: "alert" }, `Could not reach the service: ${e.message}`));
    return;
  }
  route();
}
start();
