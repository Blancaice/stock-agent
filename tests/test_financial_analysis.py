from fund_agent.services.financial_analysis import (
    build_financial_summary,
    calculate_financial_metrics,
    merge_financial_rows,
)


def test_merge_financial_rows_aligns_three_statements_by_period():
    rows = merge_financial_rows(
        [
            {"period_end_ms": 20240101, "fiscal_year": 2024, "fiscal_period": "Q1", "operating_income": 120, "net_profit": 20},
            {"period_end_ms": 20230101, "fiscal_year": 2023, "fiscal_period": "Q1", "operating_income": 100, "net_profit": 10},
        ],
        [{"period_end_ms": 20240101, "assets_total": 1000, "total_debt": 300}],
        [{"period_end_ms": 20240101, "act_cash_flow_net": 30}],
    )
    assert len(rows) == 2
    assert rows[-1]["assets_total"] == 1000
    assert rows[-1]["act_cash_flow_net"] == 30


def test_financial_metrics_are_deterministic_and_keep_missing_values_empty():
    rows = [
        {"period_end_ms": 20230101, "fiscal_year": 2023, "fiscal_period": "Q1", "operating_income": 100, "net_profit": 10},
        {"period_end_ms": 20240101, "fiscal_year": 2024, "fiscal_period": "Q1", "operating_income": 120, "net_profit": 20, "act_cash_flow_net": 30, "assets_total": 1000, "total_debt": 300, "cash": 80},
    ]
    metrics = calculate_financial_metrics(rows)
    assert metrics["income_yoy_pct"] == 20
    assert metrics["profit_yoy_pct"] == 100
    assert metrics["cash_conversion_pct"] == 150
    assert metrics["debt_assets_pct"] == 30
    assert metrics["field_count"] == 6


def test_summary_contains_source_and_aligned_rows():
    summary = build_financial_summary({"income": {"item": [{"period_end_ms": 1, "net_profit": 2}]}, "balance": {}, "cashflow": {}})
    assert summary["source"] == "Fuyao/HiThink"
    assert summary["rows"][0]["net_profit"] == 2
