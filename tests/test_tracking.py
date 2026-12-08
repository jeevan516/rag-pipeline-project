import json

import httpx

from src import tracking


def _mock(calls, fail_health=False):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        path = request.url.path
        if path == "/health":
            return httpx.Response(500 if fail_health else 200, text="OK")
        if path.endswith("/experiments/get-by-name"):
            return httpx.Response(200, json={"experiment": {"experiment_id": "7"}})
        if path.endswith("/runs/create"):
            return httpx.Response(
                200,
                json={"run": {"info": {"run_id": f"r{len(calls)}", "artifact_uri": "mlflow-artifacts:/7/x/artifacts"}}},
            )
        return httpx.Response(200, json={})

    return httpx.MockTransport(handler)


def test_off_without_a_uri_and_never_touches_the_network(monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    t = tracking.Tracker()
    assert not t.enabled and t.start_run("x") is None and t.log("r", {"a": 1}) is None
    assert tracking.log_calibration({}, t) == 0 and tracking.log_evaluation({}, "extractive", t) is None


def test_unreachable_server_is_a_silent_noop():
    t = tracking.Tracker(uri="http://127.0.0.1:9", timeout=0.5)
    assert not t.enabled and t.start_run("x") is None


def test_unhealthy_server_is_off():
    assert not tracking.Tracker(uri="http://mlflow.test", transport=_mock([], fail_health=True)).enabled


def test_metric_keys_are_made_valid():
    assert tracking._key("recall@k") == "recall_at_k" and tracking._key("a b/c.d") == "a b/c.d"


def test_calibration_logs_a_parent_and_one_child_per_candidate():
    record = json.loads((tracking.REPORTS_DIR / "decision.json").read_text(encoding="utf-8"))
    calls: list = []
    t = tracking.Tracker(uri="http://mlflow.test", transport=_mock(calls))
    n = tracking.log_calibration(record, t)
    assert n == 1 + len(record["evidence"]["retrieval_candidates"])
    assert sum(1 for m, p in calls if p.endswith("/runs/create")) == n


def test_evaluation_logs_params_tags_metrics_and_artifacts():
    result = json.loads((tracking.REPORTS_DIR / "eval_extractive.json").read_text(encoding="utf-8"))
    calls: list = []
    t = tracking.Tracker(uri="http://mlflow.test", transport=_mock(calls))
    assert tracking.log_evaluation(result, "extractive", t)
    paths = [p for _, p in calls]
    assert "/api/2.0/mlflow/runs/log-batch" in paths and any("per_question.csv" in p for p in paths)
    assert any("evaluation_report.md" in p for p in paths)


def test_a_server_error_mid_run_switches_tracking_off():
    def handler(request):
        if request.url.path.endswith("/log-batch"):
            return httpx.Response(500)
        return (
            _mock([])(request)
            if False
            else httpx.Response(
                200, json={"experiment": {"experiment_id": "1"}, "run": {"info": {"run_id": "r", "artifact_uri": ""}}}
            )
        )

    t = tracking.Tracker(uri="http://mlflow.test", transport=httpx.MockTransport(handler))
    run = t.start_run("x", {"a": 1})
    assert run == "r" or run is None
    t.log("r", {"m": 1.0})
    assert not t.enabled


def test_per_question_csv_has_one_row_per_case():
    result = json.loads((tracking.REPORTS_DIR / "eval_extractive.json").read_text(encoding="utf-8"))
    lines = tracking.per_question_csv(result).decode().strip().splitlines()
    assert len(lines) == 1 + len(result["rows"])
