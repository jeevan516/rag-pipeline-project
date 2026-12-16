import { api, isDemo } from "./api.js";
import { badge, clear, h, skeleton, statusBadge } from "./ui.js";

const REASON_LABEL = {
  wrong_answer: "Wrong answer",
  missing_or_wrong_citation: "Missing or wrong citation",
  unsafe_content: "Unsafe content",
  should_have_refused: "Should have refused",
  should_have_answered: "Should have answered",
  other: "Other",
};

function entailBadge(en) {
  if (en.state === "fallback") return badge("Live answer replaced (not entailed)", "bad", "✕");
  if (en.state === "review") return badge("Entailment: needs a human check", "warn", "○");
  return badge("Entailment: all entailed", "good", "✓");
}

// Approve / flag controls for one request; reused under the playground answer and in the review log.
export function reviewControls(requestId, current, onDone) {
  if (!requestId || isDemo()) return null;
  const status = h("span", { class: "small", role: "status" }, current ? `Your verdict: ${current.verdict}${current.reason ? ` (${REASON_LABEL[current.reason]})` : ""}` : "");
  const send = async (body) => {
    try { const r = await api("/api/review", { request_id: requestId, ...body }); status.textContent = `Saved: ${r.verdict}${r.reason ? ` (${REASON_LABEL[r.reason]})` : ""}.`; if (onDone) onDone(r); form.hidden = true; }
    catch (e) { status.textContent = e.message; }
  };
  const reason = h("select", { id: `rs-${requestId}`, "aria-label": "Reason for the flag" }, Object.entries(REASON_LABEL).map(([k, v]) => h("option", { value: k }, v)));
  const note = h("input", { type: "text", maxlength: "200", placeholder: "Optional note (200 characters)", "aria-label": "Note", class: "grow" });
  const form = h("div", { class: "row", hidden: true }, reason, note, h("button", { type: "button", class: "btn small", onclick: () => send({ verdict: "flag", reason: reason.value, note: note.value }) }, "Save flag"));
  return h("div", { class: "stack review" }, h("h3", {}, "Reviewer verdict"),
    h("div", { class: "row" },
      h("button", { type: "button", class: "btn ghost small", onclick: () => send({ verdict: "approve" }) }, "✓ Approve"),
      h("button", { type: "button", class: "btn ghost small", "aria-expanded": "false", onclick: (ev) => { form.hidden = !form.hidden; ev.currentTarget.setAttribute("aria-expanded", String(!form.hidden)); } }, "⚑ Flag"),
      status),
    form);
}

export function mount(root) {
  const body = h("div", { class: "stack" }, skeleton(4));
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "Review log"),
      h("p", {}, "The last questions this service answered, one JSON line each, with the verdict a person gave. Approvals and flags are appended to reviews.jsonl and never edited; a later verdict on the same request wins. Flagged answers are the first candidates for new test questions."))),
    body);
  load();

  function load() {
    api("/api/requests").then(draw).catch((e) => clear(body).append(h("p", { class: "err", role: "alert" }, e.message)));
  }
  function draw(data) {
    const items = data.requests.map((r) => {
      const gates = (r.chunks || []).map((c) => `${c.id} ${c.score == null ? "" : Number(c.score).toFixed(2)}${c.accepted ? " ✓" : ""}`).join(" · ");
      return h("li", { class: "card stack" },
        h("div", { class: "row" }, statusBadge(r.status), h("span", { class: "mono small" }, r.request_id || "no id"), h("span", { class: "small muted" }, `${r.ts} · ${r.latency_ms} ms · ${r.generation_mode} · prompt ${r.prompt_version}`),
          r.review ? badge(r.review.verdict === "flag" ? `flagged: ${REASON_LABEL[r.review.reason] || "n/a"}` : "approved", r.review.verdict === "flag" ? "warn" : "good", r.review.verdict === "flag" ? "⚑" : "✓") : null),
        h("p", {}, r.question),
        r.reason ? h("p", { class: "small muted" }, r.reason) : null,
        r.entailment ? h("div", { class: "row" }, entailBadge(r.entailment), h("span", { class: "small muted" }, `${r.entailment.counts.entailed} entailed, ${r.entailment.counts.review} review, ${r.entailment.counts.not_entailed} not entailed`)) : null,
        gates ? h("p", { class: "small mono muted" }, gates) : null,
        r.review && r.review.note ? h("p", { class: "small" }, `Note: ${r.review.note}`) : null,
        reviewControls(r.request_id, r.review, () => setTimeout(load, 300)));
    });
    clear(body).append(
      h("div", { class: "tiles" },
        h("div", { class: "tile" }, h("div", { class: "v" }, String(data.counts.approve)), h("div", { class: "l" }, "approved")),
        h("div", { class: "tile" }, h("div", { class: "v" }, String(data.counts.flag)), h("div", { class: "l" }, "flagged"))),
      items.length ? h("ul", { class: "stack", style: { listStyle: "none", padding: "0", margin: "0" } }, items) : h("p", { class: "empty" }, "No requests yet. Ask a question in the Playground first."));
  }
}
