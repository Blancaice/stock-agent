from datetime import date, timedelta

from fund_agent.services.financial_analysis import build_financial_summary
from fund_agent.services.stock_analysis import build_stock_analysis


def _history(days=150, start=10.0, step=0.1):
    rows = []
    start_date = date(2026, 1, 1)
    for index in range(days):
        close = start + step * index
        rows.append(
            {
                "date_ms": int((start_date + timedelta(days=index)).strftime("%Y%m%d")),
                "open_price": close - 0.05,
                "high_price": close + 0.2,
                "low_price": close - 0.3,
                "close_price": close,
                "volume": 1_000_000 + index * 1000,
                "turnover": 100_000_000,
            }
        )
    return {"item": rows}


def _summary():
    rows = []
    for year, income, profit in ((2024, 100.0, 10.0), (2025, 130.0, 15.0)):
        rows.append(
            {
                "period_end_ms": year * 10000 + 930,
                "fiscal_year": year,
                "fiscal_period": "Q3",
                "operating_income": income,
                "operating_costs": income * 0.6,
                "net_profit": profit,
                "parent_holder_net_profit": profit,
                "act_cash_flow_net": profit * 1.2,
                "assets_total": 1000.0,
                "cash": 200.0,
                "total_debt": 300.0,
                "holder_equity_total": 500.0,
            }
        )
    payloads = {"income": {"item": rows}, "balance": {"item": rows}, "cashflow": {"item": rows}}
    return build_financial_summary(payloads)


def test_analysis_produces_transparent_score_and_evidence():
    history = _history()
    snapshot = {"item": [{"thscode": "600000.SH", "last_price": 24.9, "price_change_ratio_pct": 1.2, "timestamp": 1}]}
    result = build_stock_analysis("600000.SH", "示例银行", snapshot, history, _summary())

    assert result["thscode"] == "600000.SH"
    assert result["name"] == "示例银行"
    assert result["score"]["total"] is not None
    assert 0 <= result["score"]["total"] <= 100
    assert result["score"]["coverage_pct"] == 100
    assert result["price"]["ma20"] is not None
    assert result["trend"]["return_20d"] > 0
    assert result["financial"]["gross_margin_pct"] == 40
    assert result["financial"]["report_period"] == "2025Q3"
    assert len(result["components"]) == 4
    assert len(result["signals"]) == 15
    assert result["summary"]
    assert "不构成投资建议" in result["disclaimer"]


def test_analysis_handles_missing_history_and_financials():
    result = build_stock_analysis("000001.SZ", None, {"item": []}, {"item": []}, {"rows": [], "metrics": {}})
    assert result["price"]["last_price"] is None
    assert result["score"]["total"] is None
    assert result["score"]["label"] == "数据不足"
    assert result["risks"]


def test_analysis_flags_thin_liquidity():
    history = _history()
    for row in history["item"]:
        row["turnover"] = 10_000_000
    result = build_stock_analysis(
        "600000.SH",
        "示例",
        {"item": [{"last_price": 24.9, "price_change_ratio_pct": 1.2}]},
        history,
        _summary(),
    )
    assert any("流动性偏弱" in risk for risk in result["risks"])
