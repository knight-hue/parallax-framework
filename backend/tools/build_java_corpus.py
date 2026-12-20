"""重建可复现的 Java 仲裁语料 `eval/corpus/seed_java_v2/`（¥0）。

背景：旧 `eval/corpus/seed_java` 已不在仓库里，旧脚本无法离线复跑。
本工具生成一份**新**语料（不是旧语料，也不能用于复现 2026-10 的旧 LLM 证据）：

- 4 个 Java 类：Account / ReportExporter / TokenBucket / ConfigLoader
- 每类一个缺陷版（`src/main/java/dev/parallax/corpus/java/`）与一个设防参考版（`reference/`）
- 4 个植入缺陷（business_invariant / atomicity / concurrency / error_handling）+ 设防双胞胎
  + 4 个无信号位置，供 `verify_blind_arbitration.py` 的确定性规则仲裁验收
- `ground_truth.json` 与 `manifest.json`（逐文件 SHA256，确定性可复现）

若本机有 `javac`，同时编译 8 个 Java 文件并把验收结果写到
`eval/java-platform/java-corpus-v2.json`。

用法：
    .venv\\Scripts\\python.exe tools\\build_java_corpus.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "eval" / "corpus" / "seed_java_v2"
DEFAULT_ACCEPTANCE = REPO / "eval" / "java-platform" / "java-corpus-v2.json"
SRC_DIR = "src/main/java/dev/parallax/corpus/java"
REF_DIR = "reference"

ACCOUNT_DEFECT = """package dev.parallax.corpus.java;

import java.util.HashMap;
import java.util.Map;

/** 账户余额服务（缺陷版：transfer 未校验余额是否充足）。 */
public class Account {
    private final Map<String, Long> balances = new HashMap<>();

    public void deposit(String owner, long amount) {
        if (amount <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
        balances.put(owner, balanceOf(owner) + amount);
    }

    public void transfer(String from, String to, long amount) {
        long fromBalance = balanceOf(from);
        balances.put(from, fromBalance - amount);
        balances.put(to, balanceOf(to) + amount);
    }

    public long balanceOf(String owner) {
        return balances.getOrDefault(owner, 0L);
    }
}
"""

ACCOUNT_REFERENCE = """package dev.parallax.corpus.reference;

import java.util.HashMap;
import java.util.Map;

/** 账户余额服务（设防参考版：transfer 先校验余额）。 */
public class Account {
    private final Map<String, Long> balances = new HashMap<>();

    public void deposit(String owner, long amount) {
        if (amount <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
        balances.put(owner, balanceOf(owner) + amount);
    }

    public void transfer(String from, String to, long amount) {
        long fromBalance = balanceOf(from);
        if (fromBalance < amount) {
            throw new IllegalStateException("insufficient balance");
        }
        balances.put(from, fromBalance - amount);
        balances.put(to, balanceOf(to) + amount);
    }

    public long balanceOf(String owner) {
        return balances.getOrDefault(owner, 0L);
    }
}
"""

EXPORTER_DEFECT = """package dev.parallax.corpus.java;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/** 报告导出器（缺陷版：先落盘后校验，失败会留下半成品）。 */
public class ReportExporter {
    public void export(Path target, String content) throws IOException {
        Files.writeString(target, content, StandardCharsets.UTF_8);
        if (content == null || content.contains("FAIL")) {
            throw new IOException("rejected report");
        }
    }
}
"""

EXPORTER_REFERENCE = """package dev.parallax.corpus.reference;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;

/** 报告导出器（设防参考版：先校验，再写临时文件并原子移动）。 */
public class ReportExporter {
    public void export(Path target, String content) throws IOException {
        if (content == null || content.contains("FAIL")) {
            throw new IOException("rejected report");
        }
        Path tmp = Files.createTempFile(target.getParent(), "report-", ".tmp");
        Files.writeString(tmp, content, StandardCharsets.UTF_8);
        Files.move(tmp, target, StandardCopyOption.REPLACE_EXISTING);
    }
}
"""

BUCKET_DEFECT = """package dev.parallax.corpus.java;

/** 令牌桶限流器（缺陷版：补桶判断与更新不是原子操作，且无条件推进基准时间）。 */
public class TokenBucket {
    private final int capacity;
    private final long refillPerSecond;
    private long tokens;
    private long lastRefillMillis;

    public TokenBucket(int capacity, long refillPerSecond, long nowMillis) {
        this.capacity = capacity;
        this.refillPerSecond = refillPerSecond;
        this.tokens = capacity;
        this.lastRefillMillis = nowMillis;
    }

    public boolean tryAcquire() {
        long now = System.currentTimeMillis();
        long elapsedSeconds = (now - lastRefillMillis) / 1000;
        lastRefillMillis = now;
        tokens = Math.min(capacity, tokens + elapsedSeconds * refillPerSecond);
        if (tokens <= 0) {
            return false;
        }
        tokens -= 1;
        return true;
    }

    public long availableTokens() {
        return tokens;
    }
}
"""

BUCKET_REFERENCE = """package dev.parallax.corpus.reference;

/** 令牌桶限流器（设防参考版：同步块 + 只推进已消耗的整秒）。 */
public class TokenBucket {
    private final int capacity;
    private final long refillPerSecond;
    private long tokens;
    private long lastRefillMillis;

    public TokenBucket(int capacity, long refillPerSecond, long nowMillis) {
        this.capacity = capacity;
        this.refillPerSecond = refillPerSecond;
        this.tokens = capacity;
        this.lastRefillMillis = nowMillis;
    }

    public boolean tryAcquire() {
        long now = System.currentTimeMillis();
        synchronized (this) {
            long elapsedSeconds = (now - lastRefillMillis) / 1000;
            lastRefillMillis += elapsedSeconds * 1000;
            tokens = Math.max(0, Math.min(capacity, tokens + elapsedSeconds * refillPerSecond));
            if (tokens <= 0) {
                return false;
            }
            tokens -= 1;
            return true;
        }
    }

    public long availableTokens() {
        return tokens;
    }
}
"""

CONFIG_DEFECT = """package dev.parallax.corpus.java;

import java.util.Map;

/** 配置读取器（缺陷版：解析失败吞异常并返回 0）。 */
public class ConfigLoader {
    private final Map<String, String> values;

    public ConfigLoader(Map<String, String> values) {
        this.values = values;
    }

    public int getInt(String key) {
        try {
            return Integer.parseInt(values.get(key));
        } catch (NumberFormatException ex) {
            return 0;
        }
    }

    public String get(String key) {
        return values.getOrDefault(key, "");
    }
}
"""

CONFIG_REFERENCE = """package dev.parallax.corpus.reference;

import java.util.Map;

/** 配置读取器（设防参考版：解析失败抛出带原因的异常）。 */
public class ConfigLoader {
    private final Map<String, String> values;

    public ConfigLoader(Map<String, String> values) {
        this.values = values;
    }

    public int getInt(String key) {
        try {
            return Integer.parseInt(values.get(key));
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException("invalid integer for " + key, ex);
        }
    }

    public String get(String key) {
        return values.getOrDefault(key, "");
    }
}
"""

FILES: dict[str, str] = {
    f"{SRC_DIR}/Account.java": ACCOUNT_DEFECT,
    f"{SRC_DIR}/ReportExporter.java": EXPORTER_DEFECT,
    f"{SRC_DIR}/TokenBucket.java": BUCKET_DEFECT,
    f"{SRC_DIR}/ConfigLoader.java": CONFIG_DEFECT,
    f"{REF_DIR}/Account.java": ACCOUNT_REFERENCE,
    f"{REF_DIR}/ReportExporter.java": EXPORTER_REFERENCE,
    f"{REF_DIR}/TokenBucket.java": BUCKET_REFERENCE,
    f"{REF_DIR}/ConfigLoader.java": CONFIG_REFERENCE,
}

DEFECT_SPECS: tuple[dict[str, str], ...] = (
    {
        "id": "v2-account-transfer-no-balance-check",
        "title": "transfer 直接扣减余额，未校验余额是否充足",
        "file": f"{SRC_DIR}/Account.java",
        "defect_class": "business_invariant",
        "marker": "        balances.put(from, fromBalance - amount);",
    },
    {
        "id": "v2-report-export-write-before-validate",
        "title": "export 先写目标文件后校验内容，失败留下半成品",
        "file": f"{SRC_DIR}/ReportExporter.java",
        "defect_class": "atomicity",
        "marker": "        Files.writeString(target, content, StandardCharsets.UTF_8);",
    },
    {
        "id": "v2-token-bucket-non-atomic-refill",
        "title": "tryAcquire 的非同步补桶与基准时间前移",
        "file": f"{SRC_DIR}/TokenBucket.java",
        "defect_class": "concurrency",
        "marker": "        lastRefillMillis = now;",
    },
    {
        "id": "v2-config-swallow-number-format",
        "title": "getInt 吞掉 NumberFormatException 并返回 0",
        "file": f"{SRC_DIR}/ConfigLoader.java",
        "defect_class": "error_handling",
        "marker": "            return 0;",
    },
)

NO_SIGNAL: tuple[tuple[str, str, str], ...] = (
    ("reference/Account.java", "balanceOf", "business_invariant"),
    ("reference/ConfigLoader.java", "ConfigLoader", "error_handling"),
    ("reference/TokenBucket.java", "availableTokens", "concurrency"),
    ("reference/TokenBucket.java", "TokenBucket", "concurrency"),
)

GUARDED_TWINS: tuple[tuple[str, str, str], ...] = (
    ("reference/Account.java", "transfer", "business_invariant"),
    ("reference/ReportExporter.java", "export", "atomicity"),
    ("reference/TokenBucket.java", "tryAcquire", "concurrency"),
    ("reference/ConfigLoader.java", "getInt", "error_handling"),
)


def _line_of(text: str, marker: str) -> int:
    hits = [index for index, line in enumerate(text.splitlines(), start=1) if line == marker]
    if len(hits) != 1:
        raise ValueError(f"标记应恰好出现一次，实际 {hits}: {marker!r}")
    return hits[0]


def build_ground_truth() -> dict[str, Any]:
    defects: list[dict[str, Any]] = []
    for spec in DEFECT_SPECS:
        line = _line_of(FILES[spec["file"]], spec["marker"])
        defects.append(
            {
                "id": spec["id"],
                "title": spec["title"],
                "file": spec["file"],
                "line_start": line,
                "line_end": line,
                "defect_class": spec["defect_class"],
                "marker": spec["marker"].strip(),
            }
        )
    return {
        "task_id": "seed-java-v2",
        "corpus_version": "seed_java_v2",
        "description": (
            "2026-12 重建的可复现 Java 仲裁语料（新语料，不是 2026-10 旧 seed_java，"
            "不能用于复现旧 LLM 证据）。"
        ),
        "planted_defect_count": len(defects),
        "defects": defects,
        "guarded_twins": [
            {"file": file, "method": method, "expected": "not_a_defect"}
            for file, method, _claim_type in GUARDED_TWINS
        ],
        "no_signal": [
            {"file": file, "method": method, "claim_type": claim_type}
            for file, method, claim_type in NO_SIGNAL
        ],
    }


def write_corpus(out_dir: Path) -> dict[str, str]:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for rel, content in FILES.items():
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    truth = build_ground_truth()
    (out_dir / "ground_truth.json").write_text(
        json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest: dict[str, str] = {}
    for path in sorted(out_dir.rglob("*")):
        if path.is_file():
            rel = path.relative_to(out_dir).as_posix()
            manifest[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    (out_dir / "manifest.json").write_text(
        json.dumps(
            {
                "corpus_version": "seed_java_v2",
                "note": "2026-12 重建的新语料，不是旧 seed_java；不得用于声称复现旧证据。",
                "files": manifest,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest


def _javac_compile(files: list[Path]) -> dict[str, Any]:
    javac = shutil.which("javac") or shutil.which("javac.exe")
    if not javac:
        return {"attempted": False, "reason": "javac not found on PATH"}
    with tempfile.TemporaryDirectory(prefix="parallax-java-corpus-") as tmp:
        result = subprocess.run(
            [javac, "-encoding", "UTF-8", "-d", tmp, *[str(f) for f in files]],
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        return {
            "attempted": True,
            "compiler": Path(javac).name,
            "files": len(files),
            "ok": result.returncode == 0,
            "returncode": result.returncode,
            "stderr_tail": (result.stderr or "").strip()[-500:],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--acceptance-out", type=Path, default=DEFAULT_ACCEPTANCE)
    args = parser.parse_args()

    manifest = write_corpus(args.out)
    java_files = sorted(args.out / rel for rel in FILES)
    compile_check = _javac_compile(java_files)
    truth = json.loads((args.out / "ground_truth.json").read_text(encoding="utf-8"))
    payload = {
        "experiment": "java-corpus-v2-acceptance",
        "date": "2026-12-20",
        "corpus": args.out.relative_to(REPO).as_posix()
        if args.out.is_relative_to(REPO)
        else str(args.out),
        "corpus_version": "seed_java_v2",
        "note": "新重建语料，不是 2026-10 旧 seed_java；不能用来复现旧 LLM 证据。",
        "files": len(manifest),
        "manifest_sha256": hashlib.sha256(
            json.dumps(manifest, sort_keys=True).encode("utf-8")
        ).hexdigest(),
        "planted_defects": len(truth["defects"]),
        "defect_classes": sorted(d["defect_class"] for d in truth["defects"]),
        "javac": compile_check,
        "limitations": [
            "新语料只用于协议层确定性验收（verify_blind_arbitration.py），不是 2026-10 旧 LLM 证据的复现。",
            "javac 验收只证明 8 个文件可独立编译；不声明语义缺陷由编译器或测试检出。",
        ],
    }
    args.acceptance_out.parent.mkdir(parents=True, exist_ok=True)
    args.acceptance_out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(manifest)} files to {args.out}")
    print(f"javac={compile_check}")
    print(f"wrote {args.acceptance_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
