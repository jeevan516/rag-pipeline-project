import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_demo  # noqa: E402


def test_demo_build_is_relative_and_flagged(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "snapshot.json").write_text(json.dumps({"taken_at": "2026-12-16 10:00 UTC", "questions": 1}))
    out = tmp_path / "dist"
    build_demo.build(data, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'href="/' not in html and 'src="/' not in html  # works under any sub-path
    assert "demo-config.js" in html and "Demo" in html and "jeevan-Dutta" in html
    assert "window.NS_DEMO" in (out / "demo-config.js").read_text()
    assert (out / "data" / "snapshot.json").exists() and (out / "js" / "api.js").exists()


def test_normal_web_has_no_demo_flag():
    web = Path(__file__).resolve().parents[1] / "web"
    assert "NS_DEMO =" not in (web / "index.html").read_text(encoding="utf-8")
