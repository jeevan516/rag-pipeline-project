"""Reviewer verdicts: a person approves or flags an answer, appended to a JSONL file beside the request log.

Every request already gets a line in requests.jsonl with a request_id. A review is one more line in reviews.jsonl:
{ts, request_id, verdict, reason, note}. Nothing is edited in place; the latest verdict for a request wins when the
two files are joined. The file is the audit trail a human reviewer produces, and the source for "which flagged
answers should become test questions".
"""

from __future__ import annotations

import json
import re
import threading
from datetime import UTC, datetime
from pathlib import Path

VERDICTS = ("approve", "flag")
REASONS = (
    "wrong_answer",
    "missing_or_wrong_citation",
    "unsafe_content",
    "should_have_refused",
    "should_have_answered",
    "other",
)
REQUEST_ID = re.compile(r"^[0-9a-f]{12}$")
TAIL_BYTES = 512 * 1024
_lock = threading.Lock()


def read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if not path.exists():
        return []
    with path.open("rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - TAIL_BYTES))
        data = f.read().decode("utf-8", errors="replace")
    rows = []
    for line in data.splitlines()[-limit * 3 :]:  # a few spare lines: the first may be cut, some may be unreadable
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows[-limit:]


def request_exists(requests_path: Path, request_id: str) -> bool:
    return any(r.get("request_id") == request_id for r in read_jsonl_tail(requests_path, 2000))


def add_review(reviews_path: Path, request_id: str, verdict: str, reason: str | None, note: str) -> dict:
    line = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "request_id": request_id,
        "verdict": verdict,
        "reason": reason if verdict == "flag" else None,
        "note": " ".join(note.split())[:200],
    }
    reviews_path.parent.mkdir(parents=True, exist_ok=True)
    with _lock, reviews_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return line


def joined(requests_path: Path, reviews_path: Path, limit: int = 30) -> dict:
    """Most recent requests (newest first) with the latest review of each, plus verdict counts."""
    latest: dict[str, dict] = {}
    for r in read_jsonl_tail(reviews_path, 2000):
        latest[r["request_id"]] = r
    rows = []
    for r in reversed(read_jsonl_tail(requests_path, limit)):
        rows.append({**r, "review": latest.get(r.get("request_id"))})
    counts = {"approve": 0, "flag": 0}
    for r in latest.values():
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    return {"requests": rows, "counts": counts, "reasons": list(REASONS)}
