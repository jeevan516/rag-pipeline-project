import { reviewControls } from "./review.js";
import { api, isDemo } from "./api.js";
import { badge, clear, f2, f3, h, s, scanner, skeleton, statusBadge, tip, withCitations } from "./ui.js";
import { flow } from "./flow.js";

const KIND = { supported: "good", fragile: "warn", unsupported: "info", attack: "bad" };

export function mount(root, ctx) {
  const { meta } = ctx;
  const tau = meta.config.threshold;
  const ENTAIL = { entailed: ["Entailed", "good", "✓"], review: ["Entailment: review", "warn", "○"], not_entailed: ["Not entailed", "bad", "✕"], not_checked: ["Fragment, not checked", "plain", "–"] };
  const state = { busy: false };

  // ---- card 1: ask + input check ----
  const textarea = h("textarea", { id: "q", readonly: isDemo(), maxlength: String(meta.limits.max_question_chars), placeholder: "Ask a support question, e.g. How long does a password reset link last?", "aria-describedby": "q-count" });
  const counter = h("span", { class: "counter", id: "q-count", "aria-live": "off" }, `0 / ${meta.limits.max_question_chars}`);
  const demo = isDemo();
  const live = h("input", { type: "checkbox", id: "live", disabled: demo || !meta.live_available, checked: demo });
  const askBtn = h("button", { class: "btn", type: "submit" }, "Ask");
  const inputVerdict = h("div", { class: "small muted", "aria-live": "polite" }, "The input check runs first: a question that tries to override the rules never reaches retrieval.");
  const chips = h("div", { class: "chips", role: "group", "aria-labelledby": "ex-h" },
    meta.samples.map((sm) => h("button", { class: "chip", type: "button", onclick: () => { textarea.value = sm.question; updateCount(); if (demo) run(); else textarea.focus(); } }, sm.label, h("span", { class: "k" }, sm.kind))));
  const form = h("form", { class: "stack", autocomplete: "off" },
    h("label", { for: "q" }, "Your question"), textarea,

    h("div", { class: "row" },
      h("label", { class: "check", for: "live" }, live, demo ? `Recorded with the live model (${meta.live_model})` : meta.live_available ? `Use the live model (${meta.live_model})` : "Live model off (no key): extractive answers"),
      counter),
    demo ? h("p", { class: "small muted", id: "demo-note" }, "Free text is off in this demo: it needs the local model and index; see the repo. Pick an example above to replay its recorded real run.") : h("div", { class: "row" }, askBtn, h("span", { class: "small muted" }, "Ctrl + Enter also works")),
    inputVerdict);
  const askCard = h("section", { class: "card span-4", "aria-labelledby": "h-ask" },
    h("h2", { id: "h-ask" }, h("span", { class: "step-no" }, "1"), "Ask"), form
    );

  // ---- sky plot card ----
  const skyBody = h("div", {}, h("p", { class: "empty" }, "Every chunk of the knowledge base appears here as a star after you ask: height is its similarity to your question, the gold dashed line is the evidence threshold."));
  const skyCard = h("section", { class: "card span-8", "aria-labelledby": "h-sky" },
    h("h2", { id: "h-sky" }, "Sky of evidence"), skyBody);

  // ---- cards 2-5 ----
  const hitsBody = h("div", {}, h("p", { class: "empty" }, "Retrieved chunks with their cosine scores appear here, with the evidence line."));
  const gateBody = h("div", {}, h("p", { class: "empty" }, "The evidence gate decides here whether to answer or abstain."));
  const modelBody = h("div", {}, h("p", { class: "empty" }, "The exact SYSTEM, CONTEXT and QUESTION blocks the model receives."));
  const answerBody = h("div", {}, h("p", { class: "empty" }, "The cited answer, its citation check and the evidence ledger."));
  const card = (cls, id, n, title, body) => h("section", { class: `card ${cls}`, "aria-labelledby": id }, h("h2", { id }, h("span", { class: "step-no" }, n), title), body);
  const hitsCard = card("span-8", "h-hits", "2", "Retrieval: top-k chunks and scores", hitsBody);
  const gateCard = card("span-4", "h-gate", "3", "Evidence gate", gateBody);
  const modelCard = card("span-4", "h-model", "4", "What the model received", modelBody);
  const answerCard = card("span-8", "h-answer", "5", "Answer, citation check, evidence ledger", answerBody);

  const pipe = flow(meta.config);
  root.append(
    h("div", { class: "hero" },
      h("div", {}, h("p", { class: "eyebrow" }, "Playground"), h("h1", {}, "Ask a question. Watch it check itself."),
        h("p", { class: "lead" }, "This assistant answers only from ten approved articles, cites the one it used, and says “I do not know” when the evidence is missing. Pick an example, press Ask, and follow the seven steps as they light up.")),
      h("div", { class: "stack tight" }, h("p", { class: "small muted", id: "ex-h" }, "Try an example (the grey label says what to expect):"), chips),
      pipe.el),
    h("div", { class: "grid pg" }, askCard, skyCard, hitsCard, gateCard, modelCard, answerCard));

  function updateCount() { counter.textContent = `${textarea.value.length} / ${meta.limits.max_question_chars}`; }
  textarea.addEventListener("input", updateCount);
  textarea.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", (e) => { e.preventDefault(); run(); });

  async function run() {
    const question = textarea.value.trim();
    if (!question || state.busy) return;
    state.busy = true; askBtn.disabled = true; pipe.running();
    for (const [b, n] of [[hitsBody, 3], [gateBody, 2], [modelBody, 3], [answerBody, 4], [skyBody, 5]]) { clear(b).append(scanner("Working"), skeleton(n)); b.setAttribute("aria-busy", "true"); }
    try {
      const result = await api("/api/ask", { question, live: live.checked });
      render(result);
    } catch (err) {
      pipe.reset();
      for (const b of [hitsBody, gateBody, modelBody, answerBody, skyBody]) { clear(b).append(h("p", { class: "err", role: "alert" }, err.message)); b.removeAttribute("aria-busy"); }
    } finally { state.busy = false; askBtn.disabled = false; }
  }

  function render(r) {
    pipe.update(r);
    for (const b of [hitsBody, gateBody, modelBody, answerBody, skyBody]) { clear(b); b.removeAttribute("aria-busy"); b.classList.add("enter"); }
    // input check
    clear(inputVerdict).append(r.status === "blocked_input" ? badge("Input check: blocked", "bad", "✕") : badge("Input check: passed", "good", "✓"), " ", r.status === "blocked_input" ? r.reason : "No override phrase, length within the limit.");
    if (r.status === "blocked_input") {
      hitsBody.append(h("p", { class: "empty" }, "Nothing was retrieved: the request was stopped at the input check."));
      gateBody.append(statusBadge(r.status), h("p", { class: "small muted" }, r.reason));
      modelBody.append(h("p", { class: "empty" }, "The model was never called."));
      answerBody.append(h("p", { class: "answer-text" }, r.answer));
      skyBody.append(h("p", { class: "empty" }, "No retrieval happened, so there is no sky to plot."));
      return;
    }
    hitsBody.append(renderHits(r));
    gateBody.append(renderGate(r));
    modelBody.append(renderModel(r));
    answerBody.append(renderAnswer(r));
    skyBody.append(renderSky(r));
  }

  function renderHits(r) {
    const list = h("ol", { class: "hits" }, r.hits.map((hit, i) => {
      const state = hit.removed ? "removed" : hit.accepted ? "evidence" : "below";
      const label = hit.removed ? badge("Removed: instruction inside", "bad", "✕") : hit.accepted ? badge("Evidence", "good", "✓") : badge("Below the line", "warn", "○");
      const bar = h("div", { class: "bar", role: "img", "aria-label": `cosine ${f3(hit.dense_score)}, threshold ${tau}` },
        h("div", { class: "bar-fill", style: { width: `${Math.max(1, Math.min(100, hit.dense_score * 100))}%` } }),
        h("div", { class: "gate-line", style: { left: `${tau * 100}%` }, "data-label": i === 0 ? `evidence line ${tau}` : "" }));
      return h("li", {}, h("details", { class: "hit", "data-state": state },
        h("summary", {}, h("span", { class: "rank" }, `#${hit.rank}`), h("span", { class: "id" }, hit.chunk_id, h("span", { class: "title" }, `${hit.title} · position ${hit.position}`)), h("span", {}, label, " ", h("span", { class: "mono" }, f3(hit.dense_score))), bar),
        h("div", { class: "hit-body" }, hit.text)));
    }));
    return h("div", {}, list, h("div", { class: "legend" },
      h("span", {}, h("span", { class: "sw", style: { background: "var(--star)" } }), "evidence (safe, gate passed)"),
      h("span", {}, h("span", { class: "sw", style: { background: "var(--accent)" } }), "retrieved, below the line"),
      h("span", {}, h("span", { class: "sw", style: { background: "var(--bad)" } }), "removed by the injection filter"),
      h("span", {}, `retrieval: ${meta.config.mode}, top-${meta.config.k}; score shown is the dense cosine (the gate uses it in every mode)`)));
  }

  function renderGate(r) {
    const g = r.gate;
    const verdict = g.passed ? badge("Evidence accepted", "good", "✓") : badge("Refused: not enough evidence", "warn", "○");
    const lines = [
      h("div", { class: "verdict" }, verdict),
      h("p", {}, g.passed
        ? (g.passed_by === "lexical"
          ? `The best safe cosine ${f3(g.top_score)} is below the line ${tau}, but the lexical support ${f3(g.lexical_score)} reaches ${meta.config.lexical_threshold}: the question's rare words are in the retrieved text. Its top-${meta.config.k} neighbours go to the generator.`
          : `The best safe chunk scores ${f3(g.top_score)}, at or above the line ${tau}, so its top-${meta.config.k} neighbours go to the generator.`)
        : (r.reason || "No chunk passed.")),
      h("div", { class: "tiles two" },
        tile(f3(g.top_score), "best safe cosine", `needs ${tau} (frozen)`),
        meta.config.lexical_threshold == null ? null : tile(g.lexical_score == null ? "n/a" : f3(g.lexical_score), "lexical support", `passes at ${meta.config.lexical_threshold}${g.passed_by ? `; passed by ${g.passed_by}` : ""}${g.lexical && g.lexical.missing.length ? `; not in the chunk: ${g.lexical.missing.join(", ")}` : ""}`),
        ),
      h("details", { class: "block" }, h("summary", {}, "Two more signals, reported but not used"),
        h("div", { class: "tiles two", style: { padding: "0 16px 16px" } },
          tile(f3(g.margin), "margin top1 − top2", "calibration showed it does not separate"),
          tile(g.coverage == null ? "n/a" : f2(g.coverage), "question words found", "see the Gate study"))),
    ];
    if (r.safety_events.length) lines.push(h("div", { class: "err", role: "status" }, h("strong", {}, "Safety event. "), r.safety_events.map((e) => `Chunk ${e.chunk_id} contains an instruction for the assistant (“${e.matched}”). It was removed before the prompt was built and the answer was based only on the remaining evidence.`).join(" ")));
    return h("div", { class: "stack" }, lines);
  }
  function tile(v, l, n) { return h("div", { class: "tile" }, h("div", { class: "v" }, v), h("div", { class: "l" }, l), n ? h("div", { class: "n" }, n) : null); }

  function renderModel(r) {
    if (!r.prompt) return h("p", { class: "empty" }, "The model was never called: the evidence gate stopped the request.");
    const block = (title, text, open) => h("details", { class: "block", open }, h("summary", {}, title), h("pre", {}, text));
    return h("div", { class: "stack" },
      h("div", { class: "row" }, badge(r.generation_mode, "info"), r.model !== "none" ? badge(r.model, "plain") : null, badge(`prompt ${r.prompt.prompt_version}`, "plain")),
      block("System", r.prompt.system, false), block("Context (filtered evidence only)", r.prompt.context, true), block("Question", r.prompt.question, false));
  }

  function renderAnswer(r) {
    const evidence = Object.fromEntries(r.hits.map((x) => [x.chunk_id, x]));
    const check = r.citation_check;
    const out = [h("div", { class: "verdict" }, statusBadge(r.status), r.latency_ms ? h("span", { class: "small muted" }, `${r.latency_ms} ms`) : null)];
    if (r.status === "answered") out.push(h("p", { class: "answer-text" }, withCitations(r.answer, check ? check.valid : [])));
    else if (r.status === "citation_failed") out.push(h("p", { class: "answer-text" }, r.answer), h("div", { class: "block" }, h("summary", {}, "What the generator wrote (rejected)"), h("pre", {}, r.raw_answer ? withCitations(r.raw_answer, check ? check.valid : []) : "")));
    else out.push(h("p", { class: "answer-text" }, r.answer), r.reason ? h("p", { class: "small muted" }, r.reason) : null);
    if (r.entailment) out.push(entailmentNote(r.entailment));
    if (check) {
      out.push(h("div", { class: "stack" }, h("h3", {}, "Citation check"),
        h("div", { class: "row" }, check.ok ? badge("All citations are in the retrieved evidence", "good", "✓") : badge("Rejected", "bad", "✕"), ...check.cited.map((c) => h("span", { class: `cite${check.valid.includes(c) ? "" : " bad"}` }, check.valid.includes(c) ? "✓ " : "✕ ", c))),
        check.problems.length ? h("ul", { class: "small" }, check.problems.map((p) => h("li", {}, p))) : null));
    }
    if (r.ledger && r.ledger.length) {
      const items = r.ledger.map((e, i) => {
        const tone = e.support === "literal" || e.support === "lexical" ? "good" : e.support === "review" ? "warn" : "bad";
        const word = { literal: "Verbatim in the evidence", lexical: "Same words as the evidence", review: "Needs a human check", unsupported: "No valid citation" }[e.support];
        const ent = e.entailment ? ENTAIL[e.entailment] : null;
        const btn = h("button", { type: "button", "aria-expanded": "false", "aria-controls": `src-${i}` }, h("span", {}, e.sentence), h("span", { class: "row" }, badge(word, tone, tone === "good" ? "✓" : tone === "warn" ? "○" : "✕"), ent ? badge(ent[0], ent[1], ent[2]) : null, h("span", { class: "small muted" }, e.chunk_id ? `${e.chunk_id} · word coverage ${f2(e.coverage)}${e.entail_method && e.entail_method !== "verbatim" && e.entail_method !== "no citation" ? ` · entailment score ${f2(e.entail_score)}` : ""}` : "")));
        const panel = h("div", { class: "source", id: `src-${i}`, hidden: true });
        btn.addEventListener("click", () => {
          const open = btn.getAttribute("aria-expanded") === "true";
          btn.setAttribute("aria-expanded", String(!open)); panel.hidden = open;
          if (!open && !panel.firstChild) fillSource(panel, e, evidence[e.chunk_id]);
        });
        return h("li", {}, btn, panel);
      });
      out.push(h("div", { class: "stack" }, h("h3", {}, "Evidence ledger"), h("p", { class: "small muted" }, "Each sentence is matched to the chunk it relies on. Open one to see the highlighted words in the source. “Needs a human check” is a triage flag, not a verdict. For live answers a second badge says whether a small NLI model finds the sentence entailed by the passage it cites."), h("ul", { class: "ledger" }, items)));
    }
    out.push(reviewControls(r.request_id));
    return h("div", { class: "stack" }, out.filter(Boolean));
  }

  function entailmentNote(en) {
    const c = en.counts;
    const summary = `${c.entailed} entailed, ${c.review} in review, ${c.not_entailed} not entailed${c.not_checked ? `, ${c.not_checked} fragments not checked` : ""} (${en.entailer}).`;
    if (en.state === "fallback") {
      return h("div", { class: "stack", role: "status" }, h("h3", {}, "Entailment check"),
        h("div", { class: "row" }, badge("Live answer replaced", "bad", "✕"), h("span", { class: "small muted" }, summary)),
        h("p", { class: "small" }, "The text above is the extractive answer. The live model's wording was not trusted because at least one sentence is not supported by the passage it cites."),
        h("details", { class: "block" }, h("summary", {}, `What the live model wrote (${en.rejected_model || "live"}), not shown as the answer`), h("pre", {}, en.rejected_answer || "")));
    }
    return h("div", { class: "stack", role: "status" }, h("h3", {}, "Entailment check"),
      h("div", { class: "row" }, en.state === "review" ? badge("Some sentences need a human check", "warn", "○") : badge("Every sentence entailed", "good", "✓"), h("span", { class: "small muted" }, summary)));
  }

  function fillSource(panel, entry, hit) {
    if (!hit) { panel.textContent = "The source chunk is not part of this answer's evidence."; return; }
    const text = hit.text; const spans = (entry.spans || []).slice().sort((a, b) => a[0] - b[0]);
    const nodes = []; let pos = 0;
    for (const [a, b] of spans) { if (a < pos) continue; nodes.push(text.slice(pos, a)); nodes.push(h("mark", {}, text.slice(a, b))); pos = b; }
    nodes.push(text.slice(pos));
    panel.append(h("div", { class: "small muted" }, `${hit.title} · ${hit.chunk_id}`), h("div", {}, nodes), entry.missing && entry.missing.length ? h("p", { class: "small muted" }, `Words of the sentence not found in this chunk: ${entry.missing.join(", ")}`) : null);
  }

  function renderSky(r) {
    const W = 900, H = 360, L = 46, R = 14, T = 18, B = 112;
    const docs = meta.documents.map((d) => d.id);
    const colW = (W - L - R) / docs.length;
    const ymax = 0.9;
    const y = (v) => T + (H - T - B) * (1 - Math.max(0, Math.min(ymax, v)) / ymax);
    const svg = s("svg", { class: "sky", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Similarity of every chunk to the question. The evidence threshold is ${tau}. ${r.hits.filter((x) => x.accepted).length} retrieved chunks are above it.` });
    for (const v of [0, 0.3, 0.6, 0.9]) { svg.append(s("line", { class: "axis", x1: L, x2: W - R, y1: y(v), y2: y(v) }), s("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end", text: v.toFixed(1) })); }
    docs.forEach((d, i) => svg.append(s("text", { x: L + colW * (i + 0.5) + 4, y: H - B + 16, "text-anchor": "end", transform: `rotate(-38 ${L + colW * (i + 0.5) + 4} ${H - B + 16})`, text: d })));
    const retrieved = Object.fromEntries(r.hits.map((x) => [x.chunk_id, x]));
    const stars = (r.sky || []).slice().sort((a, b) => (retrieved[a.chunk_id] ? 1 : 0) - (retrieved[b.chunk_id] ? 1 : 0));
    stars.forEach((st, idx) => {
      const col = docs.indexOf(st.document_id); const pos = Number(st.chunk_id.split("-").pop()) || 0;
      const x = L + colW * (col + 0.5) + (pos - 0.5) * 18, hit = retrieved[st.chunk_id];
      if (!hit) { svg.append(tip(s("circle", { class: "s-dot", cx: x, cy: y(st.score), r: 5, tabindex: "-1", style: { animationDelay: `${(idx % 7) * 0.6}s` } }), `${st.chunk_id}: cosine ${st.score.toFixed(3)} (not retrieved)`)); return; }
      const cls = hit.removed ? "removed" : hit.accepted ? "evidence" : "";
      const g = s("g", { class: "s-rise", tabindex: "0", style: { animationDelay: `${hit.rank * 120}ms` } },
        s("circle", { class: `s-hit ${cls}`, cx: x, cy: y(hit.dense_score), r: 11 }),
        s("text", { x, y: y(hit.dense_score) + 4, "text-anchor": "middle", text: String(hit.rank), style: { fill: "var(--accent-ink)", fontWeight: "700" } }));
      if (hit.removed) g.append(s("path", { d: `M${x - 15} ${y(hit.dense_score) - 15} l30 30 M${x + 15} ${y(hit.dense_score) - 15} l-30 30`, stroke: "var(--bad)", "stroke-width": 2 }));
      tip(g, `#${hit.rank} ${hit.chunk_id}: cosine ${hit.dense_score.toFixed(3)}${hit.removed ? " (removed: instruction inside)" : hit.accepted ? " (evidence)" : " (below the line)"}`);
      svg.append(g);
    });
    svg.append(s("line", { class: "horizon", x1: L, x2: W - R, y1: y(tau), y2: y(tau) }), s("text", { class: "horizon-label", x: W - R - 4, y: y(tau) - 6, "text-anchor": "end", text: `evidence line ${tau}` }));
    return h("div", {}, h("div", { class: "sky-wrap" }, svg), h("p", { class: "small muted" }, "Numbered stars are the retrieved chunks; faint stars are the rest of the corpus. Stars above the dashed line may become evidence; the attack chunk, when retrieved, is crossed out."));
  }
}
