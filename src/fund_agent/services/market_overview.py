"""Build a compact, evidence-labelled A-share market overview.

The builder is pure: it receives raw Fuyao payloads and returns a structure the
frontend and the research agent can both consume. No network calls live here so
the aggregation rules stay testable.
"""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Iterable
from zoneinfo import ZoneInfo

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

MAJOR_INDEXES: tuple[tuple[str, str], ...] = (
    ("000001.SH", "上证指数"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"),
    ("000300.SH", "沪深300"),
)

DISTRIBUTION_BUCKETS: tuple[tuple[str, float, float], ...] = (
    ("≤ -7%", float("-inf"), -7),
    ("-7% ~ -5%", -7, -5),
    ("-5% ~ -3%", -5, -3),
    ("-3% ~ -1%", -3, -1),
    ("-1% ~ 0", -1, 0),
    ("平盘", 0, 0),
    ("0 ~ 1%", 0, 1),
    ("1% ~ 3%", 1, 3),
    ("3% ~ 5%", 3, 5),
    ("5% ~ 7%", 5, 7),
    ("≥ 7%", 7, float("inf")),
)

DISCLAIMER = "数据由公开行情聚合，仅用于研究，不构成投资建议。"


def _rows(payload: dict | None) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    for key in ("item", "items", "rows", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []


def _num(value: Any) -> float | None:
    if value in (None, "", "--", "-"):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _name_map(payload: dict | None) -> dict[str, str]:
    return {
        str(row.get("thscode")): str(row.get("name") or "")
        for row in _rows(payload)
        if row.get("thscode") and row.get("name")
    }


def limit_threshold(thscode: str, name: str = "") -> float:
    """Approximate daily price limit for a board, used only for breadth labels."""
    upper_name = name.upper()
    if "ST" in upper_name:
        return 4.8
    code = thscode.split(".")[0]
    if code.startswith(("300", "301", "688")):
        return 19.5
    if thscode.endswith(".BJ") or code.startswith(("4", "8")):
        return 29.5
    return 9.7


def _valid_quote(row: dict) -> bool:
    return (
        _num(row.get("last_price")) not in (None, 0)
        and _num(row.get("prev_price")) not in (None, 0)
    )


def _quote(row: dict, names: dict[str, str]) -> dict:
    thscode = str(row.get("thscode") or "")
    change_pct = _num(row.get("price_change_ratio_pct"))
    return {
        "thscode": thscode,
        "ticker": row.get("ticker"),
        "name": names.get(thscode) or row.get("name") or thscode,
        "last_price": _num(row.get("last_price")),
        "change_pct": change_pct,
        "change": _num(row.get("price_change")),
        "turnover": _num(row.get("turnover")),
        "volume": _num(row.get("volume")),
        "high": _num(row.get("high_price")),
        "low": _num(row.get("low_price")),
        "is_st": "ST" in (names.get(thscode) or row.get("name") or "").upper(),
    }


def build_breadth(quotes: list[dict], limit_up_total: int | None = None) -> dict:
    rows = [row for row in quotes if _valid_quote(row)]
    if not rows:
        return {
            "total": 0,
            "up": 0,
            "down": 0,
            "flat": 0,
            "limit_up": limit_up_total or 0,
            "limit_down": 0,
            "up_ratio_pct": None,
            "median_change_pct": None,
            "amount": None,
            "limit_up_estimated": 0,
            "limit_down_estimated": 0,
        }
    changes = [(_num(row.get("price_change_ratio_pct")) or 0.0) for row in rows]
    up = sum(1 for value in changes if value > 0.0001)
    down = sum(1 for value in changes if value < -0.0001)
    flat = len(changes) - up - down
    amount = sum((_num(row.get("turnover")) or 0.0) for row in rows)
    limit_up_estimated = sum(
        1
        for row, value in zip(rows, changes)
        if value >= limit_threshold(str(row.get("thscode") or ""), str(row.get("name") or ""))
    )
    limit_down_estimated = sum(
        1
        for row, value in zip(rows, changes)
        if value <= -limit_threshold(str(row.get("thscode") or ""), str(row.get("name") or ""))
    )
    return {
        "total": len(rows),
        "up": up,
        "down": down,
        "flat": flat,
        "limit_up": limit_up_total if limit_up_total is not None else limit_up_estimated,
        "limit_down": limit_down_estimated,
        "up_ratio_pct": round(up / len(changes) * 100, 2),
        "median_change_pct": round(median(changes), 2),
        "amount": round(amount, 2),
        "limit_up_estimated": limit_up_estimated,
        "limit_down_estimated": limit_down_estimated,
    }


def build_distribution(quotes: list[dict]) -> list[dict]:
    counted = [
        row
        for row in quotes
        if _valid_quote(row)
    ]
    buckets = [
        {"label": label, "low": None if low == float("-inf") else low, "high": None if high == float("inf") else high, "count": 0}
        for label, low, high in DISTRIBUTION_BUCKETS
    ]
    for row in counted:
        value = _num(row.get("price_change_ratio_pct")) or 0.0
        for bucket, (_, low, high) in zip(buckets, DISTRIBUTION_BUCKETS):
            if low == 0 and high == 0:
                if value == 0:
                    bucket["count"] += 1
                    break
            elif low <= value < high:
                bucket["count"] += 1
                break
    return buckets


def build_index_tape(
    index_snapshot: dict | None,
    index_tickers: dict | None,
    histories: dict[str, dict] | None = None,
) -> list[dict]:
    names = _name_map(index_tickers)
    quotes = {str(row.get("thscode")): row for row in _rows(index_snapshot)}
    histories = histories or {}
    tape = []
    for thscode, fallback_name in MAJOR_INDEXES:
        row = quotes.get(thscode)
        if not row:
            continue
        closes: list[float] = []
        for point in _rows(histories.get(thscode)):
            value = _num(point.get("close_price"))
            if value is not None:
                closes.append(value)
        tape.append(
            {
                "thscode": thscode,
                "name": names.get(thscode) or fallback_name,
                "last_price": _num(row.get("last_price")),
                "change": _num(row.get("price_change")),
                "change_pct": _num(row.get("price_change_ratio_pct")),
                "turnover": _num(row.get("turnover")),
                "spark": closes[-30:],
            }
        )
    return tape


def build_concept_ranking(
    catalog: dict | None,
    snapshot: dict | None,
    top_n: int = 8,
    bottom_n: int = 5,
) -> dict:
    names = _name_map(catalog)
    quotes = []
    for row in _rows(snapshot):
        thscode = str(row.get("thscode") or "")
        change_pct = _num(row.get("price_change_ratio_pct"))
        if not thscode or change_pct is None:
            continue
        quotes.append(
            {
                "thscode": thscode,
                "ticker": row.get("ticker"),
                "name": names.get(thscode) or thscode,
                "change_pct": change_pct,
                "turnover": _num(row.get("turnover")),
                "last_price": _num(row.get("last_price")),
            }
        )
    quotes.sort(key=lambda item: item["change_pct"], reverse=True)
    changes = [item["change_pct"] for item in quotes]
    return {
        "total": len(quotes),
        "median_change_pct": round(median(changes), 2) if changes else None,
        "top": quotes[:top_n],
        "bottom": list(reversed(quotes[-bottom_n:])) if bottom_n and quotes else [],
    }


def _rank(rows: Iterable[dict], names: dict[str, str], key: str, reverse: bool, size: int, predicate=None) -> list[dict]:
    quoted = []
    for row in rows:
        if not _valid_quote(row):
            continue
        if predicate and not predicate(row):
            continue
        quote = _quote(row, names)
        if quote["change_pct"] is None:
            continue
        quoted.append(quote)
    quoted.sort(key=lambda item: item[key] if item[key] is not None else 0, reverse=reverse)
    return quoted[:size]


def build_market_overview(
    snapshot: dict | None,
    tickers: dict | None,
    index_snapshot: dict | None,
    index_tickers: dict | None,
    index_histories: dict[str, dict] | None,
    concept_catalog: dict | None,
    concept_snapshot: dict | None,
    hot_stocks: dict | None,
    limit_up_pool: dict | None,
    fetched_at: datetime | None = None,
) -> dict:
    names = _name_map(tickers)
    quotes = _rows(snapshot)
    pool_rows = _rows(limit_up_pool)
    pool_total = None
    pagination = (limit_up_pool or {}).get("pagination") if isinstance(limit_up_pool, dict) else None
    if isinstance(pagination, dict):
        pool_total = pagination.get("total")
    breadth = build_breadth(quotes, limit_up_total=pool_total if pool_total is not None else None)
    if pool_total in (None, 0) and breadth.get("limit_up_estimated"):
        # 非交易日涨停池为空，但快照仍是上一交易日的涨跌数据。
        pool_total = breadth["limit_up_estimated"]
        breadth["limit_up"] = pool_total
    warnings: list[str] = []
    if not quotes:
        warnings.append("全市场行情快照为空，宽度统计不可用。")
    if not _rows(index_snapshot):
        warnings.append("指数行情缺失，指数条为空。")
    if not _rows(concept_snapshot):
        warnings.append("概念指数行情缺失，板块榜单为空。")
    if pool_total is None:
        warnings.append("涨停池数量缺失，涨停数使用涨幅阈值估算。")

    limit_up_pool_items = []
    for row in pool_rows[:8]:
        limit_up_pool_items.append(
            {
                "thscode": row.get("thscode"),
                "name": row.get("name"),
                "last_price": _num(row.get("last_price")),
                "change_pct": _num(row.get("price_change_ratio_pct")),
                "limit_up_time": row.get("limit_up_time"),
                "reason": row.get("limit_up_reason"),
                "streak": row.get("continue_day_text"),
                "seal_money": _num(row.get("seal_money")),
            }
        )

    hot_items = []
    for row in _rows(hot_stocks)[:8]:
        hot_items.append(
            {
                "thscode": row.get("thscode"),
                "name": row.get("name"),
                "rank": row.get("rank"),
                "heat": _num(row.get("heat")),
                "rank_change": row.get("rank_change"),
                "rank_trend": row.get("rank_trend"),
            }
        )

    as_of = (snapshot or {}).get("timestamp") or (index_snapshot or {}).get("timestamp")
    trade_date = None
    for payload in (index_histories or {}).values():
        for point in _rows(payload):
            value = _num(point.get("date_ms"))
            if value and (trade_date is None or value > trade_date):
                trade_date = value
    stamp = fetched_at or datetime.now(SHANGHAI_TZ)
    if as_of:
        try:
            stamp = datetime.fromtimestamp(int(as_of) / 1000, tz=SHANGHAI_TZ)
        except (TypeError, ValueError, OSError):
            pass

    return {
        "as_of": as_of,
        "trade_date": trade_date,
        "fetched_at": stamp.isoformat(timespec="seconds"),
        "source": "Fuyao/HiThink",
        "indices": build_index_tape(index_snapshot, index_tickers, index_histories),
        "breadth": breadth,
        "distribution": build_distribution(quotes),
        "gainers": _rank(quotes, names, "change_pct", True, 6),
        "losers": _rank(quotes, names, "change_pct", False, 6),
        "active": _rank(quotes, names, "turnover", True, 6),
        "concepts": build_concept_ranking(concept_catalog, concept_snapshot),
        "hot_stocks": hot_items,
        "limit_up_pool": {
            "total": pool_total if pool_total is not None else breadth.get("limit_up_estimated", 0),
            "items": limit_up_pool_items,
            "estimated": not limit_up_pool_items,
        },
        "warnings": warnings,
        "disclaimer": DISCLAIMER,
    }
