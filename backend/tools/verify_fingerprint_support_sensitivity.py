"""指纹行号桶大小与支持数阈值的离线敏感性（¥0，不调用模型）。

已有 `exp-20261029-v4/**` 的 `metrics.json` + `*.claims.json` 是模型原始产出；
行号桶（默认 20）只决定指纹 `路径#缺陷类@桶`，支持数阈值（默认 2）只决定
高置信状态。二者都是后处理，所以可以在已落盘 claims 上精确重算：

    桶大小: 5 / 10 / 20 / 40 / 80（支持数固定 2）
    支持数: 1 / 2 / 3 / 4（桶大小固定 20）

每条运行同时报高置信召回（容差 25 行与 0 行）和全体断言召回（应随参数不变，
作为自检）；另报独立指纹数、交叉验证组、争议组、高置信 claim 数。

用法：
    .venv\\Scripts\\python.exe tools\\verify_fingerprint_support_sensitivity.py
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any

from parallax.eval.sensitivity import (
    DEFAULT_LINE_BUCKET,
    DEFAULT_SUPPORT_THRESHOLD,
    DEFAULT_TOLERANCE_LINES,
    aggregate_groups,
    refingerprint_claims,
    summarise_setting,
)

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "exp-20261029-v4"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "sensitivity-fingerprint-support.json"
PHASES = (
    "p4-chat",
    "p5-e3",
    "p5-e3b",
    "p6-single",
    "p6-single-context",
    "p7-hard",
    "p8-fair",
    "p10-var",
    "p11-e2",
)
BUCKETS = (5, 10, 20, 40, 80)
SUPPORTS = (1, 2, 3, 4)
TOLERANCES = (DEFAULT_TOLERANCE_LINES, 0)


def _load_score_module():
    path = EXP / "tools" / "score.py"
    spec = importlib.util.spec_from_file_location("_parallax_exp_score", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_ground_truth() -> dict[str, dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    for pattern in ("p1-subsample/*/ground_truth.json", "p0-slices/*/ground_truth.json"):
        for path in sorted(EXP.glob(pattern)):
            doc = json.loads(path.read_text(encoding="utf-8"))
            task_id = doc.get("task_id")
            if task_id:
                mapping.setdefault(str(task_id), doc)
    return mapping


def _discover_runs(
    ground_truth: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    runs: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    for phase in PHASES:
        phase_dir = EXP / phase
        if not phase_dir.is_dir():
            skipped["missing_phase"] += 1
            continue
        for metrics_path in sorted(phase_dir.rglob("metrics.json")):
            directory = metrics_path.parent
            try:
                metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                skipped["bad_metrics"] += 1
                continue
            claim_files = sorted(directory.glob("*.claims.json"))
            for arm_entry in metrics.get("arms", []):
                task_id = arm_entry.get("task_id")
                arm = arm_entry.get("arm")
                if not task_id or not arm:
                    skipped["missing_arm"] += 1
                    continue
                truth = ground_truth.get(str(task_id))
                if truth is None:
                    skipped["no_ground_truth"] += 1
                    continue
                matches = [
                    path for path in claim_files if path.name.startswith(f"{task_id}__{arm}")
                ]
                if not matches:
                    skipped["no_claims_file"] += 1
                    continue
                claims = json.loads(matches[0].read_text(encoding="utf-8"))
                if isinstance(claims, dict):
                    claims = claims.get("claims", [])
                if not claims:
                    skipped["empty_claims"] += 1
                    continue
                rel = metrics_path.parent.relative_to(EXP).as_posix()
                runs.append(
                    {
                        "run": rel,
                        "task_id": task_id,
                        "arm": arm,
                        "claims_path": matches[0].relative_to(REPO).as_posix(),
                        "claims": claims,
                        "defects": truth.get("defects", []),
                    }
                )
    return runs, dict(skipped)


def _score_setting(
    runs: list[dict[str, Any]],
    *,
    line_bucket: int,
    support_threshold: int,
    score_module: Any,
) -> dict[str, Any]:
    per_run: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    for run in runs:
        claims = refingerprint_claims(run["claims"], line_bucket=line_bucket)
        defects = run["defects"]
        summary = summarise_setting(
            claims, defects, support_threshold=support_threshold, tolerances=TOLERANCES
        )
        groups = aggregate_groups(claims, support_threshold=support_threshold)
        high_fps = {g.fingerprint for g in groups if g.status.value == "high_confidence"}
        high_assertions = [
            c for c in claims if c.get("stance") == "defect" and c.get("fingerprint") in high_fps
        ]
        all_assertions = [c for c in claims if c.get("stance") == "defect"]
        assertion_scores = {
            str(tol): score_module.score(all_assertions, defects, tolerance=tol)
            for tol in TOLERANCES
        }
        high_scores = {
            str(tol): score_module.score(high_assertions, defects, tolerance=tol)
            for tol in TOLERANCES
        }
        entry = {
            "run": run["run"],
            "task_id": run["task_id"],
            "arm": run["arm"],
            "claims_total": len(claims),
            "assertions": len(all_assertions),
            "groups": summary["groups"],
            "cross_validated_groups": summary["cross_validated_groups"],
            "disputed_groups": summary["disputed_groups"],
            "high_confidence_groups": summary["high_confidence_groups"],
            "high_confidence_claims": summary["high_confidence_claims"],
            "high_confidence_hits": {str(tol): high_scores[str(tol)]["hits"] for tol in TOLERANCES},
            "assertion_hits": {str(tol): assertion_scores[str(tol)]["hits"] for tol in TOLERANCES},
            "defects_total": len(defects),
        }
        per_run.append(entry)
        totals["runs"] += 1
        totals["defects_total"] += len(defects)
        totals["claims_total"] += len(claims)
        totals["assertions"] += len(all_assertions)
        totals["groups"] += summary["groups"]
        totals["cross_validated_groups"] += summary["cross_validated_groups"]
        totals["disputed_groups"] += summary["disputed_groups"]
        totals["high_confidence_groups"] += summary["high_confidence_groups"]
        totals["high_confidence_claims"] += summary["high_confidence_claims"]
        for tol in TOLERANCES:
            totals[f"high_confidence_hits_tol{tol}"] += high_scores[str(tol)]["hits"]
            totals[f"assertion_hits_tol{tol}"] += assertion_scores[str(tol)]["hits"]

    aggregate = {"runs": totals["runs"], "defects_total": totals["defects_total"]}
    for key in (
        "claims_total",
        "assertions",
        "groups",
        "cross_validated_groups",
        "disputed_groups",
        "high_confidence_groups",
        "high_confidence_claims",
    ):
        aggregate[key] = totals[key]
    for tol in TOLERANCES:
        hc_hits = totals[f"high_confidence_hits_tol{tol}"]
        all_hits = totals[f"assertion_hits_tol{tol}"]
        aggregate[f"high_confidence_hits_tol{tol}"] = hc_hits
        aggregate[f"high_confidence_recall_tol{tol}"] = (
            round(hc_hits / totals["defects_total"], 4) if totals["defects_total"] else 0.0
        )
        aggregate[f"assertion_hits_tol{tol}"] = all_hits
        aggregate[f"assertion_recall_tol{tol}"] = (
            round(all_hits / totals["defects_total"], 4) if totals["defects_total"] else 0.0
        )
    return {
        "line_bucket": line_bucket,
        "support_threshold": support_threshold,
        "aggregate": aggregate,
        "per_run": per_run,
    }


def analyse() -> dict[str, Any]:
    ground_truth = _load_ground_truth()
    runs, skipped = _discover_runs(ground_truth)
    if not runs:
        raise RuntimeError("没有找到可重算的 claims 运行")
    score_module = _load_score_module()

    bucket_sweep = [
        _score_setting(
            runs,
            line_bucket=bucket,
            support_threshold=DEFAULT_SUPPORT_THRESHOLD,
            score_module=score_module,
        )
        for bucket in BUCKETS
    ]
    support_sweep = [
        _score_setting(
            runs,
            line_bucket=DEFAULT_LINE_BUCKET,
            support_threshold=support,
            score_module=score_module,
        )
        for support in SUPPORTS
    ]
    return {
        "experiment": "fingerprint-support-sensitivity",
        "date": "2026-12-20",
        "scope": {
            "phases": list(PHASES),
            "runs": len(runs),
            "tasks": dict(Counter(run["task_id"] for run in runs)),
            "skipped": skipped,
            "claims_total": sum(len(run["claims"]) for run in runs),
        },
        "method": (
            "在已落盘的 claims.json 上重算指纹（路径#缺陷类@桶）并按 Aggregator 规则重新聚合；"
            "高置信召回只统计 HIGH_CONFIDENCE 组的断言 claim，匹配口径与 "
            "exp-20261029-v4/tools/score.py 相同（文件+行距 ≤ 容差，一对一贪心）；"
            "全体断言召回作为不随参数变化的自检。"
        ),
        "defaults": {
            "line_bucket": DEFAULT_LINE_BUCKET,
            "support_threshold": DEFAULT_SUPPORT_THRESHOLD,
            "tolerance_lines": DEFAULT_TOLERANCE_LINES,
            "tolerances": list(TOLERANCES),
        },
        "bucket_sweep": bucket_sweep,
        "support_sweep": support_sweep,
        "limitations": [
            "这是对已落盘 claims 的后处理重算：行号桶/阈值不会改变模型输出，也不重跑补检轮次或重新分区，"
            "因此不覆盖“换桶会改变覆盖率矩阵与补检路径”的运行时效应。",
            "输入运行来自多个阶段与切片（含不同模型/预算/臂），各 run 的 defects_total 不同，"
            "aggregate 是混合汇总，仅看趋势，不可当作统一基准的效应量。",
            "容差 25 行是宽松上界，容差 0 行是严格下界；两列同时报告以避免单口径误导。",
            "高置信 claim 数不是精确率；未匹配 claim 中包含真实但未标注的问题与误报。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    payload = analyse()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"runs={payload['scope']['runs']} claims={payload['scope']['claims_total']} "
        f"tasks={payload['scope']['tasks']} skipped={payload['scope']['skipped']}"
    )
    print("bucket sweep (support=2):")
    for row in payload["bucket_sweep"]:
        agg = row["aggregate"]
        print(
            f"  bucket={row['line_bucket']:>2}  groups={agg['groups']:>4} "
            f"high_conf={agg['high_confidence_groups']:>3} "
            f"hc_recall@25={agg['high_confidence_recall_tol25']:.3f} "
            f"@0={agg['high_confidence_recall_tol0']:.3f} "
            f"all_assert@25={agg['assertion_recall_tol25']:.3f}"
        )
    print("support sweep (bucket=20):")
    for row in payload["support_sweep"]:
        agg = row["aggregate"]
        print(
            f"  support={row['support_threshold']:>2} groups={agg['groups']:>4} "
            f"high_conf={agg['high_confidence_groups']:>3} "
            f"hc_recall@25={agg['high_confidence_recall_tol25']:.3f} "
            f"@0={agg['high_confidence_recall_tol0']:.3f} "
            f"all_assert@25={agg['assertion_recall_tol25']:.3f}"
        )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
