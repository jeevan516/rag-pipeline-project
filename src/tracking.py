"""Optional experiment tracking. A no-op unless MLFLOW_TRACKING_URI is set and the server answers.

The real logging (experiment "northstar-rag", one run per calibration candidate, the frozen final evaluation) is
added in its own pull request; this stub keeps the calibrate command stable until then.
"""

from __future__ import annotations


def log_calibration(record: dict) -> None:
    return None


def log_evaluation(result: dict, mode: str) -> None:
    return None
