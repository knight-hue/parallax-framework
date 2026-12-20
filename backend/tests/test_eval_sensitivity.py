"""指纹桶/支持数离线敏感性重算的单元测试。"""

from __future__ import annotations

from parallax.domain.enums import ClaimStatus
from parallax.eval.sensitivity import (
    aggregate_groups,
    high_confidence_recall,
    refingerprint_claims,
)


def _claim(
    *,
    claim_id: str,
    agent: str,
    line: int,
    path: str = "pkg/a.py",
    claim_type: str = "logic",
    stance: str = "defect",
) -> dict:
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "extracted_by": agent,
        "stance": stance,
        "polarity": 1 if stance == "defect" else -1,
        "locator": f"{path}:{line}-{line}",
        "line_start": line,
        "line_end": line,
        "fingerprint": f"{path}#{claim_type}@{(line // 20) * 20}",
    }


def test_refingerprint_changes_grouping_with_bucket_size() -> None:
    claims = [
        _claim(claim_id="c1", agent="r1", line=96),
        _claim(claim_id="c2", agent="r2", line=104),
    ]
    small = refingerprint_claims(claims, line_bucket=10)
    large = refingerprint_claims(claims, line_bucket=40)
    assert small[0]["fingerprint"] != small[1]["fingerprint"]
    assert large[0]["fingerprint"] == large[1]["fingerprint"]
    # 不修改输入对象
    assert claims[0]["fingerprint"] == "pkg/a.py#logic@80"


def test_aggregate_groups_support_threshold_and_dispute() -> None:
    claims = [
        _claim(claim_id="c1", agent="r1", line=96),
        _claim(claim_id="c2", agent="r2", line=97),
    ]
    # bucket=40 把 96 和 97 归到同一桶 → 同指纹
    regrouped = refingerprint_claims(claims, line_bucket=40)
    group2 = aggregate_groups(regrouped, support_threshold=2)
    assert len(group2) == 1
    assert group2[0].status == ClaimStatus.HIGH_CONFIDENCE
    assert group2[0].asserting_agents == ("r1", "r2")

    group3 = aggregate_groups(regrouped, support_threshold=3)
    assert group3[0].status == ClaimStatus.PENDING

    deny = _claim(claim_id="c3", agent="r3", line=96, stance="not_a_defect")
    disputed = aggregate_groups(refingerprint_claims([*claims, deny], line_bucket=40))
    assert disputed[0].status == ClaimStatus.DISPUTED


def test_aggregate_groups_support_one_promotes_single_source() -> None:
    claim = _claim(claim_id="c1", agent="r1", line=10)
    assert aggregate_groups([claim], support_threshold=1)[0].status == ClaimStatus.HIGH_CONFIDENCE
    assert aggregate_groups([claim], support_threshold=2)[0].status == ClaimStatus.PENDING


def test_high_confidence_recall_respects_tolerance_and_status() -> None:
    claims = refingerprint_claims(
        [
            _claim(claim_id="c1", agent="r1", line=96),
            _claim(claim_id="c2", agent="r2", line=96),
            # 孤证不应计入高置信召回
            _claim(claim_id="c3", agent="r3", line=400),
        ],
        line_bucket=20,
    )
    defects = [{"id": "d1", "file": "pkg/a.py", "line_start": 100, "line_end": 100}]
    hits_25 = high_confidence_recall(claims, defects, support_threshold=2, tolerance=25)
    hits_0 = high_confidence_recall(claims, defects, support_threshold=2, tolerance=0)
    assert hits_25["hits"] == 1
    assert hits_25["high_confidence_claims"] == 2
    assert hits_25["unmatched_high_confidence_claims"] == 1
    assert hits_0["hits"] == 0
    assert hits_0["missed"] == ["d1"]
