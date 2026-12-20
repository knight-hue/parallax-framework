"""从历史实验产物构建成本-质量前沿（¥0，离线重算）。

扫描 `exp-20261029-v4/**/metrics.json`，只保留有 ground truth、丢批为 0、
无失败/无 Reader 失败的合格臂，提取：
    - 召回（hits/planted）
    - 调用数、输入/输出 token
    - 输出 token 成本估算（台账口径：completion_tokens / 1000 × ¥0.16）

输出所有合格点与非支配前沿（最大化 recall，最小化输出 token 成本）。
这**不是**受控预算扫描：历史运行来自不同阶段、切片、模型/批大小，只作背景
前沿；受控预算扫描在 Phase 3 可选项中另做（若预算允许）。

用法：
    .venv\\Scripts\\python.exe tools\\build_cost_quality_frontier.py
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "exp-20261029-v4"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "cost-quality-frontier.json"
#: 台账（exp-20261029-v4/LEDGER.md）记录的实际账单反推基准：≈¥0.16 / 1k 输出 token。
CNY_PER_1K_OUTPUT_TOKENS = 0.16


def _iter_metrics() -> list[Path]:
    return sorted(set(EXP.glob("p*/**/metrics.json")) | set(EXP.glob("p*/metrics.json")))


def _qualified(entry: dict[str, Any]) -> tuple[bool, str]:
    if not entry.get("planted"):
        return False, "no_ground_truth"
    if entry.get("errors"):
        return False, "errors"
    if entry.get("llm_failures"):
        return False, "llm_failures"
    if entry.get("readers_failed"):
        return False, "readers_failed"
    if entry.get("dropped_chunks") not in (0, None):
        return False, "dropped_chunks"
    if entry.get("llm_calls") in (None, 0):
        return False, "no_llm_calls"
    return True, ""


def _is_dominated(point: dict[str, Any], others: list[dict[str, Any]]) -> bool:
    """存在其他点同时 recall >= 且 completion_tokens <=（且至少一项严格）则被支配。"""
    for other in others:
        if other is point:
            continue
        no_worse = (
            other["recall"] >= point["recall"]
            and other["completion_tokens"] <= point["completion_tokens"]
        )
        strictly_better = (
            other["recall"] > point["recall"]
            or other["completion_tokens"] < point["completion_tokens"]
        )
        if no_worse and strictly_better:
            return True
    return False


def build() -> dict[str, Any]:
    points: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    for metrics_path in _iter_metrics():
        try:
            doc = json.loads(metrics_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            skipped["bad_metrics"] += 1
            continue
        run = metrics_path.parent.relative_to(EXP).as_posix()
        for entry in doc.get("arms", []):
            ok, reason = _qualified(entry)
            if not ok:
                skipped[reason] += 1
                continue
            completion = int(entry.get("completion_tokens") or 0)
            prompt = int(entry.get("prompt_tokens") or 0)
            points.append(
                {
                    "run": run,
                    "arm": entry.get("arm"),
                    "task_id": entry.get("task_id"),
                    "hits": int(entry.get("hits") or 0),
                    "planted": int(entry.get("planted") or 0),
                    "recall": round(int(entry.get("hits") or 0) / int(entry["planted"]), 4),
                    "llm_calls": int(entry.get("llm_calls") or 0),
                    "prompt_tokens": prompt,
                    "completion_tokens": completion,
                    "total_tokens": prompt + completion,
                    "estimated_cost_cny": round(completion / 1000 * CNY_PER_1K_OUTPUT_TOKENS, 4),
                }
            )
    if not points:
        raise RuntimeError("没有合格的历史成本-质量点")

    def _frontier(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result = [item for item in items if not _is_dominated(item, items)]
        result.sort(key=lambda p: (p["completion_tokens"], -p["recall"]))
        return result

    by_task: dict[str, list[dict[str, Any]]] = {}
    for point in points:
        by_task.setdefault(str(point["task_id"]), []).append(point)
    frontiers_by_task = {task: _frontier(items) for task, items in sorted(by_task.items())}

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for point in points:
        phase = str(point["run"]).split("/")[0]
        key = (phase, str(point["arm"]))
        bucket = grouped.setdefault(
            key,
            {
                "phase": phase,
                "arm": point["arm"],
                "runs": 0,
                "hits": 0,
                "planted": 0,
                "llm_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
            },
        )
        bucket["runs"] += 1
        bucket["hits"] += point["hits"]
        bucket["planted"] += point["planted"]
        bucket["llm_calls"] += point["llm_calls"]
        bucket["prompt_tokens"] += point["prompt_tokens"]
        bucket["completion_tokens"] += point["completion_tokens"]
    phase_arm_points: list[dict[str, Any]] = []
    for bucket in grouped.values():
        bucket["recall"] = (
            round(bucket["hits"] / bucket["planted"], 4) if bucket["planted"] else 0.0
        )
        bucket["total_tokens"] = bucket["prompt_tokens"] + bucket["completion_tokens"]
        bucket["estimated_cost_cny"] = round(
            bucket["completion_tokens"] / 1000 * CNY_PER_1K_OUTPUT_TOKENS, 4
        )
        phase_arm_points.append(bucket)
    phase_arm_points.sort(key=lambda p: (p["phase"], p["arm"]))
    phase_frontiers: dict[str, list[dict[str, Any]]] = {}
    for phase in sorted({str(p["phase"]) for p in phase_arm_points}):
        items = [p for p in phase_arm_points if p["phase"] == phase]
        if len(items) >= 2:
            phase_frontiers[phase] = _frontier(items)

    return {
        "experiment": "cost-quality-frontier",
        "date": "2026-12-20",
        "method": (
            "扫描 exp-20261029-v4 全部 metrics.json 的合格臂（有 planted、无 errors/"
            "llm_failures/readers_failed、丢批为 0 或旧产物未记录、llm_calls>0）；"
            "成本以输出 token 为主，并用台账基准 ¥0.16/1k 输出 token 估算人民币；"
            "非支配前沿按「召回最大、输出 token 最小」定义。"
        ),
        "pricing_basis": {
            "cny_per_1k_output_tokens": CNY_PER_1K_OUTPUT_TOKENS,
            "source": "exp-20261029-v4/LEDGER.md（由实际账单反推，不是实时供应商报价）",
            "note": "输入 token 计价忽略；¥ 为估算，不是账单金额。",
        },
        "qualified_points": len(points),
        "skipped_arms": dict(skipped),
        "frontiers_by_task": frontiers_by_task,
        "phase_arm_points": phase_arm_points,
        "phase_frontiers": phase_frontiers,
        "points": points,
        "limitations": [
            "历史点来自不同阶段、切片、臂配置、模型名与批次大小，不是同一实验条件下的受控预算扫描；"
            "不可把前沿差别解读为单一变量的因果效应。",
            "多数点 n=1，无重复方差；召回为 25 行容差口径（各产物未统一重算其他口径）。",
            "成本只按输出 token × 台账基准估算（输入 token 忽略），且台账单价是 2026-10 的历史反推值，"
            "不是当前供应商报价。",
            "不同切片的缺陷数/难度不同，跨切片点不可直接比较绝对召回。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    payload = build()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"points={payload['qualified_points']} "
        f"task_frontiers={ {k: len(v) for k, v in payload['frontiers_by_task'].items()} } "
        f"skipped={payload['skipped_arms']}"
    )
    for task, frontier in payload["frontiers_by_task"].items():
        print(f"[{task}]")
        for point in frontier:
            print(
                f"  {point['run']:<24} {point['arm']:<22} "
                f"recall={point['hits']}/{point['planted']} out_tok={point['completion_tokens']} "
                f"~¥{point['estimated_cost_cny']:.2f} calls={point['llm_calls']}"
            )
    print("phase frontiers:")
    for phase, frontier in payload["phase_frontiers"].items():
        print(f"  [{phase}]")
        for point in frontier:
            print(
                f"    {point['arm']:<22} runs={point['runs']} recall={point['hits']}/{point['planted']} "
                f"out_tok={point['completion_tokens']} ~¥{point['estimated_cost_cny']:.2f}"
            )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
