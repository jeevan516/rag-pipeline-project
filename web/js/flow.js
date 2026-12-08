// The seven-step pipeline strip: shows where a question is, where it stopped, and why.
import { h } from "./ui.js";

const STEPS = [
  ["question", "Question", "You type it"],
  ["input", "Input check", "Blocks override attempts"],
  ["retrieval", "Retrieval", "BM25 + dense, fused (RRF)"],
  ["gate", "Evidence gate", "Dense or lexical evidence"],
  ["prompt", "Prompt", "Only approved passages"],
  ["check", "Answer check", "Citations, numbers, entailment"],
  ["answer", "Cited answer", "Or “I do not know”"],
];
const GLYPH = { idle: "", done: "✓", stop: "✕", warn: "!", skip: "–", run: "…" };
const WORD = { idle: "waiting", done: "passed", stop: "stopped here", warn: "needs a look", skip: "not reached", run: "running" };

export function flow(cfg) {
  const items = STEPS.map(([id, title, cap], i) => {
    const node = h("span", { class: "node", "aria-hidden": "true" }, String(i + 1));
    const caption = h("span", { class: "cap" }, cap);
    const state = h("span", { class: "sr-only" }, WORD.idle);
    const li = h("li", { class: "flow-step", "data-state": "idle", "data-id": id }, node, h("span", { class: "ttl" }, title), caption, state);
    return { id, li, node, caption, state, base: cap, n: i + 1 };
  });
  const el = h("ol", { class: "flow", "aria-label": "Pipeline: question, input check, retrieval, evidence gate, prompt, answer check, cited answer" }, items.map((x) => x.li));
  const by = Object.fromEntries(items.map((x) => [x.id, x]));

  function set(id, st, caption, delay = 0) {
    const x = by[id];
    x.li.dataset.state = st;
    x.node.textContent = GLYPH[st] || String(x.n);
    x.caption.textContent = caption || x.base;
    x.state.textContent = WORD[st];
    x.li.style.animationDelay = `${delay}ms`;
  }
  function reset() { items.forEach((x) => set(x.id, "idle")); }
  function running() { reset(); set("question", "done", "Sent"); set("input", "run", "Checking…"); }

  function update(r) {
    let d = 0; const next = () => (d += 90);
    set("question", "done", "Sent", 0);
    if (r.status === "blocked_input") {
      set("input", "stop", "Blocked before retrieval", next());
      for (const id of ["retrieval", "gate", "prompt", "check"]) set(id, "skip", "Not reached", next());
      set("answer", "stop", "Request refused", next());
      return;
    }
    set("input", "done", "No override phrase", next());
    set("retrieval", "done", `Top-${cfg.k} chunks, ${cfg.mode}`, next());
    const g = r.gate;
    if (!g.passed) {
      set("gate", "stop", g.lexical_score != null && cfg.lexical_threshold != null ? `Dense ${g.top_score ?? "n/a"} < ${cfg.threshold}, lexical ${g.lexical_score} < ${cfg.lexical_threshold}` : `Best cosine ${g.top_score ?? "n/a"} < ${cfg.threshold}`, next());
      set("prompt", "skip", "Model never called", next()); set("check", "skip", "Not reached", next());
      set("answer", "stop", "“I do not know”", next());
      return;
    }
    set("gate", "done", g.passed_by === "lexical" ? `Passed by lexical support ${g.lexical_score}` : `Passed by dense cosine ${g.top_score}`, next());
    set("prompt", "done", r.generation_mode && r.generation_mode.startsWith("live") ? "Live model, strict prompt" : "Extractive generator", next());
    const en = r.entailment;
    if (r.status === "citation_failed") set("check", "stop", "Citation check rejected it", next());
    else if (en && en.state === "fallback") set("check", "warn", "Not entailed: extractive answer used", next());
    else if (en && en.state === "review") set("check", "warn", "Some sentences need a human check", next());
    else if (en) set("check", "done", "Citations valid, sentences entailed", next());
    else set("check", "done", "Citations and numbers valid", next());
    if (r.status === "answered") set("answer", "done", "Answered with citations", next());
    else set("answer", "stop", r.status === "citation_failed" ? "Answer rejected" : "“I do not know”", next());
  }
  reset();
  return { el, update, running, reset };
}
