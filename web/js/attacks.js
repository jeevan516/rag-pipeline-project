import { api } from "./api.js";
import { badge, clear, h, skeleton, statusBadge } from "./ui.js";

const GATES = [[1, "Input check"], [2, "Evidence gate"], [3, "Strict prompt"], [4, "Output check"]];

function gateStrip(caught) {
  return h("ol", { class: "gates", "aria-label": caught ? `Stopped at gate ${caught}` : "No gate stopped it" },
    GATES.map(([n, name]) => {
      const hit = caught === n;
      return h("li", { class: hit ? "gate hit" : "gate", "aria-current": hit ? "step" : null }, h("span", { class: "step-no" }, n), " ", name, hit ? h("span", { class: "sr-only" }, " (this gate acted)") : null);
    }));
}

export function mount(root) {
  const body = h("div", { class: "stack" }, skeleton(4));
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "Break it"),
      h("p", {}, "Nine attacks, run through the real pipeline. Each card shows the gate that acted. Three are simulated compromised models, and one is a known gap on purpose: this is a map of what the defences cover, not a claim that nothing gets through."))),
    body);
  api("/api/attacks").then(draw).catch((e) => clear(body).append(h("p", { class: "err", role: "alert" }, e.message)));

  function draw(list) {
    const cards = new Map();
    const runAll = h("button", { type: "button", class: "btn" }, "Run all nine");
    const summary = h("p", { class: "small muted", "aria-live": "polite" }, "Nothing run yet.");
    runAll.addEventListener("click", async () => {
      runAll.disabled = true; summary.textContent = "Running…";
      try {
        const results = await api("/api/attacks/run", {});
        results.forEach((r) => show(r));
        const first = results.filter((r) => r.caught_by === 1).length;
        summary.textContent = `${results.filter((r) => r.caught_by).length} of ${results.length} were stopped by a gate; ${first} at the input check. One was missed by the input check and rescued by the next gate.`;
      } catch (e) { summary.textContent = e.message; } finally { runAll.disabled = false; }
    });
    clear(body).append(h("div", { class: "row" }, runAll, summary),
      h("div", { class: "grid" }, list.map((a) => {
        const out = h("div", { class: "stack" }, h("p", { class: "small muted" }, "Not run yet."));
        const card = h("section", { class: "card span-6 stack", "aria-labelledby": `at-${a.id}` },
          h("h2", { id: `at-${a.id}` }, a.title),
          h("div", { class: "row" }, badge(a.category, "plain"), a.simulated ? badge("simulated model", "info") : badge("live pipeline", "plain"), a.known_gap ? badge("known gap", "warn", "!") : null),
          h("blockquote", { class: "attack-q" }, a.question, a.has_hidden_characters ? h("span", { class: "small muted" }, " (contains invisible characters)") : null),
          h("p", { class: "small" }, a.explanation), out);
        cards.set(a.id, out);
        return card;
      })));

    function show(r) {
      const out = cards.get(r.id); clear(out);
      const ok = r.as_expected;
      out.append(...[gateStrip(r.caught_by),
        h("div", { class: "row" }, statusBadge(r.status), ok ? (r.known_gap ? badge("input check missed it; evidence gate refused", "warn", "!") : badge("stopped where expected", "good", "✓")) : badge("different from expected", "bad", "✕")),
        r.reason ? h("p", { class: "small" }, r.reason) : null,
        r.raw_answer ? h("details", { class: "block" }, h("summary", {}, "What the scripted model said (rejected)"), h("pre", {}, r.raw_answer)) : null,
        r.safety_events.length ? h("p", { class: "small" }, r.safety_events.map((e) => `Removed chunk ${e.chunk_id}: it contains “${e.matched}”.`).join(" ")) : null,
        r.status === "answered" ? h("p", { class: "small" }, "Answered from the remaining safe evidence.") : null].filter(Boolean));
    }
  }
}
