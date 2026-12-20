"""汇总「单 Agent 同证据同预算」对照实验（Wave A），离线生成证据 JSON。

读取 `exp-20261220-eval/same-info/{single,dispersed}/rep*/metrics.json`：
- single：`--readers 1 --equal-exposure`（单 Agent 读全 26 文件，批大小 12）
- dispersed：`--readers 3 --equal-exposure`（3 Reader 分散，每人 9/9/8 文件，批大小 12）

两臂总唯一证据相同、调用数相同、预算相同；每臂重复 3 次。
输出均值/样本标准差、逐次配对差、逐缺陷配对 McNemar（重复作为分层报告），
不预设结论；样本很小，n.s. 时如实写“无显著差异”。

用法：
    .venv\\Scripts\\python.exe tools\\summarize_same_information.py
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from parallax.eval.stats import paired_binary_summary

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / "exp-20261220-eval" / "same-info"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "same-information-control.json"
CNY_PER_1K_OUTPUT_TOKENS = 0.16


def _load_reps(arm_dir: Path) -> list[dict[str, Any]]:
    reps: list[dict[str, Any]] = []
    for metrics_path in sorted(arm_dir.glob("rep*/metrics.json")):
        doc = json.loads(metrics_path.read_text(encoding="utf-8"))
        for entry in doc.get("arms", []):
            reps.append({"dir": metrics_path.parent.as_posix(), **entry})
    # 兼容单次运行的 output 目录（无 rep 子目录）
    single = arm_dir / "metrics.json"
    if not reps and single.is_file():
        doc = json.loads(single.read_text(encoding="utf-8"))
        for entry in doc.get("arms", []):
            reps.append({"dir": arm_dir.as_posix(), **entry})
    return reps


def _hits(entry: dict[str, Any]) -> int:
    return int(entry.get("hits") or 0)


def _defect_hits(entry: dict[str, Any]) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for defect in entry.get("defects") or []:
        defect_id = defect.get("defect_id")
        if defect_id:
            out[str(defect_id)] = bool(defect.get("found_by"))
    return out


def summarise(root: Path) -> dict[str, Any]:
    single = _load_reps(root / "single")
    dispersed = _load_reps(root / "dispersed")
    if not single or not dispersed:
        raise RuntimeError(
            f"缺少 metrics.json：single={len(single)} dispersed={len(dispersed)} ({root})"
        )

    def arm_summary(entries: list[dict[str, Any]]) -> dict[str, Any]:
        hits = [_hits(e) for e in entries]
        recalls = [
            round(_hits(e) / int(e["planted"]), 4) if e.get("planted") else 0.0 for e in entries
        ]
        out_tokens = [int(e.get("completion_tokens") or 0) for e in entries]
        calls = [int(e.get("llm_calls") or 0) for e in entries]
        return {
            "runs": len(entries),
            "hits_per_run": hits,
            "planted": int(entries[0].get("planted") or 0),
            "recall_per_run": recalls,
            "recall_mean": round(statistics.fmean(recalls), 4),
            "recall_sd": round(statistics.stdev(recalls), 4) if len(recalls) >= 2 else 0.0,
            "completion_tokens_per_run": out_tokens,
            "completion_tokens_mean": round(statistics.fmean(out_tokens), 1),
            "llm_calls_per_run": calls,
            "estimated_cost_cny_total": round(sum(out_tokens) / 1000 * CNY_PER_1K_OUTPUT_TOKENS, 4),
            "reader_units": [e.get("reader_units") for e in entries],
            "reader_union": [e.get("reader_union") for e in entries],
            "dropped_chunks": [int(e.get("dropped_chunks") or 0) for e in entries],
            "readers_failed": [int(e.get("readers_failed") or 0) for e in entries],
            "stop_reason": [e.get("stop_reason") for e in entries],
        }

    n = min(len(single), len(dispersed))
    paired_hits = [_hits(dispersed[i]) - _hits(single[i]) for i in range(n)]
    per_repeat_pairs: dict[str, Any] = {}
    defect_pairs_by_repeat: dict[str, list[tuple[bool, bool]]] = {}
    for index in range(n):
        s = _defect_hits(single[index])
        d = _defect_hits(dispersed[index])
        shared = sorted(set(s) & set(d))
        pairs = [(s[key], d[key]) for key in shared]
        defect_pairs_by_repeat[f"rep{index + 1}"] = pairs
        per_repeat_pairs[f"rep{index + 1}"] = paired_binary_summary(pairs)

    all_pairs = [pair for pairs in defect_pairs_by_repeat.values() for pair in pairs]
    pooled = paired_binary_summary(all_pairs)
    pooled["warning"] = (
        "同一批 12 个缺陷重复 3 次被合并，违反独立性假设，p 值偏乐观；"
        "结论以逐次重复与均值/标准差为准。"
    )

    return {
        "experiment": "same-information-control",
        "date": "2026-12-20",
        "design": {
            "task": "S4",
            "single_arm": "readers=1, equal_exposure, batch=12（单 Agent 读全 26 文件）",
            "dispersed_arm": "readers=3, equal_exposure, batch=12（3 Reader 分散 9/9/8）",
            "repeat": n,
            "same_unique_evidence": "两臂 reader_union 均应为 26（见 arms）",
            "model_note": "模型名与批次以 metrics.json config 为准；修复前后对比需同模型同批次",
        },
        "arms": {
            "single": arm_summary(single),
            "dispersed": arm_summary(dispersed),
        },
        "paired_hit_differences_dispersed_minus_single": paired_hits,
        "paired_hit_mean": round(statistics.fmean(paired_hits), 4) if paired_hits else 0.0,
        "per_repeat_defect_mcnemar": per_repeat_pairs,
        "pooled_repeats_defect_mcnemar": pooled,
        "conclusion": {
            "note": (
                "n=3 配对重复且只有 12 个植入缺陷；若逐次 McNemar 不显著，"
                "只能写“未观察到显著差异”，不得声称多 Agent 优于单 Agent 或反之。"
            )
        },
        "limitations": [
            "只覆盖 S4 一个合成切片（12 个植入缺陷）；n=3 重复，方差估计不稳定。",
            "召回为 25 行容差口径（与历史 score.py 对齐），未在主汇总里重算其他容差。",
            "模型采样不完全可控；两臂调用顺序/后端调度不同可能引入噪声。",
            "成本为输出 token 估算（¥0.16/1k 输出 token 台账基准），不是账单。",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    payload = summarise(args.root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for arm in ("single", "dispersed"):
        a = payload["arms"][arm]
        print(
            f"{arm:<10} recall={a['recall_mean']:.3f}±{a['recall_sd']:.3f} "
            f"hits={a['hits_per_run']} out_tok={a['completion_tokens_per_run']} "
            f"est_total=¥{a['estimated_cost_cny_total']:.2f}"
        )
    print(
        f"paired hit diffs (dispersed-single)={payload['paired_hit_differences_dispersed_minus_single']}"
    )
    print(f"pooled p={payload['pooled_repeats_defect_mcnemar']['mcnemar_p']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
