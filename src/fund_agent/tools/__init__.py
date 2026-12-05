"""LangChain tools exposed to the A-share research agent."""

from .announcement_tools import get_announcement_text, get_company_announcements
from .news_tools import get_stock_news
from .fuyao_tools import (
    get_a_share_financial_indicators,
    get_a_share_financials,
    get_a_share_history,
    get_a_share_snapshot,
    get_a_share_trading_days,
    get_anomaly_analysis_stock,
    get_hot_stock_list,
    get_hot_stock_rank_trend,
    get_index_constituents,
    get_index_history,
    get_index_snapshot,
    get_limit_up_pool,
    get_market_overview,
    get_skyrocket_list,
    get_stock_analysis,
    list_ths_indexes,
    search_a_share_ticker,
)

ALL_TOOLS = [
    search_a_share_ticker,
    get_stock_news,
    get_company_announcements,
    get_announcement_text,
    get_a_share_snapshot,
    get_a_share_history,
    get_a_share_financials,
    get_a_share_financial_indicators,
    get_a_share_trading_days,
    list_ths_indexes,
    get_index_constituents,
    get_index_snapshot,
    get_index_history,
    get_limit_up_pool,
    get_hot_stock_list,
    get_skyrocket_list,
    get_hot_stock_rank_trend,
    get_anomaly_analysis_stock,
    get_market_overview,
    get_stock_analysis,
]

__all__ = ["ALL_TOOLS", *[tool.name for tool in ALL_TOOLS]]
