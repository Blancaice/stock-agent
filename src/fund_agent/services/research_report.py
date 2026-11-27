"""Build a readable, evidence-backed single-stock research report."""

from __future__ import annotations

from typing import Any

from .financial_analysis import number


def _rows(payload: dict) -> list[dict]:
    for key in ("item", "items", "results", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _rows(value)
            if nested:
                return nested
    return []


def _pct(first: Any, last: Any) -> float | None:
    start = number(first)
    end = number(last)
    if start in (None, 0) or end is None:
        return None
    return (end - start) / abs(start) * 100


def build_research_report(thscode: str, snapshot: dict, history: dict, financial_summary: dict) -> dict:
    snapshot_row = (_rows(snapshot) or [snapshot])[0]
    prices = _rows(history)
    prices.sort(key=lambda row: number(row.get("date_ms") or row.get("timestamp") or 0) or 0)
    latest_price = snapshot_row.get("last_price") or snapshot_row.get("close_price") or (prices[-1].get("close_price") if prices else None)
    first_price = prices[0].get("close_price") if prices else None
    highs = [number(row.get("high_price") or row.get("high")) for row in prices]
    lows = [number(row.get("low_price") or row.get("low")) for row in prices]
    high_values = [value for value in highs if value is not None]
    low_values = [value for value in lows if value is not None]
    high = max(high_values, default=None)
    low = min(low_values, default=None)
    metrics = financial_summary.get("metrics") or {}
    latest = metrics.get("latest") or {}
    report_period = latest.get("period_end_ms") or latest.get("fiscal_period")

    return {
        "instrument": {"thscode": thscode, "name": snapshot_row.get("name") or snapshot_row.get("security_name")},
        "market": {
            "latest_price": number(latest_price),
            "change_pct": number(snapshot_row.get("price_change_ratio_pct") or snapshot_row.get("change_pct")),
            "period_return_pct": _pct(first_price, latest_price),
            "period_high": high,
            "period_low": low,
            "observation_count": len(prices),
            "as_of": snapshot_row.get("timestamp") or snapshot_row.get("date_ms") or (prices[-1].get("date_ms") if prices else None),
        },
        "financial": {
            "report_period": report_period,
            "income_yoy_pct": metrics.get("income_yoy_pct"),
            "profit_yoy_pct": metrics.get("profit_yoy_pct"),
            "cash_conversion_pct": metrics.get("cash_conversion_pct"),
            "debt_assets_pct": metrics.get("debt_assets_pct"),
            "field_count": metrics.get("field_count", 0),
        },
        "evidence": {
            "source": "Fuyao/HiThink",
            "history_points": len(prices),
            "financial_periods": len(financial_summary.get("rows") or []),
            "warnings": [
                "行情和财务数据的时间口径不同。",
                "本报告只做数据整理，不构成投资建议。",
            ],
        },
    }
