// In the static demo build (scripts/build_demo.py injects window.NS_DEMO) every call is answered from data/*.json
// next to the page: recorded real runs for /api/ask, snapshots for the rest. The normal build never sets NS_DEMO.
const DEMO = typeof window !== "undefined" ? window.NS_DEMO : undefined;
export const isDemo = () => Boolean(DEMO);

const STATIC = {
  "/api/meta": "data/meta.json",
  "/api/attacks": "data/attacks.json",
  "/api/threshold": "data/threshold.json",
  "/api/requests": "data/requests.json",
  "/api/symptoms": "data/symptoms.json",
  "/api/evaluation": "data/evaluation.json",
  "/api/attacks/run": "data/attacks_run.json",
};

async function demoApi(path, body) {
  if (path === "/api/ask") {
    const runs = await (await fetch("data/runs.json")).json();
    const hit = runs.find((r) => r.question === (body.question || "").trim());
    if (!hit) throw new Error("Demo: only the recorded example questions can be replayed. Run the app locally for free text.");
    return hit.response;
  }
  if (path === "/api/review") throw new Error("Demo: reviewer verdicts are not saved.");
  const file = STATIC[path];
  if (!file) throw new Error(`Demo: no snapshot for ${path}.`);
  const res = await fetch(file);
  if (!res.ok) throw new Error(`Demo: snapshot ${file} missing (${res.status}).`);
  return res.json();
}

export async function api(path, body) {
  if (DEMO) return demoApi(path, body);
  const opts = body === undefined ? {} : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) {
    const detail = data && data.detail;
    throw new Error(typeof detail === "string" ? detail : Array.isArray(detail) ? "The request was not valid (check the length)." : `Request failed (${res.status}).`);
  }
  return data;
}
