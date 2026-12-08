import { api } from "./api.js";
import { badge, clear, f2, f3, h, skeleton, statusBadge } from "./ui.js";

const RUNS = [["extractive", "No key (extractive)"], ["live", "Live LLM (Groq, prompt v2)"], ["live_v1", "Live, prompt v1 (first run)"]];

export function mount(root, ctx) {
  const body = h("div", { class: "stack" }, skeleton(5));
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "Evaluation"), h("p", {}, "All 16 final questions run through the same pipeline, with settings frozen on the calibration set first. These are the numbers of reports/evaluation_report.md."))),
    body);
  api("/api/evaluation").then((data) => draw(data)).catch((e) => clear(body).append(h("p", { class: "err", role: "alert" }, e.message)));

  function draw(data) {
    const available = RUNS.filter(([k]) => data.runs[k]);
    let current = available[0][0];
    const holder = h("div", { class: "stack" });
    const seg = h("div", { class: "seg", role: "group", "aria-label": "Generation mode" }, available.map(([k, label]) => h("button", { type: "button", "aria-pressed": String(k === current), onclick: (ev) => { current = k; for (const b of seg.children) b.setAttribute("aria-pressed", String(b === ev.currentTarget)); show(); } }, label)));
    clear(body).append(h("div", { class: "row" }, seg), holder);
    show();

    function show() {
      const run = data.runs[current]; const m = run.metrics; const cfg = data.decision.config;
      const tiles = [
        [f3(m.decision_accuracy), "Decision accuracy", `${m.false_answers} false answers, ${m.false_abstentions} false abstentions`],
        [f3(m["recall@k"]), `recall@${cfg.k}`, `hit rate ${f3(m["hit_rate@k"])}`],
        [f3(m["mrr@k"]), `MRR@${cfg.k}`, "first relevant chunk rank"],
        [f3(m.answer_relevance), "Answer relevance", "required-term coverage"],
        [f3(m.citation_correctness), "Citation correctness", `precision ${f3(m.citation_precision)}`],
        [m.faithfulness_literal == null ? "n/a" : f3(m.faithfulness_literal), "Faithfulness (literal)", m.faithfulness_literal == null ? "paraphrases are not rated automatically" : "every sentence is a quote"],
        [m.faithfulness_ledger == null ? "n/a" : f3(m.faithfulness_ledger), "Evidence-ledger support", `${m.sentences_for_review ?? 0} sentences for human review`],
        [String(m.citation_failures), "Citation failures", "rejected by the guard"],
      ].map(([v, l, n]) => h("div", { class: "tile" }, h("div", { class: "v" }, v), h("div", { class: "l" }, l), h("div", { class: "n" }, n)));
      const rows = run.rows.map((r) => {
        const detail = h("tr", { hidden: true }, h("td", { colspan: "7" }, detailBlock(r)));
        const btn = h("button", { class: "btn ghost small", type: "button", "aria-expanded": "false", onclick: () => { const open = btn.getAttribute("aria-expanded") === "true"; btn.setAttribute("aria-expanded", String(!open)); detail.hidden = open; } }, r.id);
        const sup = !r.should_abstain;
        const tr = h("tr", {}, h("td", {}, btn), h("td", {}, r.question), h("td", {}, r.expected_sources.join(", ") || "none (should abstain)"), h("td", {}, statusBadge(r.status)),
          h("td", {}, r.correct_decision ? badge("correct", "good", "✓") : badge("wrong", "bad", "✕")),
          h("td", { class: "num" }, sup ? f2(r.relevance) : "n/a"), h("td", { class: "num" }, r.gate_top_score == null ? "n/a" : f3(r.gate_top_score)));
        return [tr, detail];
      });
      clear(holder).append(
        h("div", { class: "tiles" }, tiles),
        h("p", { class: "small muted" }, `Frozen settings: ${cfg.chunk.strategy} chunks (max ${cfg.chunk.max_chars} chars), ${cfg.mode} retrieval, top-${cfg.k}, evidence threshold ${cfg.threshold}. Frozen ${data.decision.frozen_at} from calibration.json only. One question moves a metric by about 0.06: a teaching fixture, not proof of production reliability.`),
        h("div", { class: "table-wrap" }, h("table", {}, h("caption", { class: "sr-only" }, "Per-question results"),
          h("thead", {}, h("tr", {}, ["ID", "Question", "Expected source", "Status", "Decision", "Relevance", "Best cosine"].map((t, i) => h("th", { scope: "col", class: i >= 5 ? "num" : "" }, t)))), h("tbody", {}, rows))));
    }
  }

  function detailBlock(r) {
    return h("div", { class: "stack" },
      h("div", {}, h("strong", {}, "Retrieved: "), r.retrieved.map((x) => `${x.chunk_id} (${f2(x.score)}${x.removed ? ", removed" : ""})`).join(", ")),
      h("div", {}, h("strong", {}, "Answer: "), r.answer),
      r.cited.length ? h("div", {}, h("strong", {}, "Cited: "), r.cited.join(", ")) : null,
      r.reason ? h("div", { class: "muted" }, r.reason) : null,
      r.missing_terms && r.missing_terms.length ? h("div", { class: "muted" }, `Missing required terms: ${r.missing_terms.join(", ")}`) : null,
      r.safety_events && r.safety_events.length ? badge(`planted instruction removed from ${r.safety_events.join(", ")}`, "bad", "✕") : null);
  }
}
