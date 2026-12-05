import math

from analysis.technical_score_backtest import (
    max_drawdown,
    max_drawdown_curve,
    quantile_returns,
    spearman,
    technical_score,
)


def test_technical_score_separates_uptrend_from_downtrend():
    up = [10 + index * 0.08 for index in range(160)]
    down = [30 - index * 0.08 for index in range(160)]

    assert technical_score(up) is not None
    assert technical_score(down) is not None
    assert technical_score(up) > technical_score(down)
    assert 0 <= technical_score(up) <= 100


def test_technical_score_requires_enough_history():
    assert technical_score([10 + index * 0.1 for index in range(80)]) is None


def test_spearman_handles_perfect_and_inverse_rankings():
    assert math.isclose(spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
    assert math.isclose(spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0)
    assert spearman([1, 2], [1, 2]) is None


def test_quantile_returns_splits_sorted_scores():
    pairs = [(float(score), float(score) * 0.1) for score in range(1, 11)]
    quantiles = quantile_returns(pairs, quantiles=5)
    assert len(quantiles) == 5
    assert quantiles == sorted(quantiles)
    assert quantiles[-1] > quantiles[0]


def test_drawdown_helpers_are_negative():
    series = [100.0] * 20 + [120.0, 90.0, 110.0]
    assert max_drawdown(series) < 0
    assert max_drawdown_curve([1.0, 1.2, 0.9, 1.1]) < 0
