"""Reproducible technical-score factor backtest.

Question: does the technical subset of the 15-rule score have cross-sectional
predictive power for the next 20 trading days?

This is deliberately an *offline analysis* script, not a runtime API. It uses
only past data at each rebalance date, equal-weight quantile portfolios, and a
simple transaction-cost approximation. It is not a trading strategy.

Run:
    python analysis/technical_score_backtest.py --limit 60
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from statistics import mean, pstdev
from typing import TYPE_CHECKING, Optional

# DSH/Windows shells may export NO_PROXY with bracketed IPv6 entries such as
# "[::1]", which current httpx rejects while parsing proxy mounts. The backtest
# only talks to Fuyao, so keep the bypass list simple.
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

if TYPE_CHECKING:
    from fund_agent.data_sources.fuyao_source import FuyaoDataSource

CACHE_DIR = ROOT / "analysis" / ".cache"
REPORT_PATH = ROOT / "docs" / "analysis" / "technical-score-backtest.md"
RESULT_PATH = ROOT / "analysis" / "output" / "technical-score-backtest.json"


@dataclass
class Bar:
    date_ms: int
    close: float
    high: float
    low: float


def parse_bars(payload: dict) -> list[Bar]:
    bars: list[Bar] = []
    for row in payload.get("item") or []:
        try:
            bars.append(
                Bar(
                    date_ms=int(row["date_ms"]),
                    close=float(row["close_price"]),
                    high=float(row["high_price"]),
                    low=float(row["low_price"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    bars.sort(key=lambda item: item.date_ms)
    return bars


def moving_mean(values: list[float]) -> Optional[float]:
    return mean(values) if values else None


def rsi(closes: list[float], period: int = 14) -> Optional[float]:
    if len(closes) <= period:
        return None
    gains = []
    losses = []
    for index in range(len(closes) - period, len(closes)):
        change = closes[index] - closes[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    average_gain = mean(gains)
    average_loss = mean(losses)
    if average_loss == 0:
        return 100.0
    return 100 - 100 / (1 + average_gain / average_loss)


def annualized_vol(closes: list[float], window: int = 20) -> Optional[float]:
    if len(closes) <= window:
        return None
    segment = closes[-(window + 1):]
    returns = [
        (segment[index] - segment[index - 1]) / segment[index - 1]
        for index in range(1, len(segment))
        if segment[index - 1]
    ]
    if len(returns) < 2:
        return None
    return pstdev(returns) * math.sqrt(252) * 100


def max_drawdown(closes: list[float], window: int = 250) -> Optional[float]:
    segment = closes[-window:]
    if len(segment) < 20:
        return None
    peak = segment[0]
    worst = 0.0
    for value in segment:
        peak = max(peak, value)
        if peak:
            worst = min(worst, (value - peak) / peak)
    return worst * 100


def return_pct(closes: list[float], window: int) -> Optional[float]:
    if len(closes) <= window or not closes[-window - 1]:
        return None
    return (closes[-1] - closes[-window - 1]) / closes[-window - 1] * 100


def band(value: Optional[float], bands: list[tuple[float, float]]) -> float:
    if value is None:
        return 0
    for threshold, points in bands:
        if value >= threshold:
            return points
    return 0


def technical_components(closes: list[float]) -> Optional[dict[str, float]]:
    """Normalized 0-1 components for the technical 70-point rule set."""
    if len(closes) < 120:
        return None
    ma20 = mean(closes[-20:])
    ma60 = mean(closes[-60:])
    ma120 = mean(closes[-120:])
    ma20_prev = mean(closes[-25:-5]) if len(closes) >= 25 else None
    price = closes[-1]
    slope = (ma20 - ma20_prev) / ma20_prev * 100 if ma20_prev else None
    r20 = return_pct(closes, 20)
    r60 = return_pct(closes, 60)
    rsi14 = rsi(closes)
    vol20 = annualized_vol(closes)
    drawdown = max_drawdown(closes)

    trend = 0.0
    trend += 6 if price >= ma20 else 1.5
    trend += 6 if ma20 >= ma60 else 1.5
    trend += 6 if ma60 >= ma120 else 1.5
    trend += 6 if price >= ma120 else 1.5
    trend += 6 if slope is not None and slope > 0 else 2

    momentum = 0.0
    momentum += band(r20, [(10, 8), (3, 6.5), (0, 5), (-5, 2.5)])
    momentum += band(r60, [(20, 7), (5, 5.5), (0, 4), (-10, 1.5)])
    if rsi14 is None:
        pass
    elif 45 <= rsi14 <= 65:
        momentum += 5
    elif 35 <= rsi14 < 45 or 65 < rsi14 <= 75:
        momentum += 3
    else:
        momentum += 1

    risk = 0.0
    risk += band(-vol20 if vol20 is not None else None, [(-20, 10), (-30, 7.5), (-45, 4.5)])
    risk += band(drawdown if drawdown is not None else None, [(-10, 10), (-20, 7), (-30, 4)])

    return {
        "trend": round(trend / 30, 4),
        "momentum": round(momentum / 20, 4),
        "risk": round(risk / 20, 4),
    }


def technical_score(
    closes: list[float],
    weights: tuple[float, float, float] = (30, 20, 20),
) -> Optional[float]:
    """0-100 score using the technical 70 points of the product rule set.

    ``weights`` are the trend/momentum/risk weights. The default reproduces the
    product score; the out-of-sample script searches a small set of weights.
    """
    components = technical_components(closes)
    if components is None:
        return None
    total = sum(weights)
    if total <= 0:
        return None
    score = (
        weights[0] * components["trend"]
        + weights[1] * components["momentum"]
        + weights[2] * components["risk"]
    ) / total * 100
    return round(score, 2)


def rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    index = 0
    while index < len(order):
        end = index + 1
        while end < len(order) and values[order[end]] == values[order[index]]:
            end += 1
        average_rank = (index + 1 + end) / 2
        for position in range(index, end):
            ranks[order[position]] = average_rank
        index = end
    return ranks


def spearman(xs: list[float], ys: list[float]) -> Optional[float]:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    rx, ry = rank(xs), rank(ys)
    mx, my = mean(rx), mean(ry)
    numerator = sum((x - mx) * (y - my) for x, y in zip(rx, ry))
    denominator = math.sqrt(sum((x - mx) ** 2 for x in rx) * sum((y - my) ** 2 for y in ry))
    return numerator / denominator if denominator else None


def quantile_returns(pairs: list[tuple[float, float]], quantiles: int = 5) -> list[float]:
    ordered = sorted(pairs, key=lambda item: item[0])
    result = []
    for index in range(quantiles):
        start = len(ordered) * index // quantiles
        end = len(ordered) * (index + 1) // quantiles
        group = ordered[start:end]
        result.append(mean(item[1] for item in group) if group else 0.0)
    return result


def max_drawdown_curve(values: list[float]) -> float:
    peak = values[0] if values else 0.0
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak:
            worst = min(worst, (value - peak) / peak)
    return worst * 100


def load_history(source: FuyaoDataSource, code: str, start: str, end: str) -> list[Bar]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"{code.replace('.', '_')}.json"
    if cache_path.exists():
        return parse_bars(json.loads(cache_path.read_text(encoding="utf-8")))
    payload = source.get_a_share_history(code, start=start, end=end, adjust="forward")
    cache_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return parse_bars(payload)


def month_end_dates(bars: list[Bar], start: date, end: date) -> list[int]:
    by_month: dict[tuple[int, int], int] = {}
    for bar in bars:
        current = datetime.fromtimestamp(bar.date_ms / 1000).date()
        if start <= current <= end:
            by_month[(current.year, current.month)] = bar.date_ms
    return sorted(by_month.values())


def build_universe(source: FuyaoDataSource, limit: int, start: str, end: str):
    snapshot = source.get_a_share_market_snapshot(limit=6000)
    tickers = source.list_tickers("a-share", limit=10000)
    names = {row.get("thscode"): row.get("name", "") for row in tickers.get("item") or []}
    rows = [
        row
        for row in snapshot.get("item") or []
        if row.get("last_price") and row.get("turnover") and "ST" not in str(names.get(row.get("thscode"), "")).upper()
    ]
    rows.sort(key=lambda row: float(row.get("turnover") or 0), reverse=True)
    codes = [str(row["thscode"]) for row in rows[:limit]]

    bars_by_code = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(load_history, source, code, start, end): code for code in codes}
        for future in as_completed(futures):
            code = futures[future]
            try:
                bars = future.result()
            except Exception as exc:
                print(f"skip {code}: {exc}")
                continue
            if len(bars) >= 180:
                bars_by_code[code] = bars
    return bars_by_code, names


def run(limit: int = 60, forward_days: int = 20, start_date: str = "2024-01-01") -> dict:
    from fund_agent.data_sources.fuyao_source import FuyaoDataSource

    source = FuyaoDataSource()
    if not source.is_available():
        raise SystemExit("HITHINK_FINANCE_API_KEY / FUYAO_API_KEY 未配置")

    lookback_start = "2023-08-01"
    end = date.today().isoformat()
    print(f"fetching {limit} stocks...")
    bars_by_code, names = build_universe(source, limit, lookback_start, end)
    if len(bars_by_code) < 20:
        raise SystemExit(f"有效标的不足：{len(bars_by_code)}")

    benchmark_payload = source.get_index_history("000300.SH", start=lookback_start, end=end)
    benchmark_bars = parse_bars(benchmark_payload)
    rebalance_dates = month_end_dates(benchmark_bars, datetime.fromisoformat(start_date).date(), date.today())
    if not rebalance_dates:
        union = sorted({bar.date_ms for bars in bars_by_code.values() for bar in bars})
        rebalance_dates = month_end_dates([Bar(ms, 0, 0, 0) for ms in union], datetime.fromisoformat(start_date).date(), date.today())

    periods = []
    for rebalance_ms in rebalance_dates:
        pairs = []
        top_members = set()
        for code, bars in bars_by_code.items():
            dates = [bar.date_ms for bar in bars]
            index = bisect.bisect_right(dates, rebalance_ms) - 1
            if index < 130 or index + forward_days >= len(bars):
                continue
            score = technical_score([bar.close for bar in bars[: index + 1]])
            if score is None:
                continue
            entry = bars[index + 1].close
            exit_price = bars[index + forward_days].close
            if not entry:
                continue
            pairs.append((score, (exit_price - entry) / entry * 100, code))
        if len(pairs) < 20:
            continue
        scores = [pair[0] for pair in pairs]
        forwards = [pair[1] for pair in pairs]
        ic = spearman(scores, forwards)
        quantiles = quantile_returns([(pair[0], pair[1]) for pair in pairs])
        sorted_pairs = sorted(pairs, key=lambda item: item[0], reverse=True)
        top_n = max(1, len(sorted_pairs) // 5)
        top_members = {pair[2] for pair in sorted_pairs[:top_n]}
        periods.append(
            {
                "date": datetime.fromtimestamp(rebalance_ms / 1000).date().isoformat(),
                "n": len(pairs),
                "ic": ic,
                "quantiles": quantiles,
                "top_return": quantiles[-1],
                "bottom_return": quantiles[0],
                "benchmark_return": mean(forwards),
                "top_members": sorted(top_members),
            }
        )

    if not periods:
        raise SystemExit("没有足够的横截面周期")

    previous_members: set[str] = set()
    top_curve = [1.0]
    benchmark_curve = [1.0]
    net_returns = []
    for period in periods:
        members = set(period["top_members"])
        turnover = 1.0 if not previous_members else 1 - len(members & previous_members) / len(members or {1})
        cost_pct = turnover * 2 * 0.001 * 100  # 0.1% one-way, approximation
        net_return = period["top_return"] - cost_pct
        net_returns.append(net_return)
        top_curve.append(top_curve[-1] * (1 + net_return / 100))
        benchmark_curve.append(benchmark_curve[-1] * (1 + period["benchmark_return"] / 100))
        previous_members = members

    ics = [period["ic"] for period in periods if period["ic"] is not None]
    average_ic = mean(ics) if ics else None
    ic_std = pstdev(ics) if len(ics) > 1 else None
    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "universe_size": len(bars_by_code),
        "periods": len(periods),
        "start": periods[0]["date"],
        "end": periods[-1]["date"],
        "forward_days": forward_days,
        "average_ic": round(average_ic, 4) if average_ic is not None else None,
        "icir": round(average_ic / ic_std, 3) if average_ic is not None and ic_std else None,
        "positive_ic_ratio": round(sum(1 for item in ics if item > 0) / len(ics) * 100, 1) if ics else None,
        "average_quantiles": [round(mean(period["quantiles"][index] for period in periods), 3) for index in range(5)],
        "top_cumulative_return_pct": round((top_curve[-1] - 1) * 100, 2),
        "benchmark_cumulative_return_pct": round((benchmark_curve[-1] - 1) * 100, 2),
        "top_max_drawdown_pct": round(max_drawdown_curve(top_curve), 2),
        "benchmark_max_drawdown_pct": round(max_drawdown_curve(benchmark_curve), 2),
        "top_hit_rate_pct": round(sum(1 for value in net_returns if value > 0) / len(net_returns) * 100, 1),
        "period_details": [
            {key: value for key, value in period.items() if key != "top_members"} for period in periods
        ],
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(result, limit)
    return result


def write_report(result: dict, limit: int) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    quantiles = result["average_quantiles"]
    ic = result["average_ic"]
    icir = result["icir"]
    if ic is None:
        verdict = "样本不足，无法判断。"
    elif ic >= 0.03 and icir is not None and icir >= 0.3:
        verdict = "观察到一定的正向区分度，但样本和股票池限制仍然很大。"
    elif ic <= -0.03:
        verdict = "观察到反向区分度：高分组的未来收益反而偏弱。"
    else:
        verdict = "未观察到稳定的正向区分度；技术评分更适合描述当前状态，而不是预测未来收益。"
    top_vs_benchmark = result["top_cumulative_return_pct"] - result["benchmark_cumulative_return_pct"]
    monotonic = all(quantiles[index] <= quantiles[index + 1] for index in range(4))
    lines = [
        "# 技术评分因子回测",
        "",
        "> 自动生成，用于检验产品中技术评分因子的横截面有效性，不构成投资建议。",
        "",
        "## 问题",
        "",
        "个股页的 15 条规则中，技术面占 70 分。把技术分组单独拿出来，它在历史上是否能区分未来 20 个交易日的收益？",
        "",
        "## 数据与方法",
        "",
        f"- 股票池：当前成交额前 {limit} 只 A 股（过滤 ST），实际有效样本 **{result['universe_size']}** 只；",
        f"- 区间：{result['start']} → {result['end']}，月末调仓；",
        f"- 因子：只用技术 70 分（趋势 30、动量 20、波动回撤 20），归一化到 0–100；",
        f"- 收益：调仓日下一交易日收盘买入，持有 **{result['forward_days']}** 个交易日；",
        "- 组合：按分数分 5 组，等权；Q5 为高分位，Q1 为低分位；",
        "- 交易成本：按组合换手估算，单边 0.1%，仅从 Q5 收益中扣除；",
        "- 所有指标只使用调仓日及之前的数据，避免未来函数。",
        "",
        "## 结论",
        "",
        f"- **平均 Rank IC = {result['average_ic']}，ICIR = {result['icir']}**：{verdict}",
        f"- Q5 累计收益 **{result['top_cumulative_return_pct']}%**，等权基准 **{result['benchmark_cumulative_return_pct']}%**，"
        f"Q5 相对基准 **{top_vs_benchmark:+.2f} 个百分点**。",
        f"- 分位收益{'呈单调递增' if monotonic else '并非单调递增'}："
        f"Q1 {quantiles[0]}% → Q5 {quantiles[4]}%。这说明评分与未来收益的关系不稳定。",
        "- 因此，产品里的评分应定位为“当前结构与风险的描述”，不能解释为预期收益或买卖信号。",
        "",
        "## 结果",
        "",
        "| 指标 | 结果 |",
        "| --- | ---: |",
        f"| 有效横截面周期 | {result['periods']} |",
        f"| 平均 Rank IC | {result['average_ic']} |",
        f"| ICIR | {result['icir']} |",
        f"| IC > 0 的周期占比 | {result['positive_ic_ratio']}% |",
        f"| Q5 累计收益（扣费后） | {result['top_cumulative_return_pct']}% |",
        f"| 等权基准累计收益 | {result['benchmark_cumulative_return_pct']}% |",
        f"| Q5 最大回撤 | {result['top_max_drawdown_pct']}% |",
        f"| 基准最大回撤 | {result['benchmark_max_drawdown_pct']}% |",
        f"| Q5 月度正收益占比 | {result['top_hit_rate_pct']}% |",
        "",
        "### 分位收益（平均，未来 20 日）",
        "",
        "| 分位 | Q1（低分） | Q2 | Q3 | Q4 | Q5（高分） |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        f"| 平均收益 | {quantiles[0]}% | {quantiles[1]}% | {quantiles[2]}% | {quantiles[3]}% | {quantiles[4]}% |",
        "",
        "### 逐期明细",
        "",
        "| 调仓日 | 样本数 | Rank IC | Q1 | Q5 | Q5-Q1 | 基准 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for period in result["period_details"]:
        period_ic = period["ic"]
        ic_text = f"{period_ic:.3f}" if period_ic is not None else "—"
        lines.append(
            f"| {period['date']} | {period['n']} | {ic_text} | "
            f"{period['quantiles'][0]:.2f}% | {period['quantiles'][-1]:.2f}% | "
            f"{period['quantiles'][-1] - period['quantiles'][0]:.2f}% | {period['benchmark_return']:.2f}% |"
        )
    lines += [
        "",
        "## 解释与边界",
        "",
        "- 这是**因子有效性检验**，不是可直接执行的交易策略；没有考虑涨跌停、停牌、冲击成本和容量。",
        "- 股票池用当前成交额排序，存在**幸存者偏差和选择偏差**；历史成分没有重建。",
        "- 只检验技术分组，未包含财务质量分组；财务因子需要 point-in-time 财报数据。",
        "- 月度收益使用重叠的 20 日窗口，累计曲线不代表真实可交易净值。",
        "- 样本时间较短，结论只能说明“在这个样本里有没有区分度”，不能外推为未来有效。",
        "",
        "## 复现",
        "",
        "```bash",
        "python analysis/technical_score_backtest.py --limit 60",
        "```",
        "",
        f"原始结果：`{RESULT_PATH.relative_to(ROOT).as_posix()}`",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--forward-days", type=int, default=20)
    parser.add_argument("--start", default="2024-01-01")
    args = parser.parse_args()
    started = time.time()
    result = run(limit=args.limit, forward_days=args.forward_days, start_date=args.start)
    print(json.dumps({key: result[key] for key in ("universe_size", "periods", "average_ic", "icir", "top_cumulative_return_pct", "benchmark_cumulative_return_pct")}, ensure_ascii=False, indent=2))
    print(f"report: {REPORT_PATH}")
    print(f"elapsed: {time.time() - started:.1f}s")


if __name__ == "__main__":
    main()
