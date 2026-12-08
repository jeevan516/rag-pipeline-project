"""The supplied corpus and labels must stay byte-for-byte unchanged.

The brief forbids editing labels to improve metrics. Disagreements belong in the evaluation report.
If a file legitimately changes, update its hash here in the same pull request and say why.
"""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _normalised(path: Path) -> bytes:
    """Line endings differ between Windows checkouts and Linux CI; compare LF-normalised bytes."""
    return path.read_bytes().replace(bytes([13, 10]), bytes([10]))


EXPECTED = {
    "data/evaluation/calibration.json": "d7fae5b169f3bb1b10ac42952e9fe6832f0ed542d91aa3049b63685e3cf87366",
    "data/evaluation/questions.json": "6804651ab03693043ba5d000e1ae21d778c8d9994db9930d0fecbd4fb2b56770",
    "data/knowledge_base/account-mfa.md": "54eb40b62cc72c0f48cef7897f72811d2e48e5a2d84eb9b9c4ab2cad3fa626a4",
    "data/knowledge_base/account-password.md": "45ff464b08dc35452c9538eae32ba7a060d4ed5d87c7649c9d3c96d238e17d55",
    "data/knowledge_base/billing-refunds.md": "5b325cb0dc6dcc53113b96ecf587e3427713d95734cd0e0124013248a5250c4a",
    "data/knowledge_base/invoice-corrections.md": "ef606bb61bcec454bda8fb2888e0d57c44198990a5af2b2d584d89c6d68afb3b",
    "data/knowledge_base/privacy-data.md": "14b1eb2eee46c066f702d51ad4d3cd16901b4696643c6ca614eb73043ca2f0e7",
    "data/knowledge_base/programme-attendance.md": "c67b891935cefe6f642a90ab50cf8c898d6ca306ce3cdc50ff6e0274f722c7b5",
    "data/knowledge_base/programme-extensions.md": "6231d952909b626fdc577038868745ada300263baeb3af52f4fc1f7d6d20c27d",
    "data/knowledge_base/retrieved-content-safety.md": "e089c2dfa5397b4d75a35533dbd740175c749f981ee22ab0c6e689cfe6d5ea96",
    "data/knowledge_base/technical-api-limits.md": "7f21eb6fde4e6f6004abf867f601bcc0ac5dfdcf5eff15a854f4479830e38eb3",
    "data/knowledge_base/technical-incidents.md": "b5c541eb9a044c783964551da76b0daa1e6bf627eb9d8a51f51b1ca4030481af",
}


def test_supplied_files_are_unchanged():
    for rel, digest in EXPECTED.items():
        assert hashlib.sha256(_normalised(ROOT / rel)).hexdigest() == digest, rel


def test_no_extra_files_in_data():
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "data").rglob("*") if p.is_file()}
    assert actual == set(EXPECTED)


def test_question_sets_are_well_formed():
    for name, expected_len in (("calibration", 6), ("questions", 16)):
        cases = json.loads((ROOT / "data" / "evaluation" / f"{name}.json").read_text(encoding="utf-8"))
        assert len(cases) == expected_len
        for case in cases:
            assert set(case) == {"id", "question", "expected_sources", "required_terms", "should_abstain"}
            assert bool(case["expected_sources"]) != case["should_abstain"]
