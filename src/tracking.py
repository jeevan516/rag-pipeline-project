"""Optional MLflow tracking over MLflow's REST API: no mlflow package, no extra dependency.

Off unless MLFLOW_TRACKING_URI is an http(s) URL that answers /health. Any error switches tracking off for the rest
of the process (printed once): the JSON files in reports/ stay the source of truth, and a calibration or evaluation
run never fails because the tracking server is down or stopped. Approach adapted from rag-lab's tracking helper.

Experiment ``northstar-rag``:
* calibration: one parent run, one child run per retrieval candidate (params chunking / mode / k / threshold,
  metrics decision accuracy, recall@k, MRR@k, hit rate, gap) and the threshold sweep as a metric series;
* final evaluation: one run per generation mode with the frozen params, every report metric, tags (sha256 of both
  label files, generation mode, model, prompt version) and the report plus a per-question CSV as artifacts.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import time
from pathlib import Path

import httpx

from .config import EVAL_DIR, REPORTS_DIR

API = "/api/2.0/mlflow"
EXPERIMENT = "northstar-rag"


def _key(k: str) -> str:
    # MLflow keys allow letters, digits, _ - . / and space: "recall@k" -> "recall_at_k".
    return re.sub(r"[^\w\-. /]", "_", str(k).replace("@", "_at_"))


def _ms() -> int:
    return int(time.time() * 1000)


class Tracker:
    def __init__(
        self, experiment: str = EXPERIMENT, uri: str | None = None, timeout: float = 20.0, transport=None
    ) -> None:
        self.uri = (os.getenv("MLFLOW_TRACKING_URI", "") if uri is None else uri).strip().rstrip("/")
        self.enabled = False
        self.exp_id: str | None = None
        self._artifact_uri: dict[str, str] = {}
        if not self.uri.startswith(("http://", "https://")):
            return
        try:
            self.client = httpx.Client(base_url=self.uri, timeout=timeout, transport=transport)
            self.client.get("/health").raise_for_status()
            self.exp_id = self._experiment(experiment)
            self.enabled = True
            print(f"mlflow: logging to experiment '{experiment}' at {self.uri}", flush=True)
        except Exception as exc:  # unreachable, stopped, or not an MLflow server
            print(f"mlflow: tracking off ({type(exc).__name__})", flush=True)

    def _post(self, path: str, body: dict) -> dict:
        r = self.client.post(API + path, json=body)
        r.raise_for_status()
        return r.json()

    def _experiment(self, name: str) -> str:
        r = self.client.get(API + "/experiments/get-by-name", params={"experiment_name": name})
        if r.status_code == 200:
            return r.json()["experiment"]["experiment_id"]
        return self._post("/experiments/create", {"name": name})["experiment_id"]

    def _safe(self, fn, *args, **kwargs):
        if not self.enabled:
            return None
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            self.enabled = False
            print(f"mlflow: tracking off after an error ({type(exc).__name__})", flush=True)
            return None

    def start_run(self, name: str, params: dict | None = None, tags: dict | None = None, parent: str | None = None):
        def go():
            all_tags = dict(tags or {})
            if parent:
                all_tags["mlflow.parentRunId"] = parent
            info = self._post(
                "/runs/create",
                {
                    "experiment_id": self.exp_id,
                    "run_name": name,
                    "start_time": _ms(),
                    "tags": [{"key": _key(k), "value": str(v)} for k, v in all_tags.items()],
                },
            )["run"]["info"]
            run_id = info["run_id"]
            self._artifact_uri[run_id] = info.get("artifact_uri", "")
            if params:
                self.log(run_id, params=params)
            return run_id

        return self._safe(go)

    def log(
        self, run_id, metrics: dict | None = None, params: dict | None = None, tags: dict | None = None, step: int = 0
    ):
        if not run_id:
            return None
        body = {
            "run_id": run_id,
            "metrics": [
                {"key": _key(k), "value": float(v), "timestamp": _ms(), "step": step}
                for k, v in (metrics or {}).items()
                if isinstance(v, int | float) and not isinstance(v, bool)
            ],
            "params": [{"key": _key(k), "value": str(v)[:6000]} for k, v in (params or {}).items()],
            "tags": [{"key": _key(k), "value": str(v)} for k, v in (tags or {}).items()],
        }
        return self._safe(self._post, "/runs/log-batch", body)

    def log_series(self, run_id, key: str, values: list[tuple[int, float]]):
        """A metric series (step, value), e.g. decision accuracy per threshold."""
        if not run_id:
            return None
        body = {
            "run_id": run_id,
            "metrics": [{"key": _key(key), "value": float(v), "timestamp": _ms(), "step": s} for s, v in values],
        }
        return self._safe(self._post, "/runs/log-batch", body)

    def log_artifact(self, run_id, name: str, content: bytes):
        uri = self._artifact_uri.get(run_id, "")
        if not run_id or not uri.startswith("mlflow-artifacts:/"):
            return None

        def go():
            dest = uri[len("mlflow-artifacts:/") :].lstrip("/")
            r = self.client.put(f"/api/2.0/mlflow-artifacts/artifacts/{dest}/{name}", content=content)
            r.raise_for_status()

        return self._safe(go)

    def end_run(self, run_id, status: str = "FINISHED"):
        if not run_id:
            return None
        return self._safe(self._post, "/runs/update", {"run_id": run_id, "status": status, "end_time": _ms()})


def _sha(name: str) -> str:
    from .evaluation import file_sha256

    return file_sha256(EVAL_DIR / f"{name}.json")


def log_calibration(record: dict, tracker: Tracker | None = None) -> int:
    """One parent run plus one child per retrieval candidate. Returns the number of runs written (0 when off)."""
    tracker = tracker or Tracker()
    if not tracker.enabled:
        return 0
    ev, cfg = record["evidence"], record["config"]
    tags = {
        "stage": "calibration",
        "calibration_sha256": record["calibration_sha256"],
        "golden_sha256": record["calibration_sha256"],
    }
    parent = tracker.start_run(
        "calibration sweep (frozen)",
        {
            "chunk_strategy": cfg["chunk"]["strategy"],
            "chunk_max_chars": cfg["chunk"]["max_chars"],
            "retrieval_mode": cfg["mode"],
            "k": cfg["k"],
            "threshold": cfg["threshold"],
            "lexical_threshold": cfg.get("lexical_threshold"),
            "embedding_model": record["embedding"]["model"],
            "embedding_revision": record["embedding"]["revision"],
            "rule": record["rule"],
        },
        tags,
    )
    tracker.log(
        parent,
        metrics={
            "decision_accuracy": ev["winner"]["best_accuracy"],
            "recall_at_k": ev["winner"]["recall@k"],
            "mrr_at_k": ev["winner"]["mrr@k"],
            "gap": ev["winner"]["gap"],
        },
    )
    tracker.log_series(
        parent,
        "decision_accuracy_by_threshold",
        [(round(t["threshold"] * 100), t["decision_accuracy"]) for t in ev["threshold_table"]],
    )
    count = 1
    for c in ev["retrieval_candidates"]:
        run = tracker.start_run(
            f"{c['strategy']} | {c['mode']} | k={c['k']}",
            {
                "chunk_strategy": c["strategy"],
                "retrieval_mode": c["mode"],
                "k": c["k"],
                "threshold": c["threshold"],
                "eligible": c["eligible"],
            },
            tags | {"candidate": "true"},
            parent=parent,
        )
        tracker.log(
            run,
            metrics={
                "decision_accuracy": c["best_accuracy"],
                "recall_at_k": c["recall@k"],
                "mrr_at_k": c["mrr@k"],
                "hit_at_k": c["hit@k"],
                "gap": c["gap"],
                "probe_mrr_at_5": c["probe_mrr@5"],
            },
        )
        tracker.end_run(run)
        count += 1
    tracker.end_run(parent)
    return count


def per_question_csv(result: dict) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "should_abstain",
            "status",
            "correct_decision",
            "expected_sources",
            "cited",
            "top_score",
            "relevance",
            "recall",
            "rr",
        ]
    )
    for r in result["rows"]:
        writer.writerow(
            [
                r["id"],
                r["should_abstain"],
                r["status"],
                r["correct_decision"],
                ";".join(r["expected_sources"]),
                ";".join(r["cited"]),
                r["gate_top_score"],
                r.get("relevance", ""),
                r.get("recall", ""),
                r.get("rr", ""),
            ]
        )
    return buffer.getvalue().encode("utf-8")


def log_evaluation(
    result: dict, mode: str, tracker: Tracker | None = None, directory: Path = REPORTS_DIR
) -> str | None:
    tracker = tracker or Tracker()
    if not tracker.enabled:
        return None
    from .generation import PROMPT_VERSION

    decision = json.loads((directory / "decision.json").read_text(encoding="utf-8"))
    cfg = decision["config"]
    first = next((r for r in result["rows"] if r.get("model") not in (None, "none")), result["rows"][0])
    run = tracker.start_run(
        f"final evaluation ({mode})",
        {
            "chunk_strategy": cfg["chunk"]["strategy"],
            "chunk_max_chars": cfg["chunk"]["max_chars"],
            "retrieval_mode": cfg["mode"],
            "k": cfg["k"],
            "threshold": cfg["threshold"],
            "lexical_threshold": cfg.get("lexical_threshold"),
            "extractive_max_sentences": cfg["extractive"]["max_sentences"],
            "extractive_min_ratio": cfg["extractive"]["min_ratio"],
            "embedding_model": decision["embedding"]["model"],
        },
        {
            "stage": "final-evaluation",
            "generation_mode": mode,
            "model": first.get("model", "none"),
            "prompt_version": PROMPT_VERSION,
            "golden_sha256": _sha("questions"),
            "questions_sha256": _sha("questions"),
            "calibration_sha256": decision["calibration_sha256"],
        },
    )
    metrics = {k: v for k, v in result["metrics"].items() if isinstance(v, int | float) and k != "n"}
    tracker.log(run, metrics=metrics)
    report = directory / "evaluation_report.md"
    if report.exists():
        tracker.log_artifact(run, "evaluation_report.md", report.read_bytes())
    tracker.log_artifact(run, "per_question.csv", per_question_csv(result))
    tracker.end_run(run)
    return run


def log_all_stored(directory: Path = REPORTS_DIR, only: str | None = None) -> dict:
    """Log the stored calibration record and evaluation results (used by `python -m src track`).

    ``only`` limits it to ``calibration``, ``extractive`` or ``live`` so a run is not logged twice."""
    tracker = Tracker()
    out: dict = {"enabled": tracker.enabled, "calibration_runs": 0, "evaluation_runs": []}
    if not tracker.enabled:
        return out
    if only in (None, "calibration"):
        record = json.loads((directory / "decision.json").read_text(encoding="utf-8"))
        out["calibration_runs"] = log_calibration(record, tracker)
    for mode, name in (("extractive", "eval_extractive.json"), ("live", "eval_live.json")):
        path = directory / name
        if path.exists() and only in (None, mode):
            out["evaluation_runs"].append(
                log_evaluation(json.loads(path.read_text(encoding="utf-8")), mode, tracker, directory)
            )
    return out
