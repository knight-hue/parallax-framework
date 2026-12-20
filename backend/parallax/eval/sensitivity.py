"""指纹桶与支持数阈值的离线敏感性重算。

运行时 `CodeAuditReader` 只把行号桶（默认 20 行）和聚合阈值（默认 2）作用在
已产出的模型 claim 上；因此对已落盘的 `*.claims.json` 重算指纹/重新聚合，
可以零成本得到这两个参数的敏感性。它**不会**重跑补检轮次或重新请求模型，
这是本模块结果的明确边界。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from parallax.domain.enums import ClaimStatus

DEFAULT_LINE_BUCKET = 20
DEFAULT_SUPPORT_THRESHOLD = 2
DEFAULT_TOLERANCE_LINES = 25


def _claim_file(claim: dict[str, Any]) -> str:
    locator = str(claim.get("locator") or "")
    return locator.partition(":")[0]


def _claim_line_start(claim: dict[str, Any]) -> int:
    start = claim.get("line_start")
    if isinstance(start, int) and start >= 1:
        return start
    locator = str(claim.get("locator") or "")
    _path, sep, tail = locator.partition(":")
    if sep and tail:
        head = tail.partition("-")[0]
        if head.isdigit():
            return max(1, int(head))
    raise ValueError(f"claim 缺少可解析的行号: {claim.get('claim_id')!r} locator={locator!r}")


def _claim_lines(claim: dict[str, Any]) -> tuple[int, int]:
    start = _claim_line_start(claim)
    end = claim.get("line_end")
    if isinstance(end, int) and end >= start:
        return start, end
    locator = str(claim.get("locator") or "")
    _path, sep, tail = locator.partition(":")
    if sep and "-" in tail:
        rhs = tail.partition("-")[2]
        if rhs.isdigit() and int(rhs) >= start:
            return start, int(rhs)
    return start, start


def _is_assertion(claim: dict[str, Any]) -> bool:
    if claim.get("stance") is not None:
        return claim.get("stance") == "defect"
    polarity = claim.get("polarity")
    return polarity in (1, "1", "assert", "ASSERT")


def refingerprint_claims(
    claims: list[dict[str, Any]], *, line_bucket: int = DEFAULT_LINE_BUCKET
) -> list[dict[str, Any]]:
    """按 `路径#缺陷类@桶` 重算指纹，不修改传入对象。"""
    if line_bucket < 1:
        raise ValueError("line_bucket 至少为 1")
    out: list[dict[str, Any]] = []
    for claim in claims:
        copy = dict(claim)
        path = _claim_file(claim)
        line = _claim_line_start(claim)
        bucket = (max(1, line) // line_bucket) * line_bucket
        defect_class = claim.get("claim_type") or "logic"
        copy["fingerprint"] = f"{path}#{defect_class}@{bucket}"
        copy["line_bucket"] = line_bucket
        out.append(copy)
    return out


@dataclass(frozen=True)
class GroupResult:
    fingerprint: str
    claim_ids: tuple[str, ...]
    asserting_agents: tuple[str, ...]
    denying_agents: tuple[str, ...]
    status: ClaimStatus

    @property
    def is_disputed(self) -> bool:
        return bool(self.asserting_agents) and bool(self.denying_agents)


def aggregate_groups(
    claims: list[dict[str, Any]], *, support_threshold: int = DEFAULT_SUPPORT_THRESHOLD
) -> list[GroupResult]:
    """按指纹归并并重算状态，规则与 `Aggregator.decide_status` 保持一致。

    - 同时存在断言与否认 → DISPUTED；
    - 仅一方时，断言方独立 Agent 数 >= support_threshold → HIGH_CONFIDENCE；
    - 其余 → PENDING。
    """
    if support_threshold < 1:
        raise ValueError("support_threshold 至少为 1")
    by_fp: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for claim in claims:
        fp = str(claim.get("fingerprint") or "")
        if not fp:
            raise ValueError(f"claim 缺少 fingerprint: {claim.get('claim_id')!r}")
        if fp not in by_fp:
            by_fp[fp] = []
            order.append(fp)
        by_fp[fp].append(claim)

    results: list[GroupResult] = []
    for fp in order:
        group = by_fp[fp]
        asserting = sorted(
            {
                str(c.get("extracted_by") or "")
                for c in group
                if _is_assertion(c) and c.get("extracted_by")
            }
        )
        denying = sorted(
            {
                str(c.get("extracted_by") or "")
                for c in group
                if not _is_assertion(c) and c.get("extracted_by")
            }
        )
        if asserting and denying:
            status = ClaimStatus.DISPUTED
        elif len(asserting) >= support_threshold:
            status = ClaimStatus.HIGH_CONFIDENCE
        else:
            status = ClaimStatus.PENDING
        results.append(
            GroupResult(
                fingerprint=fp,
                claim_ids=tuple(str(c.get("claim_id") or "") for c in group),
                asserting_agents=tuple(asserting),
                denying_agents=tuple(denying),
                status=status,
            )
        )
    return results


def _distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    if a[1] < b[0]:
        return b[0] - a[1]
    if b[1] < a[0]:
        return a[0] - b[1]
    return 0


def high_confidence_recall(
    claims: list[dict[str, Any]],
    defects: list[dict[str, Any]],
    *,
    support_threshold: int = DEFAULT_SUPPORT_THRESHOLD,
    tolerance: int = DEFAULT_TOLERANCE_LINES,
) -> dict[str, Any]:
    """只统计落在 HIGH_CONFIDENCE 组里的断言 claim 的召回。

    匹配口径与 `exp-20261029-v4/tools/score.py` 一致：同文件、行距 <= tolerance、
    断言缺陷、一对一贪心。返回命中数、漏检 id、参与打分的 claim 数。
    """
    groups = aggregate_groups(claims, support_threshold=support_threshold)
    high_fps = {g.fingerprint for g in groups if g.status == ClaimStatus.HIGH_CONFIDENCE}
    high_assertions = [c for c in claims if _is_assertion(c) and c.get("fingerprint") in high_fps]
    pairs: list[tuple[int, int, int]] = []
    for di, defect in enumerate(defects):
        defect_lines = (int(defect["line_start"]), int(defect["line_end"]))
        for ci, claim in enumerate(high_assertions):
            if _claim_file(claim) != defect["file"]:
                continue
            gap = _distance(_claim_lines(claim), defect_lines)
            if gap <= tolerance:
                pairs.append((gap, di, ci))
    pairs.sort()
    hit_defects: dict[int, int] = {}
    used_claims: set[int] = set()
    for _gap, di, ci in pairs:
        if di in hit_defects or ci in used_claims:
            continue
        hit_defects[di] = ci
        used_claims.add(ci)
    missed = [defects[di]["id"] for di in range(len(defects)) if di not in hit_defects]
    return {
        "defects_total": len(defects),
        "hits": len(hit_defects),
        "recall": round(len(hit_defects) / len(defects), 4) if defects else 0.0,
        "high_confidence_claims": len(high_assertions),
        "unmatched_high_confidence_claims": len(high_assertions) - len(used_claims),
        "missed": missed,
    }


def summarise_setting(
    claims: list[dict[str, Any]],
    defects: list[dict[str, Any]],
    *,
    support_threshold: int = DEFAULT_SUPPORT_THRESHOLD,
    tolerances: tuple[int, ...] = (DEFAULT_TOLERANCE_LINES, 0),
) -> dict[str, Any]:
    """一个 (bucket, support) 设置下的汇总指标。claims 应已按目标 bucket 重算指纹。"""
    groups = aggregate_groups(claims, support_threshold=support_threshold)
    recall_by_tolerance = {
        f"tolerance_{tol}": high_confidence_recall(
            claims, defects, support_threshold=support_threshold, tolerance=tol
        )
        for tol in tolerances
    }
    return {
        "groups": len(groups),
        "cross_validated_groups": sum(
            1 for g in groups if len(g.asserting_agents) >= support_threshold
        ),
        "disputed_groups": sum(1 for g in groups if g.is_disputed),
        "high_confidence_groups": sum(1 for g in groups if g.status == ClaimStatus.HIGH_CONFIDENCE),
        "high_confidence_claims": sum(
            len(g.claim_ids) for g in groups if g.status == ClaimStatus.HIGH_CONFIDENCE
        ),
        "recall": recall_by_tolerance,
    }
