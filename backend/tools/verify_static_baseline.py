"""静态分析基线（ruff）：在同一批 E1 切片上给出并排数字（¥0）。

对 `exp-20261029-v4/p1-subsample/{S1,S2,S3,S4,S6}/repo` 运行 ruff 的
`F,E9,B` 规则集，把每条诊断视为一条「缺陷断言」，再用与 `score.py` 相同的
口径（同文件 + 行距 ≤ 容差、一对一贪心）对 `ground_truth.json` 打分。

这一步不证明 Parallax 更好：ruff 是 linter，不做跨文件语义理解，很多植入缺陷
本来就不在它的规则内。它只是补上「同一数据集上的静态分析并排数字」。

用法：
    .venv\\Scripts\\python.exe tools\\verify_static_baseline.py
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "exp-20261029-v4"
SLICES = ("S1", "S2", "S3", "S4", "S6")
TOLERANCES = (25, 5, 0)
RULE_SELECT = "F,E9,B"
DEFAULT_RUFF = REPO / "backend" / ".venv" / "Scripts" / "ruff.exe"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "static-analysis-baseline.json"


def _load_score_module():
    path = EXP / "tools" / "score.py"
    spec = importlib.util.spec_from_file_location("_parallax_exp_score", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ruff_version(ruff: Path) -> str:
    result = subprocess.run(
        [str(ruff), "--version"], capture_output=True, text=True, check=False, timeout=30
    )
    return (result.stdout or result.stderr).strip() or "unknown"


def _run_ruff(ruff: Path, repo: Path) -> list[dict[str, Any]]:
    result = subprocess.run(
        [
            str(ruff),
            "check",
            "--output-format",
            "json",
            "--no-cache",
            "--select",
            RULE_SELECT,
            str(repo),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    raw = (result.stdout or "").strip()
    if not raw:
        # ruff 无诊断时输出空串；非 0 且非空 stderr 才是工具失败
        if result.returncode not in (0,) and (result.stderr or "").strip():
            raise RuntimeError(f"ruff failed on {repo}: {result.stderr[:500]}")
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"ruff 输出不是 JSON（{repo}）: {exc}; head={raw[:200]!r}") from exc
    return data if isinstance(data, list) else []


def _to_claim(diagnostic: dict[str, Any], repo: Path, index: int) -> dict[str, Any] | None:
    filename = diagnostic.get("filename")
    start = (diagnostic.get("location") or {}).get("row")
    end = (diagnostic.get("end_location") or {}).get("row") or start
    if not filename or not isinstance(start, int):
        return None
    path = Path(filename)
    try:
        rel = path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return None
    return {
        "claim_id": f"ruff-{index}",
        "locator": f"{rel}:{start}-{end}",
        "line_start": start,
        "line_end": end if isinstance(end, int) and end >= start else start,
        "stance": "defect",
        "polarity": 1,
        "file": rel,
        "line": start,
        "code": diagnostic.get("code") or "",
        "message": diagnostic.get("message") or "",
    }


def analyse(ruff: Path) -> dict[str, Any]:
    score_module = _load_score_module()
    slices: list[dict[str, Any]] = []
    all_codes: Counter[str] = Counter()
    totals = Counter()
    for slice_id in SLICES:
        repo = EXP / "p1-subsample" / slice_id / "repo"
        truth_path = EXP / "p1-subsample" / slice_id / "ground_truth.json"
        if not repo.is_dir() or not truth_path.is_file():
            raise FileNotFoundError(f"缺少切片 {slice_id}: {repo} / {truth_path}")
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        defects = truth.get("defects", [])
        diagnostics = _run_ruff(ruff, repo)
        claims = []
        codes: Counter[str] = Counter()
        for index, diagnostic in enumerate(diagnostics):
            claim = _to_claim(diagnostic, repo, index)
            if claim is None:
                continue
            claims.append(claim)
            codes[claim["code"]] += 1
            all_codes[claim["code"]] += 1
        by_tolerance = {
            str(tol): score_module.score(claims, defects, tolerance=tol) for tol in TOLERANCES
        }
        entry = {
            "slice": slice_id,
            "defects_total": len(defects),
            "ruff_diagnostics": len(diagnostics),
            "claims_scored": len(claims),
            "hits": {tol: by_tolerance[str(tol)]["hits"] for tol in TOLERANCES},
            "recall": {tol: round(by_tolerance[str(tol)]["recall"], 4) for tol in TOLERANCES},
            "missed": {tol: by_tolerance[str(tol)]["missed"] for tol in TOLERANCES},
            "rule_counts": dict(sorted(codes.items())),
        }
        slices.append(entry)
        totals["defects_total"] += len(defects)
        totals["ruff_diagnostics"] += len(diagnostics)
        totals["claims_scored"] += len(claims)
        for tol in TOLERANCES:
            totals[f"hits_tol{tol}"] += by_tolerance[str(tol)]["hits"]

    aggregate = {
        "slices": len(slices),
        "defects_total": totals["defects_total"],
        "ruff_diagnostics": totals["ruff_diagnostics"],
        "claims_scored": totals["claims_scored"],
        "hits": {tol: totals[f"hits_tol{tol}"] for tol in TOLERANCES},
        "recall": {
            tol: round(totals[f"hits_tol{tol}"] / totals["defects_total"], 4)
            if totals["defects_total"]
            else 0.0
            for tol in TOLERANCES
        },
    }
    return {
        "experiment": "static-analysis-baseline",
        "date": "2026-12-20",
        "tool": {"name": "ruff", "version": _ruff_version(ruff), "select": RULE_SELECT},
        "corpus": [f"exp-20261029-v4/p1-subsample/{slice_id}/repo" for slice_id in SLICES],
        "method": (
            "在 E1 的五个切片仓库上运行 ruff check --select F,E9,B，把每条诊断转成"
            "缺陷断言（文件+起止行），用 exp-20261029-v4/tools/score.py 同一口径在容差 "
            "25/5/0 下对 ground_truth.json 打分。"
        ),
        "tolerances": list(TOLERANCES),
        "aggregate": aggregate,
        "per_slice": slices,
        "rule_counts": dict(sorted(all_codes.items())),
        "limitations": [
            "ruff 是通用 linter（F/E9/B 规则），不做跨文件/跨函数语义推理，也不针对这组植入缺陷；"
            "低命中说明的是工具类别差异，不能据此宣称 Parallax 优于静态分析或优于其他工业分析器。",
            "只覆盖 Python 合成切片的召回口径；没有测 ruff 的精确率/误报成本，也没有与 Semgrep/CodeQL 等比较。",
            "与 Parallax 历史运行同一切片与 ground truth，但运行轮次/模型输出不同，不是同一次模型调用下的配对实验。",
            "容差 25 行是宽松上界，0 行是严格下界；模板化缺陷与合成语料限制了外部效度。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ruff", type=Path, default=DEFAULT_RUFF)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if not args.ruff.is_file():
        raise SystemExit(f"ruff 不存在: {args.ruff}")
    try:
        payload = analyse(args.ruff)
    except FileNotFoundError as exc:
        raise SystemExit(
            f"缺少本地切片源码：{exc}\n"
            "这些第三方切片 repo/ 被 .gitignore 排除，不在全新克隆中；"
            "请先按 exp-20261029-v4/build_slices.py 的说明恢复切片，或从实验归档获取后再运行。"
        ) from exc
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    agg = payload["aggregate"]
    print(
        f"ruff={payload['tool']['version']} slices={agg['slices']} "
        f"diagnostics={agg['ruff_diagnostics']} hits@25={agg['hits'][25]}/{agg['defects_total']} "
        f"hits@5={agg['hits'][5]} hits@0={agg['hits'][0]}"
    )
    for row in payload["per_slice"]:
        print(
            f"  {row['slice']}: {row['hits']}/{row['defects_total']} diag={row['ruff_diagnostics']}"
        )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
