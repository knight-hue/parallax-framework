"""重建 Java 语料（seed_java_v2）生成器与仲裁工具兼容性测试。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "backend" / "tools"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _builder():
    return _load("_build_java_corpus", TOOLS / "build_java_corpus.py")


def test_java_corpus_generation_is_deterministic_and_has_valid_line_numbers(tmp_path: Path) -> None:
    builder = _builder()
    first = tmp_path / "first"
    second = tmp_path / "second"
    manifest_a = builder.write_corpus(first)
    manifest_b = builder.write_corpus(second)
    assert manifest_a == manifest_b
    assert len([name for name in manifest_a if name.endswith(".java")]) == 8

    truth = json.loads((first / "ground_truth.json").read_text(encoding="utf-8"))
    assert len(truth["defects"]) == 4
    assert sorted(d["defect_class"] for d in truth["defects"]) == [
        "atomicity",
        "business_invariant",
        "concurrency",
        "error_handling",
    ]
    for defect in truth["defects"]:
        lines = (first / defect["file"]).read_text(encoding="utf-8").splitlines()
        assert 1 <= defect["line_start"] <= defect["line_end"] <= len(lines)
        assert defect["marker"] in "\n".join(lines[defect["line_start"] - 1 : defect["line_end"]])

    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["corpus_version"] == "seed_java_v2"
    assert "not" in manifest["note"] or "不是" in manifest["note"]


def test_blind_arbitration_build_cases_accepts_new_corpus(tmp_path: Path) -> None:
    builder = _builder()
    root = tmp_path / "seed_java_v2"
    builder.write_corpus(root)
    # verify_blind_arbitration 通过 `import verify_blind_arbitration` 被 llm 工具引用；
    # 直接加载它来确认语料契约（12 场景：4 植入 + 4 双胞胎 + 4 无信号）。
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    verifier = _load("_verify_blind_arbitration_test", TOOLS / "verify_blind_arbitration.py")
    samples = verifier.build_cases(root)
    assert len(samples) == 12
    groups = [sample["case"]["group"] for sample in samples]
    assert groups.count("planted") == 4
    assert groups.count("guarded-twin") == 4
    assert groups.count("no-signal") == 4
