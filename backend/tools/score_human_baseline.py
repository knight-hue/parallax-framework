"""人工基线记分器：把外部盲审者的发现 JSON 与 S4 ground truth 按同一口径比对（¥0）。

评审协议见 `docs/人工基线评审协议.md`。本工具不调用模型、不读取仓库外的数据，
输入是评审者填写的 findings JSON，输出写到 `eval/java-platform/human-baseline.json`。

用法：
    .venv\\Scripts\\python.exe tools\\score_human_baseline.py --findings ..\\human-review.json
    .venv\\Scripts\\python.exe tools\\score_human_baseline.py --mark-pending
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DEFAULT_TRUTH = REPO / "exp-20261029-v4" / "p1-subsample" / "S4" / "ground_truth.json"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "human-baseline.json"
TOLERANCES = (25, 5, 0)


def _distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    if a[1] < b[0]:
        return b[0] - a[1]
    if b[1] < a[0]:
        return a[0] - b[1]
    return 0


def score_findings(
    findings: list[dict[str, Any]],
    defects: list[dict[str, Any]],
    *,
    tolerance: int = 25,
) -> dict[str, Any]:
    """同文件 + 行距 <= tolerance，一对一贪心；口径与 score.py 一致。"""
    usable: list[dict[str, Any]] = []
    for index, item in enumerate(findings):
        file = str(item.get("file") or "").replace("\\", "/")
        start = item.get("line_start")
        end = item.get("line_end", start)
        if not file or not isinstance(start, int) or start < 1:
            continue
        if not isinstance(end, int) or end < start:
            end = start
        usable.append({"index": index, "file": file, "lines": (start, end)})

    pairs: list[tuple[int, int, int]] = []
    for di, defect in enumerate(defects):
        defect_lines = (int(defect["line_start"]), int(defect["line_end"]))
        for ci, finding in enumerate(usable):
            if finding["file"] != str(defect["file"]).replace("\\", "/"):
                continue
            gap = _distance(finding["lines"], defect_lines)
            if gap <= tolerance:
                pairs.append((gap, di, ci))
    pairs.sort()
    hit_defects: dict[int, int] = {}
    used_findings: set[int] = set()
    for _gap, di, ci in pairs:
        if di in hit_defects or ci in used_findings:
            continue
        hit_defects[di] = ci
        used_findings.add(ci)
    missed = [defects[di]["id"] for di in range(len(defects)) if di not in hit_defects]
    return {
        "tolerance_lines": tolerance,
        "findings_total": len(findings),
        "findings_scored": len(usable),
        "hits": len(hit_defects),
        "defects_total": len(defects),
        "recall": round(len(hit_defects) / len(defects), 4) if defects else 0.0,
        "unmatched_findings": len(usable) - len(used_findings),
        "missed": missed,
    }


def evaluate(
    payload: dict[str, Any],
    truth: dict[str, Any],
    *,
    reviewer: str | None = None,
    minutes: float | None = None,
) -> dict[str, Any]:
    findings = payload.get("findings")
    if not isinstance(findings, list):
        raise ValueError("findings JSON 必须包含 findings 列表")
    by_tolerance = {
        str(tol): score_findings(findings, truth.get("defects", []), tolerance=tol)
        for tol in TOLERANCES
    }
    blind = bool(payload.get("blind", False))
    used_tools = payload.get("used_tools") or []
    return {
        "experiment": "human-baseline",
        "date": "2026-12-20",
        "status": "completed",
        "reviewer": reviewer or payload.get("reviewer") or "anonymous",
        "reviewer_minutes": minutes if minutes is not None else payload.get("minutes"),
        "blind": blind,
        "used_tools": used_tools,
        "slice": "S4",
        "ground_truth": "exp-20261029-v4/p1-subsample/S4/ground_truth.json",
        "tolerances": list(TOLERANCES),
        "by_tolerance": by_tolerance,
        "limitations": [
            "单人评审（n=1）；无第二人复核或分歧裁定。",
            "盲审约束来自评审协议与评审者自报；未做过程錄屏/隔离环境验证。",
            "只覆盖 S4 一个合成切片（12 个植入缺陷），不能外推到真实仓库或总体质量。",
            "记分口径与 score.py 相同：文件+行距容差 25/5/0，一对一贪心；容差 25 为宽松上界。",
            "未计算精确率/误报成本：评审者报告的其他问题未被逐条判定。",
        ],
    }


def _mark_pending(out: Path) -> None:
    payload = {
        "experiment": "human-baseline",
        "date": "2026-12-20",
        "status": "pending",
        "slice": "S4",
        "reason": "等待外部盲审者完成 30–45 分钟评审并交回 findings JSON；未完成前不报告任何数字。",
        "protocol": "docs/人工基线评审协议.md",
        "ground_truth": "exp-20261029-v4/p1-subsample/S4/ground_truth.json",
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote pending {out}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--findings", type=Path, default=None)
    parser.add_argument("--ground-truth", type=Path, default=DEFAULT_TRUTH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--reviewer", default=None)
    parser.add_argument("--minutes", type=float, default=None)
    parser.add_argument("--mark-pending", action="store_true")
    args = parser.parse_args()

    if args.mark_pending:
        _mark_pending(args.out)
        return 0
    if args.findings is None:
        parser.error("需要 --findings（或 --mark-pending）")
    findings_payload = json.loads(args.findings.read_text(encoding="utf-8"))
    truth = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    result = evaluate(findings_payload, truth, reviewer=args.reviewer, minutes=args.minutes)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for tol in TOLERANCES:
        entry = result["by_tolerance"][str(tol)]
        print(
            f"tolerance={tol:>2} recall={entry['hits']}/{entry['defects_total']} "
            f"({entry['recall']:.1%}) unmatched={entry['unmatched_findings']}"
        )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
