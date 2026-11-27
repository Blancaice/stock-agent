"""Deterministic single-stock research analysis.

The score is a transparent rule bundle, not a price forecast and not an
investment recommendation. Every component exposes its own inputs so the UI and
the agent can show why a number appeared.
"""

from __future__ import annotations

import math
from statistics import mean, pstdev
from typing import Any

from .financial_analysis import number

DISCLAIMER = "规则化研究摘要，只解释已发生的行情与财报，不构成投资建议。"


def _closes(history_rows: list[dict]) -> list[float]:
    values: list[float] = []
    for row in history_rows:
        value = number(row.get("close_price") or row.get("close"))
        if value is not None:
            values.append(value)
    return values


def _ma(values: list[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return mean(values[-window:])


def _return_pct(values: list[float], window: int) -> float | None:
    if len(values) <= window or values[-window - 1] in (0, None):
        return None
    base = values[-window - 1]
    return (values[-1] - base) / base * 100


def _rsi(values: list[float], period: int = 14) -> float | None:
    if len(values) <= period:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for index in range(len(values) - period, len(values)):
        change = values[index] - values[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    average_gain = mean(gains)
    average_loss = mean(losses)
    if average_loss == 0:
        return 100.0
    strength = average_gain / average_loss
    return 100 - 100 / (1 + strength)


def _volatility_pct(values: list[float], window: int = 20) -> float | None:
    if len(values) <= window:
        return None
    segment = values[-(window + 1):]
    returns = [
        (segment[index] - segment[index - 1]) / segment[index - 1]
        for index in range(1, len(segment))
        if segment[index - 1]
    ]
    if len(returns) < 2:
        return None
    return pstdev(returns) * math.sqrt(252) * 100


def _max_drawdown_pct(values: list[float], window: int = 250) -> float | None:
    segment = values[-window:]
    if len(segment) < 2:
        return None
    peak = segment[0]
    worst = 0.0
    for value in segment:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, (value - peak) / peak)
    return worst * 100


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _text(value: float | None, digits: int = 2) -> str:
    return "--" if value is None else f"{value:.{digits}f}"


def _rule(
    key: str,
    label: str,
    value: Any,
    points: float,
    maximum: float,
    stance: str,
    note: str,
    unit: str = "",
) -> dict:
    return {
        "key": key,
        "label": label,
        "value": value,
        "unit": unit,
        "points": round(points, 1),
        "max_points": maximum,
        "stance": stance,
        "note": note,
    }


def _growth_points(value: float | None, strong: float, weak: float) -> tuple[float, str]:
    if value is None:
        return 0, "unavailable"
    if value >= strong:
        return 1.0, "positive"
    if value > 0:
        return 0.65, "positive"
    if value > weak:
        return 0.3, "neutral"
    return 0.0, "negative"


def _band_points(value: float | None, bands: list[tuple[float, float]], reverse: bool = False) -> float:
    """Map a value to 0..1 using descending thresholds."""
    if value is None:
        return 0
    for threshold, score in bands:
        if (value >= threshold) if not reverse else (value <= threshold):
            return score
    return 0


def build_stock_analysis(
    thscode: str,
    name: str | None,
    snapshot: dict | None,
    history: dict | None,
    financial_summary: dict | None,
) -> dict:
    snapshot_row = {}
    for key in ("item", "items"):
        value = (snapshot or {}).get(key)
        if isinstance(value, list) and value:
            snapshot_row = value[0]
            break
    if not snapshot_row and isinstance(snapshot, dict) and snapshot.get("thscode"):
        snapshot_row = snapshot

    history_rows = []
    for key in ("item", "items"):
        value = (history or {}).get(key)
        if isinstance(value, list) and value:
            history_rows = value
            break
    history_rows = sorted(
        history_rows,
        key=lambda row: number(row.get("date_ms") or row.get("timestamp")) or 0,
    )
    closes = _closes(history_rows)
    latest_price = number(snapshot_row.get("last_price")) or (closes[-1] if closes else None)
    change_pct = number(snapshot_row.get("price_change_ratio_pct"))

    ma20 = _ma(closes, 20)
    ma60 = _ma(closes, 60)
    ma120 = _ma(closes, 120)
    ma20_prev = mean(closes[-25:-5]) if len(closes) >= 25 else None
    ma20_slope = ((ma20 - ma20_prev) / ma20_prev * 100) if ma20 and ma20_prev else None
    r20 = _return_pct(closes, 20)
    r60 = _return_pct(closes, 60)
    r120 = _return_pct(closes, 120)
    rsi14 = _rsi(closes)
    vol20 = _volatility_pct(closes)
    drawdown = _max_drawdown_pct(closes, 250)
    high_250 = max(closes[-250:]) if closes else None
    drawdown_from_high = (
        (latest_price - high_250) / high_250 * 100 if latest_price and high_250 else None
    )
    volumes = [number(row.get("volume")) for row in history_rows[-25:]]
    volumes = [value for value in volumes if value is not None]
    volume_ratio = (
        mean(volumes[-5:]) / mean(volumes[-20:]) if len(volumes) >= 20 and mean(volumes[-20:]) else None
    )
    turnover_values = [number(row.get("turnover")) for row in history_rows[-20:]]
    turnover_values = [value for value in turnover_values if value is not None]
    avg_turnover_20 = mean(turnover_values) if turnover_values else None

    rules: list[dict] = []

    # Trend structure (30 points)
    rules.append(
        _rule(
            "price_vs_ma20",
            "价格相对 MA20",
            _round((latest_price - ma20) / ma20 * 100) if latest_price and ma20 else None,
            6 * (1 if latest_price and ma20 and latest_price >= ma20 else 0.25 if ma20 else 0),
            6,
            "positive" if latest_price and ma20 and latest_price >= ma20 else "negative",
            "收盘价在 20 日均线上方" if latest_price and ma20 and latest_price >= ma20 else "收盘价在 20 日均线下方",
            "%",
        )
    )
    rules.append(
        _rule(
            "ma20_vs_ma60",
            "MA20 相对 MA60",
            _round((ma20 - ma60) / ma60 * 100) if ma20 and ma60 else None,
            6 if ma20 and ma60 and ma20 >= ma60 else 1.5 if ma20 and ma60 else 0,
            6,
            "positive" if ma20 and ma60 and ma20 >= ma60 else "negative",
            "短期均线在中期均线上方" if ma20 and ma60 and ma20 >= ma60 else "短期均线在中期均线下方",
            "%",
        )
    )
    rules.append(
        _rule(
            "ma60_vs_ma120",
            "MA60 相对 MA120",
            _round((ma60 - ma120) / ma120 * 100) if ma60 and ma120 else None,
            6 if ma60 and ma120 and ma60 >= ma120 else 1.5 if ma60 and ma120 else 0,
            6,
            "positive" if ma60 and ma120 and ma60 >= ma120 else "negative",
            "中期均线在长期均线上方" if ma60 and ma120 and ma60 >= ma120 else "中期均线在长期均线下方",
            "%",
        )
    )
    rules.append(
        _rule(
            "price_vs_ma120",
            "价格相对 MA120",
            _round((latest_price - ma120) / ma120 * 100) if latest_price and ma120 else None,
            6 * (1 if latest_price and ma120 and latest_price >= ma120 else 0.25 if ma120 else 0),
            6,
            "positive" if latest_price and ma120 and latest_price >= ma120 else "negative",
            "站上 120 日均线" if latest_price and ma120 and latest_price >= ma120 else "位于 120 日均线下方",
            "%",
        )
    )
    rules.append(
        _rule(
            "ma20_slope",
            "MA20 五日斜率",
            _round(ma20_slope),
            6 if ma20_slope is not None and ma20_slope > 0 else 2 if ma20_slope is not None else 0,
            6,
            "positive" if ma20_slope is not None and ma20_slope > 0 else "negative",
            "20 日均线向上" if ma20_slope is not None and ma20_slope > 0 else "20 日均线走平或向下",
            "%",
        )
    )

    # Momentum (20 points)
    momentum_20 = _band_points(r20, [(10, 8), (3, 6.5), (0, 5), (-5, 2.5)], reverse=False) if r20 is not None else 0
    momentum_60 = _band_points(r60, [(20, 7), (5, 5.5), (0, 4), (-10, 1.5)], reverse=False) if r60 is not None else 0
    if rsi14 is None:
        rsi_points = 0
        rsi_stance = "unavailable"
    elif 45 <= rsi14 <= 65:
        rsi_points, rsi_stance = 5, "positive"
    elif 35 <= rsi14 < 45 or 65 < rsi14 <= 75:
        rsi_points, rsi_stance = 3, "neutral"
    else:
        rsi_points, rsi_stance = 1, "negative"
    rules.extend(
        [
            _rule("return_20d", "20 日涨跌幅", _round(r20), momentum_20, 8, "positive" if (r20 or 0) > 0 else "negative", "近一个月价格动量", "%"),
            _rule("return_60d", "60 日涨跌幅", _round(r60), momentum_60, 7, "positive" if (r60 or 0) > 0 else "negative", "近一季度价格动量", "%"),
            _rule("rsi14", "RSI(14)", _round(rsi14), rsi_points, 5, rsi_stance, "45–65 为中性区间，>75 视为偏热", ""),
        ]
    )

    # Risk (20 points)
    vol_points = _band_points(vol20, [(20, 10), (30, 7.5), (45, 4.5)], reverse=True) if vol20 is not None else 0
    dd_points = _band_points(drawdown, [(-10, 10), (-20, 7), (-30, 4)]) if drawdown is not None else 0
    rules.extend(
        [
            _rule("volatility_20d", "20 日年化波动", _round(vol20), vol_points, 10, "positive" if vol20 is not None and vol20 <= 30 else "negative", "波动越低，规则得分越高", "%"),
            _rule("max_drawdown_250d", "近 250 日最大回撤", _round(drawdown), dd_points, 10, "positive" if drawdown is not None and drawdown >= -20 else "negative", "历史回撤幅度，不代表未来", "%"),
        ]
    )

    # Financial quality (30 points)
    metrics = (financial_summary or {}).get("metrics") or {}
    income_yoy = number(metrics.get("income_yoy_pct"))
    profit_yoy = number(metrics.get("profit_yoy_pct"))
    gross_margin = number(metrics.get("gross_margin_pct"))
    net_margin = number(metrics.get("net_margin_pct"))
    roe = number(metrics.get("roe_pct"))
    debt_assets = number(metrics.get("debt_assets_pct"))
    cash_conversion = number(metrics.get("cash_conversion_pct"))
    field_count = metrics.get("field_count")

    income_points, income_stance = _growth_points(income_yoy, 20, -10)
    profit_points, profit_stance = _growth_points(profit_yoy, 20, -20)
    gross_points = _band_points(gross_margin, [(40, 6), (25, 4.5), (15, 2.5)], reverse=False) if gross_margin is not None else 0
    debt_points = _band_points(debt_assets, [(40, 5), (60, 3.5), (75, 1.5)], reverse=True) if debt_assets is not None else 0
    cash_points = _band_points(cash_conversion, [(80, 4), (50, 2.5), (0, 1)], reverse=False) if cash_conversion is not None else 0
    rules.extend(
        [
            _rule("income_yoy", "营收同比", _round(income_yoy), income_points * 8, 8, income_stance, "最新报告期营业收入同比", "%"),
            _rule("profit_yoy", "净利润同比", _round(profit_yoy), profit_points * 7, 7, profit_stance, "最新报告期净利润同比", "%"),
            _rule("gross_margin", "毛利率", _round(gross_margin), gross_points, 6, "positive" if (gross_margin or 0) >= 25 else "negative", "毛利空间", "%"),
            _rule("debt_assets", "有息负债/资产", _round(debt_assets), debt_points, 5, "positive" if debt_assets is not None and debt_assets <= 60 else "negative", "杠杆水平", "%"),
            _rule("cash_conversion", "经营现金/净利润", _round(cash_conversion), cash_points, 4, "positive" if (cash_conversion or 0) >= 50 else "negative", "利润的现金含量", "%"),
        ]
    )

    available = [rule for rule in rules if rule["value"] is not None]
    earned = sum(rule["points"] for rule in available)
    possible = sum(rule["max_points"] for rule in available)
    score = round(earned / possible * 100, 1) if possible else None
    coverage = round(possible / sum(rule["max_points"] for rule in rules) * 100)
    if score is None:
        label = "数据不足"
    elif score >= 70:
        label = "结构偏强"
    elif score >= 55:
        label = "中性偏强"
    elif score >= 45:
        label = "中性"
    elif score >= 30:
        label = "中性偏弱"
    else:
        label = "结构偏弱"

    latest_row = (financial_summary or {}).get("metrics", {}).get("latest") or {}
    report_period = latest_row.get("fiscal_year")
    if report_period and latest_row.get("fiscal_period"):
        report_period = f"{latest_row.get('fiscal_year')}{latest_row.get('fiscal_period')}"
    elif latest_row.get("period_end_ms"):
        report_period = "期末时间戳 " + str(latest_row.get("period_end_ms"))

    lows_20 = [number(row.get("low_price")) for row in history_rows[-20:]]
    highs_20 = [number(row.get("high_price")) for row in history_rows[-20:]]
    lows_20 = [value for value in lows_20 if value is not None]
    highs_20 = [value for value in highs_20 if value is not None]
    support = min(lows_20) if lows_20 else None
    resistance = max(highs_20) if highs_20 else None

    risks: list[str] = []
    if drawdown_from_high is not None and drawdown_from_high <= -25:
        risks.append(f"当前价较近一年高点回撤 {abs(drawdown_from_high):.1f}%，仍处在修复区间。")
    if r60 is not None and r60 >= 30:
        risks.append(f"近 60 个交易日累计上涨 {r60:.1f}%，短期获利盘回吐风险偏高。")
    if vol20 is not None and vol20 >= 45:
        risks.append(f"20 日年化波动约 {vol20:.0f}%，价格波动显著高于常态。")
    if avg_turnover_20 is not None and avg_turnover_20 < 100_000_000:
        risks.append("20 日平均成交额低于 1 亿元，流动性偏弱，滑点风险更高。")
    if field_count is not None and field_count < 6:
        risks.append(f"三表关键字段仅返回 {field_count}/6，财务结论的完整性受限。")
    if not risks:
        risks.append("规则未触发显著风险项，但这不等于价格不会下跌。")

    trend_sentence = (
        f"均线结构：收盘价{'高于' if latest_price and ma20 and latest_price >= ma20 else '低于'} MA20"
        f"{'，' if ma20 and ma60 else '；'}"
        + (f"MA20 {'高于' if ma20 >= ma60 else '低于'} MA60" if ma20 and ma60 else "中期均线样本不足")
        + (f"，MA60 {'高于' if ma60 >= ma120 else '低于'} MA120。" if ma60 and ma120 else "。")
    )
    momentum_sentence = (
        f"价格动量：20 日 {r20:+.1f}%、60 日 {r60:+.1f}%"
        if r20 is not None and r60 is not None
        else "价格动量：历史样本不足，无法计算完整动量。"
    )
    if rsi14 is not None:
        momentum_sentence += f"；RSI(14) 为 {rsi14:.1f}。"
    risk_sentence = (
        f"风险：20 日年化波动 {vol20:.1f}%，近 250 日最大回撤 {drawdown:.1f}%。"
        if vol20 is not None and drawdown is not None
        else "风险：波动或回撤样本不足。"
    )
    financial_sentence = (
        f"财务：{report_period or '未知报告期'} 营收同比 {_text(income_yoy)}%，"
        f"净利润同比 {_text(profit_yoy)}%，"
        f"毛利率 {_text(gross_margin)}%，"
        f"有息负债/资产 {_text(debt_assets)}%。"
    )

    return {
        "thscode": thscode,
        "name": name or snapshot_row.get("name") or thscode,
        "as_of": snapshot_row.get("timestamp") or (history_rows[-1].get("date_ms") if history_rows else None),
        "price": {
            "last_price": _round(latest_price),
            "change_pct": _round(change_pct),
            "ma20": _round(ma20),
            "ma60": _round(ma60),
            "ma120": _round(ma120),
            "support_20d": _round(support),
            "resistance_20d": _round(resistance),
            "drawdown_from_high_pct": _round(drawdown_from_high),
        },
        "trend": {
            "ma20_slope_pct": _round(ma20_slope),
            "return_20d": _round(r20),
            "return_60d": _round(r60),
            "return_120d": _round(r120),
            "rsi14": _round(rsi14),
            "volatility_20d_pct": _round(vol20),
            "max_drawdown_250d_pct": _round(drawdown),
            "volume_ratio_5_20": _round(volume_ratio, 3),
            "avg_turnover_20d": _round(avg_turnover_20),
        },
        "financial": {
            "report_period": report_period,
            "income_yoy_pct": _round(income_yoy),
            "profit_yoy_pct": _round(profit_yoy),
            "gross_margin_pct": _round(gross_margin),
            "net_margin_pct": _round(net_margin),
            "roe_pct": _round(roe),
            "debt_assets_pct": _round(debt_assets),
            "cash_conversion_pct": _round(cash_conversion),
            "field_count": field_count,
        },
        "score": {
            "total": score,
            "label": label,
            "coverage_pct": coverage,
            "earned_points": round(earned, 1),
            "possible_points": round(possible, 1),
        },
        "components": [
            {"key": "trend", "label": "趋势结构", "weight": 30, "rules": rules[0:5]},
            {"key": "momentum", "label": "价格动量", "weight": 20, "rules": rules[5:8]},
            {"key": "risk", "label": "波动与回撤", "weight": 20, "rules": rules[8:10]},
            {"key": "financial", "label": "财务质量", "weight": 30, "rules": rules[10:15]},
        ],
        "signals": [rule for rule in rules if rule["value"] is not None],
        "summary": [trend_sentence, momentum_sentence, risk_sentence, financial_sentence],
        "risks": risks,
        "warnings": [
            "海量行情数据来自快照，盘中会变化；财报为最新披露报告期。",
            "规则评分只对输入因子加权，未包含估值、行业比较、公告与政策信息。",
        ],
        "disclaimer": DISCLAIMER,
    }
