"""Run a small, deterministic mutation audit for cloud security boundaries.

Each mutant is applied in a temporary copy and the module's normal Maven test
class is run. A surviving mutant means the cloud test suite failed to observe a
change in a trust/authorization rule. The checkout itself is never modified.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Mutant:
    name: str
    module: str
    file: str
    needle: str
    replacement: str
    test_class: str


MUTANTS = (
    Mutant(
        "edge-auth-denial-fails-open",
        "edge-gateway",
        "edge-gateway/src/main/java/dev/parallax/edge/EdgeAuthorizationFilter.java",
        "if (!result.allowed()) {",
        "if (false && !result.allowed()) {",
        "EdgeAuthorizationFilterTest",
    ),
    Mutant(
        "audit-proxy-trust-accepts-any",
        "audit-proxy",
        "audit-proxy/src/main/java/dev/parallax/auditproxy/EdgeTrustVerifier.java",
        "boolean ok = supplied != null",
        "boolean ok = true || supplied != null",
        "AuditProxyTrustTest",
    ),
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--offline", action="store_true", help="Use only the existing Maven cache"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    survivors: list[str] = []
    maven = "mvn.cmd" if os.name == "nt" else "mvn"
    for mutant in MUTANTS:
        with tempfile.TemporaryDirectory(prefix="parallax-cloud-mutant-") as temp:
            worktree = Path(temp) / "cloud"
            shutil.copytree(
                root,
                worktree,
                ignore=shutil.ignore_patterns("target", ".git", ".env", ".env.*"),
            )
            path = worktree / mutant.file
            original = path.read_text(encoding="utf-8")
            if original.count(mutant.needle) != 1:
                raise RuntimeError(f"{mutant.name}: mutation target is not unique")
            path.write_text(
                original.replace(mutant.needle, mutant.replacement), encoding="utf-8"
            )
            result = subprocess.run(
                [
                    maven,
                    *(["-o"] if args.offline else []),
                    "-B",
                    "-DskipITs=true",
                    "-pl",
                    mutant.module,
                    "-am",
                    f"-Dtest={mutant.test_class}",
                    "-DfailIfNoTests=false",
                    "test",
                ],
                cwd=worktree,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            killed = result.returncode != 0
            print(f"{mutant.name}: {'killed' if killed else 'SURVIVED'}", flush=True)
            if not killed:
                survivors.append(mutant.name)
    if survivors:
        print("surviving mutants: " + ", ".join(survivors))
        return 1
    print(f"cloud mutation audit: {len(MUTANTS)}/{len(MUTANTS)} killed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
