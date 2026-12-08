import { api } from "./api.js";
import { badge, clear, f2, f3, h, skeleton } from "./ui.js";

const GROUPS = ["calibration (3 supported)", "probes: exact codes", "probes: reworded"];
const table = (caption, heads, rows, numFrom = 99) =>
  h("div", { class: "table-wrap" }, h("table", {}, h("caption", { class: "sr-only" }, caption),
    h("thead", {}, h("tr", {}, heads.map((t, i) => h("th", { scope: "col", class: i >= numFrom ? "num" : "" }, t)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c, i) => h(i === 0 ? "th" : "td", i === 0 ? { scope: "row" } : { class: i >= numFrom ? "num" : "" }, c)))))));

export function mount(root) {
  const body = h("div", { class: "stack" }, skeleton(6));
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "Methods"),
      h("p", {}, "How the settings were chosen: chunking strategies, retrieval methods, and a plain table of what went wrong and where it gets fixed. Everything here is read from the calibration record, not from the final questions."))),
    body);
  Promise.all([api("/api/evaluation"), api("/api/symptoms")]).then(([ev, symptoms]) => draw(ev.decision, symptoms)).catch((e) => clear(body).append(h("p", { class: "err", role: "alert" }, e.message)));

  function draw(decision, symptoms) {
    const ev = decision.evidence; const win = decision.config;
    const strategies = [...new Set(ev.retrieval_candidates.map((c) => c.strategy))];
    const chunkRows = strategies.map((st) => {
      const c = ev.retrieval_candidates.find((x) => x.strategy === st && x.mode === win.mode && x.k === win.k);
      const chosen = c.strategy === ev.winner.strategy;
      return [h("span", {}, st, " ", chosen ? badge("chosen", "good", "✓") : null), c.eligible ? "yes" : "baseline only", f2(c["recall@k"]), f3(c["mrr@k"]), f2(c.best_accuracy), f2(c.threshold), f3(c["probe_mrr@5"])];
    });
    const methodRows = ev.scoreboard.map((m) => [m.method, ...GROUPS.map((g) => f3(m[g]["mrr@5"]))]);
    clear(body).append(
      h("section", { class: "card stack" }, h("h2", {}, "Chunking comparison"),
        h("p", { class: "small muted" }, `Each strategy at ${win.mode} retrieval, top-${win.k}, scored on the six calibration questions plus eight author-written probes. Whole-document and fixed windows are baselines: a citation needs a unit smaller than an article, so only real splitters were eligible.`),
        table("Chunking strategies", ["Strategy", "Eligible", "recall@k", "MRR@k", "Best accuracy", "Threshold", "Probe MRR@5"], chunkRows, 2)),
      h("section", { class: "card stack" }, h("h2", {}, "Retrieval scoreboard: which method when"),
        h("p", { class: "small muted" }, "MRR@5 by method. BM25 wins on exact codes, dense wins on rewording, the hybrid keeps both, and the frozen choice is the hybrid. Each change is a hypothesis with a number, not a feeling."),
        table("Retrieval methods", ["Method", ...GROUPS], methodRows, 1)),
      h("section", { class: "card stack" }, h("h2", {}, "Symptom, reason, fix"),
        h("p", { class: "small muted" }, "From the evaluation report: what was seen, where it came from, and which layer owns the fix."),
        table("Symptoms", ["Symptom", "Where it came from", "Fix, with the layer that owns it"], symptoms.map((s) => [s.symptom, s.reason, s.fix]))));
  }
}
