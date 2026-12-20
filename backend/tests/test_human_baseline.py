"""人工基线记分器的单元测试（使用 S4 ground truth 的几何，不编造评审结果）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "backend" / "tools"
TRUTH = REPO / "exp-20261029-v4" / "p1-subsample" / "S4" / "ground_truth.json"


def _scorer():
    spec = importlib.util.spec_from_file_location(
        "_score_human_baseline", TOOLS / "score_human_baseline.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_score_findings_matches_exact_and_near_lines() -> None:
    scorer = _scorer()
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    defects = truth["defects"]
    first = defects[0]
    findings = [
        {"file": first["file"], "line_start": first["line_start"], "line_end": first["line_end"]},
        {"file": "app/nowhere.py", "line_start": 1, "line_end": 2},
        {
            "file": first["file"],
            "line_start": first["line_start"] + 30,
            "line_end": first["line_start"] + 31,
        },
    ]
    strict = scorer.score_findings(findings, defects, tolerance=0)
    assert strict["hits"] == 1
    assert strict["findings_total"] == 3
    assert first["id"] not in strict["missed"]
    assert len(strict["missed"]) == len(defects) - 1


def test_evaluate_requires_findings_and_marks_blind_flag() -> None:
    scorer = _scorer()
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    result = scorer.evaluate(
        {"reviewer": "fixture", "minutes": 10, "blind": True, "findings": []},
        truth,
        reviewer="fixture",
    )
    assert result["status"] == "completed"
    assert result["by_tolerance"]["25"]["hits"] == 0
    assert result["blind"] is True
    assert any("单人" in item for item in result["limitations"])
