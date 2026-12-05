import math
from datetime import datetime

from analysis.out_of_sample_validation import split_samples, weighted_score


def _ms(text: str) -> int:
    return int(datetime.fromisoformat(text).timestamp() * 1000)


def _sample(rebalance: str, forward_end: str, code: str = "600519.SH") -> dict:
    return {
        "rebalance_ms": _ms(rebalance),
        "forward_end_ms": _ms(forward_end),
        "code": code,
        "components": {"trend": 0.8, "momentum": 0.6, "risk": 0.9},
        "forward_return_pct": 1.0,
    }


def test_split_purges_cross_boundary_labels():
    samples = [
        _sample("2025-06-29", "2025-06-29", "A"),
        _sample("2025-06-30", "2025-07-15", "B"),  # label crosses into validation
        _sample("2025-07-31", "2025-11-30", "C"),
        _sample("2025-12-31", "2026-01-20", "D"),  # label crosses into test
        _sample("2026-01-30", "2026-03-01", "E"),
    ]
    folds = split_samples(samples)
    assert [row["code"] for row in folds["train"]] == ["A"]
    assert [row["code"] for row in folds["valid"]] == ["C"]
    assert [row["code"] for row in folds["test"]] == ["E"]


def test_weighted_score_normalizes_group_weights():
    sample = _sample("2025-06-29", "2025-06-29")
    assert math.isclose(weighted_score(sample, (30, 20, 20)), 77.142857, rel_tol=1e-5)
    assert weighted_score(sample, (70, 0, 0)) == 80.0
    assert weighted_score(sample, (0, 0, 70)) == 90.0
