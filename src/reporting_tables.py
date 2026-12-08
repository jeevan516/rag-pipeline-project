"""Read the 'Symptom, reason, fix' table out of the evaluation report so the UI shows the same text."""

from __future__ import annotations

from pathlib import Path


def parse_symptoms(report: Path) -> list[dict]:
    if not report.exists():
        return []
    rows, inside = [], False
    for line in report.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line.strip().lower().startswith("## symptom")
            continue
        if inside and line.startswith("|"):
            cells = [c.strip().replace("`", "") for c in line.strip().strip("|").split("|")]
            if len(cells) == 3 and not set(cells[0]) <= set("-: ") and cells[0] != "Symptom":
                rows.append({"symptom": cells[0], "reason": cells[1], "fix": cells[2]})
    return rows
