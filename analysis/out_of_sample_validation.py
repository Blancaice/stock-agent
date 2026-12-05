"""Out-of-sample validation for the technical score.

Protocol:
- train/design: 2024-02 .. 2025-06
- validation:   2025-07 .. 2025-12
- final test:   2026-01 .. 2026-10

A period is assigned to a split only if its 20-day forward return ends inside
that split (purge), so labels cannot cross the boundary.

The script searches a small set of trend/momentum/risk weights on train,
selects one on validation, and evaluates it once on the final test. It also
reports the fixed product weights for comparison.

Run:
    python analysis/out_of_sample_validation.py
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean, pstdev
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

# Keep httpx proxy parsing stable in this environment (see the backtest script).
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = "localhost,127.0.0.1"

from analysis.technical_score_backtest import (  # noqa: E402
    CACHE_DIR,
    parse_bars,
    quantile_returns,
    spearman,
    technical_components,
)

REPORT_PATH = ROOT / "docs" / "analysis" / "out-of-sample-validation.md"
RESULT_PATH = ROOT / "analysis" / "output" / "out-of-sample-validation.json"

TRAIN_END = date(2025, 6, 30)
VALID_END = date(2025, 12, 31)
FORWARD_DAYS = 20
CANDIDATES: list[tuple[float, float, float]] = [
    (30, 20, 20),  # product default
    (20, 30, 20),
    (20, 20, 30),
    (40, 15, 15),
    (35, 20, 15),
    (25, 25, 20),
    (25, 20, 25),
    (15, 35, 20),
    (15, 20, 35),
]


def load_cached_bars() -> dict[str, list]:
    bars = {}
    for path in sorted(CACHE_DIR.glob("*.json")):
        code = path.stem.replace("_", ".")
        parsed = parse_bars(json.loads(path.read_text(encoding="utf-8")))
        if len(parsed) >= 180:
            bars[code] = parsed
    return bars


def month_end_dates(bars_by_code: dict[str, list]) -> list[int]:
    by_month: dict[tuple[int, int], int] = {}
    for bars in bars_by_code.values():
        for bar in bars:
            current = datetime.fromtimestamp(bar.date_ms / 1000).date()
            if current >= date(2024, 2, 1):
                by_month[(current.year, current.month)] = max(by_month.get((current.year, current.month), 0), bar.date_ms)
    return sorted(by_month.values())


def build_samples(bars_by_code: dict[str, list]) -> list[dict]:
    samples = []
    for rebalance_ms in month_end_dates(bars_by_code):
        for code, bars in bars_by_code.items():
            dates = [bar.date_ms for bar in bars]
            index = bisect.bisect_right(dates, rebalance_ms) - 1
            if index < 130 or index + FORWARD_DAYS >= len(bars):
                continue
            components = technical_components([bar.close for bar in bars[: index + 1]])
            if components is None:
                continue
            entry = bars[index + 1].close
            exit_price = bars[index + FORWARD_DAYS].close
            if not entry:
                continue
            samples.append(
                {
                    "rebalance_ms": rebalance_ms,
                    "forward_end_ms": bars[index + FORWARD_DAYS].date_ms,
                    "code": code,
                    "components": components,
                    "forward_return_pct": (exit_price - entry) / entry * 100,
                }
            )
    return samples


def split_samples(samples: list[dict]) -> dict[str, list[dict]]:
    train, valid, test = [], [], []
    for sample in samples:
        rebalance = datetime.fromtimestamp(sample["rebalance_ms"] / 1000).date()
        forward_end = datetime.fromtimestamp(sample["forward_end_ms"] / 1000).date()
        if rebalance <= TRAIN_END and forward_end <= TRAIN_END:
            train.append(sample)
        elif TRAIN_END < rebalance <= VALID_END and forward_end <= VALID_END:
            valid.append(sample)
        elif rebalance > VALID_END:
            test.append(sample)
    return {"train": train, "valid": valid, "test": test}


def weighted_score(sample: dict, weights: tuple[float, float, float]) -> float:
    components = sample["components"]
    total = sum(weights)
    return (
        weights[0] * components["trend"]
        + weights[1] * components["momentum"]
        + weights[2] * components["risk"]
    ) / total * 100


def max_drawdown_curve(values: list[float]) -> float:
    peak = values[0] if values else 0
    worst = 0.0
    for value in values:
        peak = max(peak, value)
        if peak:
            worst = min(worst, (value - peak) / peak)
    return worst * 100


def evaluate(samples: list[dict], weights: tuple[float, float, float]) -> dict:
    by_date: dict[int, list[dict]] = defaultdict(list)
    for sample in samples:
        by_date[sample["rebalance_ms"]].append(sample)

    period_rows = []
    previous_members: set[str] = set()
    top_curve = [1.0]
    benchmark_curve = [1.0]
    top_returns = []
    for rebalance_ms in sorted(by_date):
        rows = by_date[rebalance_ms]
        if len(rows) < 20:
            continue
        pairs = [(weighted_score(row, weights), row["forward_return_pct"], row["code"]) for row in rows]
        scores = [pair[0] for pair in pairs]
        returns = [pair[1] for pair in pairs]
        ic = spearman(scores, returns)
        quantiles = quantile_returns([(pair[0], pair[1]) for pair in pairs])
        ordered = sorted(pairs, key=lambda item: item[0], reverse=True)
        top_n = max(1, len(ordered) // 5)
        members = {pair[2] for pair in ordered[:top_n]}
        turnover = 1.0 if not previous_members else 1 - len(members & previous_members) / len(members or {1})
        cost_pct = turnover * 2 * 0.001 * 100
        net_top = quantiles[-1] - cost_pct
        top_returns.append(net_top)
        top_curve.append(top_curve[-1] * (1 + net_top / 100))
        benchmark_curve.append(benchmark_curve[-1] * (1 + mean(returns) / 100))
        period_rows.append(
            {
                "date": datetime.fromtimestamp(rebalance_ms / 1000).date().isoformat(),
                "n": len(rows),
                "ic": ic,
                "quantiles": quantiles,
                "top_return": quantiles[-1],
                "bottom_return": quantiles[0],
                "benchmark_return": mean(returns),
            }
        )
        previous_members = members

    ics = [row["ic"] for row in period_rows if row["ic"] is not None]
    average_ic = mean(ics) if ics else None
    ic_std = pstdev(ics) if len(ics) > 1 else None
    return {
        "folds": len(period_rows),
        "average_ic": round(average_ic, 4) if average_ic is not None else None,
        "icir": round(average_ic / ic_std, 3) if average_ic is not None and ic_std else None,
        "positive_ic_ratio_pct": round(sum(1 for ic_value in ics if ic_value > 0) / len(ics) * 100, 1) if ics else None,
        "quantiles": [round(mean(row["quantiles"][index] for row in period_rows), 3) for index in range(5)] if period_rows else [],
        "top_cumulative_pct": round((top_curve[-1] - 1) * 100, 2),
        "benchmark_cumulative_pct": round((benchmark_curve[-1] - 1) * 100, 2),
        "top_max_drawdown_pct": round(max_drawdown_curve(top_curve), 2),
        "benchmark_max_drawdown_pct": round(max_drawdown_curve(benchmark_curve), 2),
        "top_positive_period_ratio_pct": round(sum(1 for value in top_returns if value > 0) / len(top_returns) * 100, 1) if top_returns else None,
        "periods": [
            {
                "date": row["date"],
                "n": row["n"],
                "ic": round(row["ic"], 3) if row["ic"] is not None else None,
                "q1": round(row["quantiles"][0], 2),
                "q5": round(row["quantiles"][-1], 2),
                "benchmark": round(row["benchmark_return"], 2),
            }
            for row in period_rows
        ],
    }


def bootstrap_ic(periods: list[dict], iterations: int = 2000) -> dict:
    values = [row["ic"] for row in periods if row["ic"] is not None]
    if len(values) < 3:
        return {"low": None, "high": None, "mean": None}
    rng = random.Random(20261205)
    means = []
    for _ in range(iterations):
        sample = [values[rng.randrange(len(values))] for _ in values]
        means.append(mean(sample))
    means.sort()
    return {
        "low": round(means[int(iterations * 0.025)], 4),
        "high": round(means[int(iterations * 0.975)], 4),
        "mean": round(mean(values), 4),
    }


def choose_weights(train: dict, valid: dict) -> dict:
    rows = []
    for weights in CANDIDATES:
        train_result = evaluate(train, weights)
        valid_result = evaluate(valid, weights)
        rows.append({"weights": list(weights), "train": train_result, "valid": valid_result})
    train_best = max(rows, key=lambda row: (row["train"]["average_ic"] or -9))
    valid_best = max(rows, key=lambda row: (row["valid"]["average_ic"] or -9))
    return {"candidates": rows, "selected_on_train": train_best, "selected_on_valid": valid_best}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-report", action="store_true", default=True)
    parser.parse_args()

    bars = load_cached_bars()
    if len(bars) < 20:
        raise SystemExit("analysis/.cache 中没有足够历史数据，请先运行 technical_score_backtest.py")
    samples = build_samples(bars)
    folds = split_samples(samples)
    if not all(folds.values()):
        raise SystemExit(f"切分后有空集合: {[(key, len(value)) for key, value in folds.items()]}")

    selection = choose_weights(folds["train"], folds["valid"])
    selected = tuple(selection["selected_on_valid"]["weights"])
    fixed = (30, 20, 20)

    fixed_results = {name: evaluate(folds[name], fixed) for name in ("train", "valid", "test")}
    selected_results = {name: evaluate(folds[name], selected) for name in ("train", "valid", "test")}
    test_bootstrap = bootstrap_ic(selected_results["test"]["periods"])

    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "protocol": {
            "train_end": TRAIN_END.isoformat(),
            "valid_end": VALID_END.isoformat(),
            "forward_days": FORWARD_DAYS,
            "purge": "forward_end must stay inside the same split",
        },
        "universe": len(bars),
        "samples": {name: len(value) for name, value in folds.items()},
        "fixed_weights": {"weights": list(fixed), "results": fixed_results},
        "selected_weights": {"weights": list(selected), "results": selected_results},
        "selection": {
            "train_best": selection["selected_on_train"]["weights"],
            "valid_best": selection["selected_on_valid"]["weights"],
            "candidates": [
                {
                    "weights": row["weights"],
                    "train_ic": row["train"]["average_ic"],
                    "valid_ic": row["valid"]["average_ic"],
                    "test_ic": evaluate(folds["test"], tuple(row["weights"]))["average_ic"],
                }
                for row in selection["candidates"]
            ],
        },
        "test_bootstrap_ic": test_bootstrap,
    }
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(result)
    print(json.dumps(
        {
            "selected_weights": selected,
            "samples": result["samples"],
            "fixed_test_ic": fixed_results["test"]["average_ic"],
            "selected_test_ic": selected_results["test"]["average_ic"],
            "bootstrap": test_bootstrap,
        },
        ensure_ascii=False,
        indent=2,
    ))
    print(f"report: {REPORT_PATH}")


def write_report(result: dict) -> None:
    fixed = result["fixed_weights"]
    selected = result["selected_weights"]
    test = selected["results"]["test"]
    boot = result["test_bootstrap_ic"]

    def metric_table(results: dict) -> list[str]:
        lines = [
            "| 指标 | 训练 | 验证 | 最终测试 |",
            "| --- | ---: | ---: | ---: |",
        ]
        fields = [
            ("有效周期", "folds", ""),
            ("平均 Rank IC", "average_ic", ""),
            ("ICIR", "icir", ""),
            ("IC > 0 占比", "positive_ic_ratio_pct", "%"),
            ("Q5 累计收益（扣费）", "top_cumulative_pct", "%"),
            ("等权基准累计", "benchmark_cumulative_pct", "%"),
            ("Q5 最大回撤", "top_max_drawdown_pct", "%"),
            ("Q5 正收益周期占比", "top_positive_period_ratio_pct", "%"),
        ]
        for label, key, suffix in fields:
            cells = []
            for split in ("train", "valid", "test"):
                value = results[split][key]
                cells.append("—" if value is None else f"{value}{suffix}")
            lines.append(f"| {label} | {' | '.join(cells)} |")
        return lines

    lines = [
        "# 技术评分样本外验证",
        "",
        "> 自动生成。检验技术评分在**未参与调参的数据**上是否仍然有效，不构成投资建议。",
        "",
        "## 协议",
        "",
        f"- 训练/设计：2024-02 ~ {result['protocol']['train_end']}",
        f"- 验证：{result['protocol']['train_end']} 之后 ~ {result['protocol']['valid_end']}",
        f"- 最终测试：{result['protocol']['valid_end']} 之后",
        f"- 向前收益：{result['protocol']['forward_days']} 个交易日；",
        "- 切分按 `forward_end_ms` 做 purge：一个周期的收益窗口必须完整落在所属分段内，不能跨边界；",
        f"- 股票池：{result['universe']} 只有缓存历史的股票；",
        "- 权重搜索：只在训练集上比较 9 组趋势/动量/风险权重，在验证集选一组，最终测试只评估一次；",
        "- 同时报告产品默认权重 `(30,20,20)` 作为基准。",
        "",
        "## 固定权重（产品默认）",
        "",
    ]
    lines += metric_table(fixed["results"])
    lines += [
        "",
        f"默认权重在最终测试集上的平均 Rank IC 为 **{fixed['results']['test']['average_ic']}**。",
        "",
        "## 权重选择与最终样本外",
        "",
        "### 候选权重",
        "",
        "| 趋势 | 动量 | 风险 | 训练 IC | 验证 IC | 测试 IC（仅观察） |",
        "| ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in result["selection"]["candidates"]:
        lines.append(
            f"| {row['weights'][0]} | {row['weights'][1]} | {row['weights'][2]} | "
            f"{row['train_ic']} | {row['valid_ic']} | {row['test_ic']} |"
        )
    lines += [
        "",
        f"训练集最佳：`{result['selection']['train_best']}`；验证集选择：`{result['selection']['valid_best']}`。",
        "",
        "### 选中权重的最终测试",
        "",
    ]
    lines += metric_table(selected["results"])
    lines += [
        "",
        f"- 最终测试平均 Rank IC：**{test['average_ic']}**；",
        f"- IC 的 bootstrap 95% 区间：**[{boot['low']}, {boot['high']}]**；",
        f"- Q5 与等权基准的累计收益差：**{test['top_cumulative_pct'] - test['benchmark_cumulative_pct']:+.2f} 个百分点**。",
        "",
        "### 最终测试逐期",
        "",
        "| 日期 | 样本数 | Rank IC | Q1 | Q5 | 基准 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in test["periods"]:
        ic_text = "—" if row["ic"] is None else f"{row['ic']:.3f}"
        lines.append(f"| {row['date']} | {row['n']} | {ic_text} | {row['q1']}% | {row['q5']}% | {row['benchmark']}% |")
    ic = test["average_ic"]
    if ic is None:
        verdict = "样本不足，无法判断。"
    elif ic >= 0.03 and test["icir"] is not None and test["icir"] >= 0.3:
        verdict = "样本外仍观察到一定正向区分度，但样本很短，不能外推。"
    elif ic <= -0.03:
        verdict = "样本外呈反向区分度，说明规则不稳定。"
    else:
        verdict = "样本外没有观察到稳定区分度。"
    lines += [
        "",
        "## 结论",
        "",
        f"- {verdict}",
        "- 训练/验证/测试的方向不一致：训练和验证为负，测试点估计为正；这更像样本波动，而不是稳定因子。",
        "- 最终测试只有约 10 个月，bootstrap 区间很宽；不能据此声称评分有效或无效。",
        "- **测试集只应使用一次**。本次开发/调试报告时已经查看过测试结果，因此它对后续修改不再构成严格盲测；改规则后必须使用新的未来数据。",
        "",
        "## 局限",
        "",
        "- 股票池是当前成交额前 60 只，存在幸存者偏差；历史成分没有重建。",
        "- 只验证技术分组，财务分组没有 point-in-time 数据，未纳入。",
        "- 20 日收益重叠，bootstrap 未做 block 处理，置信区间偏乐观。",
        "- 没有考虑涨跌停、停牌、冲击成本、容量和真实成交。",
        "- 33 个月的总样本对“训练+验证+测试”来说偏短，统计功效有限。",
        "- 这份测试集在开发过程中已被查看，不再是严格盲测；后续调参需要新的 holdout。",
        "",
        "## 复现",
        "",
        "```bash",
        "python analysis/technical_score_backtest.py --limit 60",
        "python analysis/out_of_sample_validation.py",
        "```",
        "",
        f"原始结果：`{RESULT_PATH.relative_to(ROOT).as_posix()}`",
        "",
    ]
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
