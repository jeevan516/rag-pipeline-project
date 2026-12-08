import { api } from "./api.js";
import { badge, clear, f2, f3, h, s, skeleton, tip } from "./ui.js";

const W = 900, PAD = 34, ROW = [70, 170]; // viewBox width, side padding, y of the two rows
const x = (v) => PAD + v * (W - 2 * PAD);
const OUTCOMES = {
  covered_answered: ["Answered, covered", "good", "✓"],
  covered_turned_away: ["Covered but turned away", "warn", "○"],
  unsupported_let_through: ["Not covered but let through", "bad", "✕"],
  unsupported_refused: ["Not covered, refused", "good", "✓"],
};
const outcome = (r, t) => {
  const passed = r.score != null && r.score >= t;
  return r.should_abstain ? (passed ? "unsupported_let_through" : "unsupported_refused") : passed ? "covered_answered" : "covered_turned_away";
};

export function mount(root) {
  const body = h("div", { class: "stack" }, skeleton(5));
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "Threshold lab"),
      h("p", {}, "Drag the evidence line and watch which of the 22 labelled questions would be answered or turned away. Too high and covered questions are turned away; too low and unsupported ones slip through."))),
    body);
  api("/api/threshold").then(draw).catch((e) => clear(body).append(h("p", { class: "err", role: "alert" }, e.message)));

  function draw(data) {
    const frozen = data.frozen;
    let t = frozen, which = "calibration";
    const rows = data.rows;
    const slider = h("input", { type: "range", min: "0", max: "0.9", step: "0.01", value: String(t), id: "tau", "aria-describedby": "tau-help" });
    const readout = h("output", { for: "tau", class: "mono big" }, f2(t));
    const seg = h("div", { class: "seg", role: "group", "aria-label": "Which questions" },
      [["calibration", "Calibration (6)"], ["final", "Final (16), post-hoc"], ["both", "Both"]].map(([k, label]) =>
        h("button", { type: "button", "aria-pressed": String(k === which), onclick: (ev) => { which = k; for (const b of seg.children) b.setAttribute("aria-pressed", String(b === ev.currentTarget)); update(); } }, label)));
    const reset = h("button", { type: "button", class: "btn ghost", onclick: () => set(frozen) }, `Back to the frozen ${frozen}`);
    const range = data.calibration_range;
    const snap = range ? h("button", { type: "button", class: "btn ghost", onclick: () => set(Math.round(((range[0] + range[1]) / 2) * 100) / 100) }, `Middle of the clean calibration range (${f2(range[0])} to ${f2(range[1])})`) : null;
    const plot = h("div", { class: "card" });
    const summary = h("div", { "aria-live": "polite", class: "stack" });
    const table = h("div", { class: "card" });
    clear(body).append(
      h("div", { class: "card stack" },
        h("div", { class: "row" }, h("label", { for: "tau", class: "strong" }, "Evidence threshold"), readout, reset, snap),
        slider,
        h("p", { id: "tau-help", class: "small muted" }, "A question is answered when the best cosine among its safe retrieved chunks is at or above the line. Arrow keys move it by 0.01. This lab shows the dense route only: the real gate also lets a question through on lexical support alone (see the Playground), which is why q07 is answered in the app although it sits below the line here."),
        h("div", { class: "row" }, h("span", { class: "small muted" }, "Show:"), seg)),
      plot, summary, table,
      h("p", { class: "small muted" }, "The frozen number was chosen on the six calibration questions only. The final questions are shown here after the fact so you can see how it behaves; they were not used to choose it, and moving the line to suit them would be tuning on the exam."));
    slider.addEventListener("input", () => { t = Number(slider.value); update(); });
    function set(v) { t = v; slider.value = String(v); update(); }

    const visible = () => rows.filter((r) => which === "both" || r.set === which);

    function update() {
      readout.textContent = f2(t);
      const vis = visible();
      drawPlot(vis);
      const counts = { covered_answered: 0, covered_turned_away: 0, unsupported_let_through: 0, unsupported_refused: 0 };
      vis.forEach((r) => counts[outcome(r, t)]++);
      const total = vis.length;
      const right = counts.covered_answered + counts.unsupported_refused;
      clear(summary).append(
        h("div", { class: "tiles" },
          tile(`${right} of ${total}`, "decisions correct", t === frozen ? "at the frozen threshold" : `at ${f2(t)}, not the frozen ${frozen}`),
          tile(String(counts.covered_turned_away), "covered but turned away", "the document had the answer"),
          tile(String(counts.unsupported_let_through), "not covered but let through", "would reach the generator"),
          tile(String(counts.covered_answered), "covered and answered"), tile(String(counts.unsupported_refused), "not covered and refused")));
      drawTable(vis);
    }

    function drawPlot(vis) {
      const dots = vis.map((r, i) => {
        const o = outcome(r, t); const good = o === "covered_answered" || o === "unsupported_refused";
        const cy = ROW[r.should_abstain ? 1 : 0] + ((i % 5) - 2) * 9; const cx = x(r.score ?? 0);
        const cls = `dot ${good ? "ok" : "off"} ${r.set}`;
        const mark = r.set === "final" ? s("rect", { class: cls, x: cx - 6, y: cy - 6, width: 12, height: 12, transform: `rotate(45 ${cx} ${cy})`, tabindex: "0" }) : s("circle", { class: cls, cx, cy, r: 7, tabindex: "0" });
        return tip(mark, `${r.id} (${r.set}): cosine ${f3(r.score)}. ${OUTCOMES[o][0]}. ${r.question}`);
      });
      const ticks = [0, 0.2, 0.4, 0.6, 0.8, 1].map((v) => s("g", {}, s("line", { class: "axis", x1: x(v), x2: x(v), y1: 30, y2: 210 }), s("text", { x: x(v), y: 228, "text-anchor": "middle" }, f2(v))));
      const svg = s("svg", { class: "sky lab", viewBox: `0 0 ${W} 240`, role: "img", "aria-label": `Strip plot of ${vis.length} questions by best cosine. Line at ${f2(t)}.` },
        s("rect", { class: "zone-away", x: PAD, y: 30, width: Math.max(0, x(t) - PAD), height: 180 }),
        ...ticks,
        s("line", { class: "band-sep", x1: PAD, x2: W - PAD, y1: 120, y2: 120 }),
        s("text", { class: "row-label", x: W - PAD - 4, y: 46, "text-anchor": "end" }, "COVERED BY THE DOCUMENTS"),
        s("text", { class: "row-label", x: W - PAD - 4, y: 136, "text-anchor": "end" }, "NOT COVERED (SHOULD BE REFUSED)"),
        t !== frozen ? s("line", { class: "frozen-line", x1: x(frozen), x2: x(frozen), y1: 30, y2: 210 }) : null,
        s("line", { class: "horizon", x1: x(t), x2: x(t), y1: 26, y2: 214 }),
        s("text", { class: "horizon-label", x: Math.min(x(t) + 6, W - 150), y: 20 }, `line ${f2(t)}`),
        ...dots);
      clear(plot).append(h("h2", {}, "Where each question lands"), h("div", { class: "sky-wrap" }, svg),
        h("ul", { class: "legend key" },
          h("li", {}, h("span", { class: "mk ok" }), "decided correctly at this line"),
          h("li", {}, h("span", { class: "mk off" }), "decided wrongly"),
          h("li", {}, h("span", { class: "mk circ" }), "calibration question"),
          h("li", {}, h("span", { class: "mk dia" }), "final question (post-hoc)"),
          h("li", {}, h("span", { class: "mk zone" }), "turned away (left of the line)")));
    }

    function drawTable(vis) {
      const sorted = [...vis].sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
      clear(table).append(h("h2", {}, "Question by question"),
        h("div", { class: "table-wrap" }, h("table", {}, h("caption", { class: "sr-only" }, "Decision for each labelled question at the chosen line"),
          h("thead", {}, h("tr", {}, ["ID", "Set", "Question", "Best cosine", "Decision at this line"].map((c) => h("th", { scope: "col" }, c)))),
          h("tbody", {}, sorted.map((r) => { const [label, tone, glyph] = OUTCOMES[outcome(r, t)]; return h("tr", {}, h("td", {}, h("span", { class: "mono" }, r.id)), h("td", {}, r.set), h("td", {}, r.question), h("td", { class: "num" }, f3(r.score)), h("td", {}, badge(label, tone, glyph))); })))));
    }
    update();
  }
}

function tile(v, l, n) { return h("div", { class: "tile" }, h("div", { class: "v" }, v), h("div", { class: "l" }, l), n ? h("div", { class: "n" }, n) : null); }
