"""Deterministic A-share financial statement alignment and metrics."""

from __future__ import annotations

from typing import Any


def rows_from_payload(payload: dict) -> list[dict]:
    for key in ("item", "items", "results", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []


def number(value: Any) -> float | None:
    if value in (None, "", "--", "-"):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _period_key(row: dict) -> int | str | None:
    value = row.get("period_end_ms")
    if value not in (None, ""):
        try:
            return int(value)
        except (TypeError, ValueError):
            return str(value)
    return row.get("fiscal_year"), row.get("fiscal_period")


def merge_financial_rows(income: list[dict], balance: list[dict], cash_flow: list[dict]) -> list[dict]:
    merged: dict[int | str, dict] = {}
    for source_rows, fields in (
        (income, ("operating_income", "operating_costs", "operating_profit", "net_profit", "parent_holder_net_profit", "basic_eps", "research_and_development_expenses")),
        (balance, ("assets_total", "cash", "total_debt", "holder_equity_total")),
        (cash_flow, ("act_cash_flow_net", "pay_fixed_assets_etc_cash")),
    ):
        for row in source_rows:
            key = _period_key(row)
            if key is None:
                continue
            target = merged.setdefault(key, {"period_end_ms": row.get("period_end_ms"), "fiscal_year": row.get("fiscal_year"), "fiscal_period": row.get("fiscal_period"), "report_date_ms": row.get("report_date_ms"), "currency": row.get("currency")})
            for field in fields:
                if field in row:
                    target[field] = number(row.get(field))
    return sorted(merged.values(), key=lambda row: str(row.get("period_end_ms") or row.get("fiscal_year") or ""))


def pct_change(current: Any, previous: Any) -> float | None:
    current_value = number(current)
    previous_value = number(previous)
    if current_value is None or previous_value in (None, 0):
        return None
    return (current_value - previous_value) / abs(previous_value) * 100


def ratio_pct(numerator: Any, denominator: Any) -> float | None:
    n = number(numerator)
    d = number(denominator)
    if n is None or d in (None, 0):
        return None
    return n / d * 100


def calculate_financial_metrics(rows: list[dict]) -> dict:
    if not rows:
        return {
            "latest": None,
            "previous_year": None,
            "income_yoy_pct": None,
            "profit_yoy_pct": None,
            "cash_conversion_pct": None,
            "debt_assets_pct": None,
            "gross_margin_pct": None,
            "net_margin_pct": None,
            "roe_pct": None,
            "field_count": 0,
        }
    latest = rows[-1]
    latest_year = number(latest.get("fiscal_year"))
    previous_year = next((row for row in rows if latest_year is not None and row.get("fiscal_period") == latest.get("fiscal_period") and number(row.get("fiscal_year")) == latest_year - 1), None)
    fields = ("operating_income", "net_profit", "act_cash_flow_net", "assets_total", "cash", "total_debt")
    gross_margin = None
    income_value = number(latest.get("operating_income"))
    cost_value = number(latest.get("operating_costs"))
    if income_value not in (None, 0) and cost_value is not None:
        gross_margin = (income_value - cost_value) / income_value * 100
    return {
        "latest": latest,
        "previous_year": previous_year,
        "income_yoy_pct": pct_change(latest.get("operating_income"), previous_year.get("operating_income") if previous_year else None),
        "profit_yoy_pct": pct_change(latest.get("net_profit"), previous_year.get("net_profit") if previous_year else None),
        "cash_conversion_pct": ratio_pct(latest.get("act_cash_flow_net"), latest.get("net_profit")),
        "debt_assets_pct": ratio_pct(latest.get("total_debt"), latest.get("assets_total")),
        "gross_margin_pct": gross_margin,
        "net_margin_pct": ratio_pct(latest.get("net_profit"), latest.get("operating_income")),
        "roe_pct": ratio_pct(latest.get("parent_holder_net_profit") or latest.get("net_profit"), latest.get("holder_equity_total")),
        "field_count": sum(latest.get(field) is not None for field in fields),
    }


def build_financial_summary(payloads: dict[str, dict]) -> dict:
    rows = merge_financial_rows(*(rows_from_payload(payloads.get(name, {})) for name in ("income", "balance", "cashflow")))
    return {"rows": rows, "metrics": calculate_financial_metrics(rows), "source": "Fuyao/HiThink"}
