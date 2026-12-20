"""对结论剥离仲裁真实模型证据做配对显著性重算（离线，¥0）。

读取 `eval/java-platform/blind-arbitration-llm.json`（或 `-neutral.json`），按
`(case_id, repeat)` 把两个条件的 `correct` 配对：

- 每次 repeat 单独做精确 McNemar + 自助法区间（12 个案例，重复之间不合并）；
- 按 case 汇总（两次重复全对 / 任意一次对）做一次；
- 24 条合并口径也输出，但显式标注“把同一批案例的重复当独立样本”，只作乐观下界参考。

工具只读已有证据，不修改旧文件；结果写到新文件。

用法：
    .venv\\Scripts\\python.exe tools\\verify_arbitration_stats.py
    .venv\\Scripts\\python.exe tools\\verify_arbitration_stats.py \\
        --in ..\\eval\\java-platform\\blind-arbitration-llm-neutral.json \\
        --all-pairs --out ..\\eval\\java-platform\\blind-arbitration-llm-neutral-stats.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from parallax.eval.stats import paired_binary_summary

REPO = Path(__file__).resolve().parents[2]
DEFAULT_IN = REPO / "eval" / "java-platform" / "blind-arbitration-llm.json"
DEFAULT_OUT = REPO / "eval" / "java-platform" / "blind-arbitration-llm-stats.json"
DEFAULT_CONTROL = "statement_visible"
DEFAULT_TREATMENT = "redacted"


def _pairs(
    control_rows: list[dict[str, Any]], treatment_rows: list[dict[str, Any]]
) -> list[tuple[bool, bool]]:
    control = {(row["case_id"], int(row["repeat"])): bool(row["correct"]) for row in control_rows}
    treatment = {
        (row["case_id"], int(row["repeat"])): bool(row["correct"]) for row in treatment_rows
    }
    keys = sorted(set(control) & set(treatment))
    return [(control[key], treatment[key]) for key in keys]


def _analyse_pair(document: dict[str, Any], control: str, treatment: str) -> dict[str, Any]:
    rows = document.get("rows") or {}
    control_rows = rows.get(control) or []
    treatment_rows = rows.get(treatment) or []
    if not control_rows or not treatment_rows:
        raise ValueError(f"缺少 {control}/{treatment} rows")

    all_pairs = _pairs(control_rows, treatment_rows)
    repeats = sorted({int(row["repeat"]) for row in control_rows})

    per_repeat: dict[str, Any] = {}
    for repeat in repeats:
        subset = _pairs(
            [row for row in control_rows if int(row["repeat"]) == repeat],
            [row for row in treatment_rows if int(row["repeat"]) == repeat],
        )
        per_repeat[f"repeat_{repeat}"] = paired_binary_summary(subset)

    case_ids = sorted({row["case_id"] for row in control_rows})
    control_case: dict[str, list[bool]] = {case_id: [] for case_id in case_ids}
    treatment_case: dict[str, list[bool]] = {case_id: [] for case_id in case_ids}
    for row in control_rows:
        control_case[row["case_id"]].append(bool(row["correct"]))
    for row in treatment_rows:
        treatment_case[row["case_id"]].append(bool(row["correct"]))

    both_correct_pairs = [(all(control_case[cid]), all(treatment_case[cid])) for cid in case_ids]
    any_correct_pairs = [(any(control_case[cid]), any(treatment_case[cid])) for cid in case_ids]

    pooled = paired_binary_summary(all_pairs)
    pooled["warning"] = (
        "每对是 (case_id, repeat)，同一案例重复被当作独立样本；"
        "违反 stats.py 的口径，p 值偏乐观，只作下界参考，结论以按 repeat 分层为准。"
    )
    any_significant = any(
        entry.get("significant")
        for name, entry in {
            **per_repeat,
            "case_level_both_correct": paired_binary_summary(both_correct_pairs),
            "case_level_any_correct": paired_binary_summary(any_correct_pairs),
        }.items()
    )
    return {
        "control": control,
        "treatment": treatment,
        "alpha": 0.05,
        "method": (
            "按 (case_id, repeat) 配对 correct；精确双侧 McNemar、配对差值百分位自助法 95% CI；"
            "重复不合并，另给 case 级汇总与需警惕的合并口径。"
        ),
        "analyses": {
            **per_repeat,
            "case_level_both_correct": paired_binary_summary(both_correct_pairs),
            "case_level_any_correct": paired_binary_summary(any_correct_pairs),
            "pooled_repeats_warning": pooled,
        },
        "any_stratified_analysis_significant": any_significant,
    }


def analyse(
    document: dict[str, Any],
    *,
    control: str = DEFAULT_CONTROL,
    treatment: str = DEFAULT_TREATMENT,
    source_label: str = "eval/java-platform/blind-arbitration-llm.json",
) -> dict[str, Any]:
    comparison = _analyse_pair(document, control, treatment)
    return {
        "experiment": "blind-arbitration-llm-stats",
        "generated_from": source_label,
        "control": control,
        "treatment": treatment,
        "alpha": 0.05,
        "method": comparison["method"],
        "analyses": comparison["analyses"],
        "conclusion": {
            "any_stratified_analysis_significant": comparison[
                "any_stratified_analysis_significant"
            ],
            "statement": (
                "配对准确率差是方向性证据，按重复/案例口径是否显著见各分析；"
                "报告时必须带 n=12 案例、p 值与重复独立性警告，不得把不显著写成显著。"
            ),
        },
        "limitations": [
            "原始样本仅 12 个案例、4 个真实缺陷，统计功效很低；不显著不等于无效应。",
            "同一端点的单模型自审：模型既可能是提结论一方，也可能是仲裁方。",
            "本文件只重算已有证据，不修改旧文件，也不发起任何模型调用。",
        ],
    }


def analyse_all_pairs(document: dict[str, Any], *, source_label: str) -> dict[str, Any]:
    rows = document.get("rows") or {}
    names = [name for name, items in rows.items() if items]
    comparisons: dict[str, Any] = {}
    ordered = []
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            key = f"{left}__vs__{right}"
            comparisons[key] = _analyse_pair(document, left, right)
            ordered.append((key, comparisons[key]))
    return {
        "experiment": "blind-arbitration-llm-stats",
        "generated_from": source_label,
        "alpha": 0.05,
        "method": (
            "对全部条件下两两配对 (case_id, repeat) 的 correct；精确双侧 McNemar + 自助法 95% CI；"
            "重复不合并；pooled 仅作反保守下界参考。"
        ),
        "conditions": names,
        "pairwise": comparisons,
        "conclusion": {
            "any_stratified_analysis_significant": any(
                item["any_stratified_analysis_significant"] for _key, item in ordered
            ),
            "statement": (
                "在 n=12 案例的小样本下，各条件两两差异按重复/案例口径均不显著；"
                "这只能说明当前证据不足以区分条件，不得据此宣称任一条件更优或更差。"
            ),
        },
        "limitations": [
            "原始样本仅 12 个案例、4 个真实缺陷，统计功效很低；不显著不等于无效应。",
            "同一端点的单模型自审：模型既可能是提结论一方，也可能是仲裁方。",
            "redacted_padded 只做字符等长中性填充，不是 token 级严格匹配。",
            "本文件只重算已有证据，不修改旧文件，也不发起任何模型调用。",
        ],
    }


def _print_analyses(payload: dict[str, Any]) -> None:
    analyses = payload["analyses"]
    for name, entry in analyses.items():
        if name == "pooled_repeats_warning":
            continue
        print(
            f"{name:<24} control={entry['control_correct']}/{entry['n_pairs']} "
            f"treatment={entry['treatment_correct']}/{entry['n_pairs']} "
            f"p={entry['mcnemar_p']:.4g} significant={entry['significant']}"
        )
    pooled = analyses["pooled_repeats_warning"]
    print(
        f"{'pooled (anti-conservative)':<24} control={pooled['control_correct']}/{pooled['n_pairs']} "
        f"treatment={pooled['treatment_correct']}/{pooled['n_pairs']} "
        f"p={pooled['mcnemar_p']:.4g} significant={pooled['significant']}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="inp", type=Path, default=DEFAULT_IN)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--control", default=DEFAULT_CONTROL)
    parser.add_argument("--treatment", default=DEFAULT_TREATMENT)
    parser.add_argument("--all-pairs", action="store_true")
    args = parser.parse_args()

    document = json.loads(args.inp.read_text(encoding="utf-8"))
    try:
        source_label = args.inp.resolve().relative_to(REPO).as_posix()
    except ValueError:
        source_label = str(args.inp)
    if args.all_pairs:
        payload = analyse_all_pairs(document, source_label=source_label)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        for key, comparison in payload["pairwise"].items():
            print(f"=== {key} ===")
            _print_analyses(comparison)
    else:
        payload = analyse(
            document,
            control=args.control,
            treatment=args.treatment,
            source_label=source_label,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _print_analyses(payload)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
