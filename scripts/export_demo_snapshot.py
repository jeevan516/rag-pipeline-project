"""Record the static-demo data from the RUNNING local app: real responses, saved as data/*.json.

    uv run python scripts/export_demo_snapshot.py [--base http://127.0.0.1:8823] [--out demo-data]

Each Playground example is asked once through /api/ask (live generation, as the running app is configured) and the
full response object is stored. Nothing is invented: every file is what the API returned. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

GETS = {
    "meta": "/api/meta",
    "attacks": "/api/attacks",
    "threshold": "/api/threshold",
    "symptoms": "/api/symptoms",
    "evaluation": "/api/evaluation",
}


def call(base: str, path: str, body: dict | None = None, timeout: int = 900):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, headers={"content-type": "application/json"} if data else {})  # noqa: S310 (base is the local app)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        return json.loads(r.read())


def write(out: Path, name: str, obj) -> None:
    (out / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8823")
    ap.add_argument("--out", default="demo-data")
    ap.add_argument("--pause", type=float, default=6.0, help="seconds between live questions")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    snap = {name: call(args.base, path) for name, path in GETS.items()}
    meta = snap["meta"]
    for name, obj in snap.items():
        write(out, name, obj)

    runs = []
    for sample in meta["samples"]:
        try:
            resp = call(args.base, "/api/ask", {"question": sample["question"], "live": bool(meta["live_available"])})
        except urllib.error.HTTPError as exc:
            print(f"{sample['label']}: HTTP {exc.code}, skipped", file=sys.stderr)
            continue
        runs.append(
            {"label": sample["label"], "kind": sample["kind"], "question": sample["question"], "response": resp}
        )
        print(f"{sample['label']}: {resp['status']}")
        time.sleep(args.pause)
    write(out, "runs", runs)

    ids = {r["response"].get("request_id") for r in runs}
    log = call(args.base, "/api/requests")
    mine = [r for r in log["requests"] if r.get("request_id") in ids]
    # only the recorded runs, and no reviewer verdicts: the demo has none
    write(out, "requests", {"requests": [{**r, "review": None} for r in mine], "counts": {"approve": 0, "flag": 0}})
    write(out, "attacks_run", call(args.base, "/api/attacks/run", {}))

    taken = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    write(out, "snapshot", {"taken_at": taken, "questions": len(runs)})
    print(f"wrote {len(runs)} runs to {out} at {taken}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
