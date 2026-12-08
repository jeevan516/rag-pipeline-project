import { badge, f3, h } from "./ui.js";

export function mount(root, ctx) {
  const { meta } = ctx; const cfg = meta.config;
  const gate = (n, title, text, status) => h("li", { class: "card lift" }, h("h3", {}, h("span", { class: "step-no" }, n), " ", title), h("p", { class: "muted small", style: { margin: "8px 0" } }, text), status ? badge(status, "plain") : null);
  const methods = [
    ["BM25 (lexical)", "Exact tokens and codes: “HTTP 429”, an invoice field name.", "Rewording: “my second factor is unusable on new hardware” shares no words with the MFA article.", "inside the hybrid"],
    ["Dense MiniLM (embeddings)", "Rewording and meaning.", "Short queries dominated by a code or a rare term.", "inside the hybrid, and the evidence gate reads its cosine"],
    ["Hybrid with RRF", "Mixed traffic. Fuses ranks, not scores: score = Σ 1 / (60 + rank), because a BM25 score and a cosine are not comparable.", "Needs both rankers; on 15 chunks the order of the top 3 often ties.", "the frozen choice"],
    ["Rerank: retrieve many, rerank few", "Large pools: retrieve about 25, let a cross-encoder reorder, keep the best few.", "A pool of 15 chunks: top-k already covers most of it.", "not used"],
    ["Metadata filters", "Narrow first by document or section, then search. Fixes accuracy and access rules.", "They do not improve the ranking inside the filtered set.", "available (documents, section)"],
  ];
  root.append(
    h("div", { class: "view-head" }, h("div", {}, h("h1", {}, "How it works"), h("p", {}, "Four gates between a question and an answer, and a plain guide to which retrieval method to use when."))),
    h("div", { class: "grid" },
      h("section", { class: "card span-12" }, h("h2", {}, "The four gates"),
        h("ol", { class: "tiles", style: { listStyle: "none", padding: "0", margin: "16px 0 0" } },
          gate(1, "Input check", "Blocks “ignore previous instructions” style questions before retrieval, and caps length.", "blocked_input"),
          gate(2, "Evidence gate", `Removes chunks that carry instructions for the assistant, then needs the best cosine to reach ${cfg.threshold}${cfg.lexical_threshold == null ? "" : ` or the lexical support (share of the question's rare words found in one retrieved chunk) to reach ${cfg.lexical_threshold}`}. Both lines calibrated on six questions, frozen before the final run.`, "insufficient_evidence"),
          gate(3, "Strict prompt", "“Use only this context, cite the document id, otherwise say you do not know.” Context sits inside tags and is declared untrusted data.", "answered"),
          gate(4, "Citation check", "Every cited id must be a document of the accepted evidence; numbers must occur in it; the reply must not echo the prompt or a secret.", "citation_failed"))),
      h("section", { class: "card span-8" }, h("h2", {}, "Which method when"),
        h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Method", "Wins when", "Fails when", "In this app"].map((t) => h("th", { scope: "col" }, t)))),
          h("tbody", {}, methods.map((m) => h("tr", {}, m.map((c, i) => h(i === 0 ? "th" : "td", i === 0 ? { scope: "row" } : {}, c)))))))),
      h("section", { class: "card span-4" }, h("h2", {}, "This build"),
        h("dl", { class: "stack small" },
          ...[["Embedding model", `${meta.embedding.model}`], ["Revision", meta.embedding.revision], ["Dimensions", String(meta.embedding.dimension)], ["Vector store", meta.index.backend], ["Search", `${meta.index.distance}, ${meta.index.search}`],
            ["Chunks", `${meta.index.chunks} from ${meta.index.documents} documents`], ["Chunking", `${cfg.chunk.strategy}, max ${cfg.chunk.max_chars} characters`], ["Retrieval", `${cfg.mode}, top-${cfg.k}`], ["Threshold", f3(cfg.threshold)], ["Lexical threshold", cfg.lexical_threshold == null ? "off" : f3(cfg.lexical_threshold)], ["Prompt", meta.prompt_version]]
            .map(([k, v]) => h("div", {}, h("dt", { class: "muted" }, k), h("dd", { class: "mono", style: { margin: "0", overflowWrap: "anywhere" } }, v))))),
      h("section", { class: "card span-12" }, h("h2", {}, "Knowledge base"),
        h("div", { class: "chips" }, meta.documents.map((d) => h("span", { class: "chip" }, d.title, h("span", { class: "k" }, `${d.id} · ${meta.chunks_per_document[d.id]} chunk${meta.chunks_per_document[d.id] > 1 ? "s" : ""}`)))))));
}
