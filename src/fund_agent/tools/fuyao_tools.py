"""A-share LangChain tools backed by Fuyao / HiThink REST APIs."""

import time
from datetime import date, timedelta
from typing import Optional

from langchain_core.tools import tool

from ..data_sources.fuyao_source import FuyaoDataSource
from ..services.financial_analysis import build_financial_summary
from ..services.market_overview import MAJOR_INDEXES, build_market_overview
from ..services.stock_analysis import build_stock_analysis

_source = FuyaoDataSource()
_cache: dict[str, tuple[float, dict]] = {}


def _memo(key: str, ttl: int, factory):
    """Tiny TTL memo so repeated agent tool calls stay within one turn cheap."""
    item = _cache.get(key)
    if item and item[0] > time.monotonic():
        return item[1]
    value = factory()
    _cache[key] = (time.monotonic() + ttl, value)
    return value


@tool
def search_a_share_ticker(keyword: str, asset_type: Optional[str] = "a-share", limit: int = 10) -> dict:
    """搜索 A 股股票或指数，返回 thscode。输入名称、代码或简称时使用。"""
    return _source.search_tickers(keyword, asset_type=asset_type, limit=min(max(limit, 1), 50))


@tool
def get_a_share_snapshot(thscodes: str) -> dict:
    """获取一个或多个 A 股标的的行情快照。"""
    return _source.get_a_share_snapshot(thscodes=thscodes)


@tool
def get_a_share_history(
    thscode: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    adjust: str = "forward",
) -> dict:
    """获取 A 股历史日线；日期格式为 YYYY-MM-DD。"""
    end_date = end_date or date.today().isoformat()
    start_date = start_date or (date.today() - timedelta(days=365)).isoformat()
    return _source.get_a_share_history(thscode, start=start_date, end=end_date, adjust=adjust)


@tool
def get_a_share_financials(
    thscode: str,
    statement: str = "income",
    period: str = "annual",
    limit: int = 4,
) -> dict:
    """获取 A 股利润表、资产负债表或现金流量表。"""
    return _source.get_financials(thscode=thscode, statement=statement, period=period, limit=limit)


@tool
def get_a_share_financial_indicators(thscode: str, period: str = "annual", limit: int = 4) -> dict:
    """获取 A 股财务指标。"""
    return _source.get_financial_indicators(thscode=thscode, period=period, limit=limit)


@tool
def get_a_share_trading_days() -> dict:
    """获取近一年 A 股交易日历。"""
    return _source.get_trading_days()


@tool
def list_ths_indexes(tag: str = "cn_concept") -> dict:
    """获取同花顺行业、地域或概念指数目录。"""
    return _source.list_ths_indexes(tag=tag)


@tool
def get_index_constituents(thscode: str) -> dict:
    """获取指数或板块成分股。"""
    return _source.get_index_constituents(thscode)


@tool
def get_index_snapshot(thscodes: str) -> dict:
    """获取指数或板块行情快照。"""
    return _source.get_index_snapshot(thscodes)


@tool
def get_limit_up_pool(page: int = 1, size: int = 50) -> dict:
    """获取涨停股票池。"""
    return _source.get_limit_up_pool(page=page, size=min(max(size, 1), 100))


@tool
def get_index_history(thscode: str, start_date: str, end_date: str) -> dict:
    """获取指数或板块的历史日线，日期格式 YYYY-MM-DD。"""
    return _source.get_index_history(thscode, start_date, end_date)


@tool
def get_hot_stock_list(period: str = "day", limit: int = 30) -> dict:
    """获取同花顺热股榜。period 取 day（24 小时）或 hour（小时榜）。"""
    return _source.get_hot_stock_list(period, min(max(limit, 1), 100))


@tool
def get_skyrocket_list(period: str = "day") -> dict:
    """获取飙升榜。period 取 day 或 hour。"""
    return _source.get_skyrocket_list(period)


@tool
def get_hot_stock_rank_trend(thscode: str, start_date: str, end_date: str) -> dict:
    """获取单只股票的热榜排名轨迹，日期格式 YYYY-MM-DD，跨度建议不超过 60 天。"""
    return _source.get_hot_stock_rank_trend(thscode, start_date, end_date)


@tool
def get_anomaly_analysis_stock(thscodes: str) -> dict:
    """获取一只或多只股票的当日异动分析（today-only），thscodes 逗号分隔。"""
    return _source.get_anomaly_analysis_stock(thscodes)


@tool
def get_market_overview() -> dict:
    """获取当前市场总览：主要指数、涨跌家数、涨跌分布、涨跌榜、活跃股、热股和涨停池。

    回答“今天大盘怎么样”“市场情绪如何”“哪些股票在涨”这类问题时必须调用。
    """

    def collect() -> dict:
        snapshot = _source.get_a_share_market_snapshot()
        tickers = _source.list_tickers("a-share", 10000)
        index_snapshot = _source.get_index_snapshot(",".join(code for code, _ in MAJOR_INDEXES))
        index_tickers = _source.list_tickers("a-share-index", 10000)
        hot = _source.get_hot_stock_list("day", 30)
        pool = _source.get_limit_up_pool(page=1, size=100)
        overview = build_market_overview(
            snapshot=snapshot,
            tickers=tickers,
            index_snapshot=index_snapshot,
            index_tickers=index_tickers,
            index_histories={},
            concept_catalog={},
            concept_snapshot={},
            hot_stocks=hot,
            limit_up_pool=pool,
        )
        return {
            key: overview[key]
            for key in (
                "as_of",
                "indices",
                "breadth",
                "distribution",
                "gainers",
                "losers",
                "active",
                "hot_stocks",
                "limit_up_pool",
                "warnings",
                "disclaimer",
            )
        }

    return _memo("market-overview", 45, collect)


@tool
def get_stock_analysis(thscode: str, name: Optional[str] = None) -> dict:
    """对单只 A 股做规则化研究分析：均线结构、动量、波动回撤、财务质量、风险提示。

    用户要求“分析”“给出研究结论/建议”时必须先取行情与财报再调用本工具。分析不构成投资建议。
    """

    def collect() -> dict:
        end = date.today()
        start = end - timedelta(days=400)
        snapshot = _source.get_a_share_snapshot(thscodes=thscode)
        history = _source.get_a_share_history(thscode, start=start.isoformat(), end=end.isoformat(), adjust="forward")
        summary = build_financial_summary(
            {
                name: _source.get_financials(thscode, name, "quarterly", 8)
                for name in ("income", "balance", "cashflow")
            }
        )
        return build_stock_analysis(thscode, name, snapshot, history, summary)

    return _memo(f"analysis:{thscode}", 300, collect)
