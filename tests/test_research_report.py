from fund_agent.services.research_report import build_research_report


def test_research_report_combines_market_and_financial_evidence():
    report = build_research_report(
        "600519.SH",
        {
            "item": [{
                "name": "示例股份",
                "last_price": 110,
                "price_change_ratio_pct": 1.2,
                "timestamp": 20260102150000,
            }],
        },
        {
            "item": [
                {"date_ms": 20250101, "close_price": 100, "high_price": 105, "low_price": 98},
                {"date_ms": 20250102, "close_price": 110, "high_price": 112, "low_price": 106},
            ]
        },
        {
            "source": "Fuyao/HiThink",
            "rows": [{"period_end_ms": 20251231}],
            "metrics": {
                "latest": {"period_end_ms": 20251231},
                "income_yoy_pct": 12.5,
                "profit_yoy_pct": 20,
                "cash_conversion_pct": 80,
                "debt_assets_pct": 30,
                "field_count": 6,
            },
        },
    )

    assert report["instrument"] == {"thscode": "600519.SH", "name": "示例股份"}
    assert report["market"]["period_return_pct"] == 10
    assert report["market"]["period_high"] == 112
    assert report["market"]["period_low"] == 98
    assert report["financial"]["income_yoy_pct"] == 12.5
    assert report["evidence"]["history_points"] == 2
    assert report["evidence"]["financial_periods"] == 1


def test_research_report_keeps_missing_market_values_empty():
    report = build_research_report("000001.SZ", {}, {"item": []}, {"rows": [], "metrics": {}})

    assert report["market"]["latest_price"] is None
    assert report["market"]["period_return_pct"] is None
    assert report["financial"]["report_period"] is None
