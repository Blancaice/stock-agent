"""FastAPI entrypoint for the A-share research application."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import storage
from .agents.graph import get_market_agent, query_market_with_audit
from .cache import cache
from .cache_policy import policy
from .cache_policy import POLICIES
from .config import settings
from .data_sources.fuyao_source import FuyaoDataSource
from .services.financial_analysis import build_financial_summary
from .services.market_overview import MAJOR_INDEXES, build_concept_ranking, build_market_overview
from .services.research_report import build_research_report
from .services.stock_analysis import build_stock_analysis

logger = logging.getLogger(__name__)
fuyao = FuyaoDataSource()


class UpstreamDataError(RuntimeError):
    """Raised when a loader cannot produce a cacheable result."""

    def __init__(self, message: str, details: Optional[dict] = None):
        super().__init__(message)
        self.details = details or {}


def clean_nan(value):
    if isinstance(value, dict):
        return {key: clean_nan(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean_nan(item) for item in value]
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


@asynccontextmanager
async def lifespan(app: FastAPI):
    await cache.init()
    await asyncio.to_thread(storage.init_db)
    if settings.OPENAI_API_KEY:
        get_market_agent()
    if fuyao.is_available():
        asyncio.create_task(_warm_overview())
    logger.info("A-share research API started")
    yield
    await cache.close()


async def _warm_overview():
    """Warm the dashboard snapshot in the background so the first page load is cheap."""
    await asyncio.sleep(2)
    try:
        started = time.perf_counter()
        await get_market_overview(refresh=False)
        logger.info("market overview warmed in %.1fs", time.perf_counter() - started)
    except Exception as exc:  # pragma: no cover - best-effort warmup
        logger.warning("market overview warmup failed: %s", exc)


app = FastAPI(title="A-Share Research API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1)


class TickerSearchRequest(BaseModel):
    keyword: str = Field(min_length=1)
    asset_type: Optional[str] = "a-share"
    limit: int = Field(default=10, ge=1, le=50)


class SnapshotRequest(BaseModel):
    thscodes: str = Field(min_length=1)


class HistoryRequest(BaseModel):
    thscode: str = Field(min_length=1)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    adjust: str = "forward"


class FinancialsRequest(BaseModel):
    thscode: str = Field(min_length=1)
    statement: str = "income"
    period: str = "annual"
    limit: int = Field(default=4, ge=1, le=20)


class ResearchReportRequest(BaseModel):
    thscode: str = Field(min_length=1)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    period: str = "quarterly"
    limit: int = Field(default=8, ge=1, le=20)


class IndexListRequest(BaseModel):
    tag: str = "cn_concept"


class IndexConstituentsRequest(BaseModel):
    thscode: str = Field(min_length=1)


class IndexHistoryRequest(BaseModel):
    thscode: str = Field(min_length=1)
    start_date: str
    end_date: str


class SpecialRankingRequest(BaseModel):
    period: str = "hour"
    limit: int = Field(default=30, ge=1, le=100)


class HotStockTrendRequest(BaseModel):
    thscode: str
    start_date: str
    end_date: str


class AnomalyStockRequest(BaseModel):
    thscodes: str = Field(min_length=1)


class WatchlistRequest(BaseModel):
    codes: list[str] = Field(default_factory=list, max_length=100)


class StockAnalysisRequest(BaseModel):
    thscode: str = Field(min_length=1)
    name: Optional[str] = None
    period: str = "quarterly"
    limit: int = Field(default=8, ge=1, le=20)


async def _call(method, *args, cache_name: Optional[str] = None, cache_args: tuple = (), **kwargs):
    cache_policy = policy(cache_name) if cache_name else None
    key = cache.make_key("a-share", cache_policy.name, *cache_args) if cache_policy else None
    if key:
        cached = await asyncio.to_thread(cache.get_sync, key)
        if cached is not None:
            cached.setdefault("_cache", {"status": "hit", "ttl_seconds": cache_policy.ttl_seconds})
            return clean_nan(cached)
    result = clean_nan(await asyncio.to_thread(method, *args, **kwargs))
    if key and isinstance(result, dict) and "error" not in result:
        await asyncio.to_thread(cache.set_sync, key, result, cache_policy.ttl_seconds)
        result["_cache"] = {"status": "miss", "ttl_seconds": cache_policy.ttl_seconds}
    return result


@app.get("/")
async def root():
    return {"message": "A 股研究 API", "version": app.version, "docs": "/docs"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/data-sources/status")
async def data_sources_status():
    try:
        from .tools import ALL_TOOLS
        tool_count = len(ALL_TOOLS)
    except Exception:
        tool_count = 0
    cache_stats = await asyncio.to_thread(cache.stats)
    try:
        database = {"enabled": True, **await asyncio.to_thread(storage.db_info)}
    except Exception as exc:
        database = {"enabled": False, "backend": "unknown", "error": str(exc)}
    return {
        "fuyao": {
            "enabled": fuyao.is_available(),
            "api_key_configured": bool(fuyao.api_key),
            "base_url": fuyao.base_url,
            "purpose": "A 股行情、财务、指数和特色市场数据",
        },
        "cache": {
            **cache_stats,
            "configured": settings.CACHE_ENABLED,
            "local_memory": cache.local_enabled,
            "policies": {name: item.ttl_seconds for name, item in POLICIES.items()},
        },
        "database": database,
        "agent": {"tool_count": tool_count},
    }


@app.post("/chat")
async def chat(request: ChatRequest):
    if not settings.OPENAI_API_KEY:
        return {"success": False, "error": "OPENAI_API_KEY 未配置"}
    try:
        result = await query_market_with_audit(request.question)
        return {"success": True, **result, "question": request.question}
    except Exception as exc:
        logger.exception("market agent failed")
        return {"success": False, "error_type": type(exc).__name__, "error": str(exc)}


@app.post("/market/tickers/search")
async def search_market_ticker(request: TickerSearchRequest):
    return await _call(fuyao.search_tickers, request.keyword, request.asset_type, request.limit)


@app.post("/market/a-share/snapshot")
async def get_a_share_snapshot(request: SnapshotRequest):
    return await _call(fuyao.get_a_share_snapshot, request.thscodes, cache_name="snapshot", cache_args=(request.thscodes,))


@app.post("/market/a-share/history")
async def get_a_share_history(request: HistoryRequest):
    return await _call(
        fuyao.get_a_share_history,
        request.thscode,
        start=request.start_date,
        end=request.end_date,
        adjust=request.adjust,
        cache_name="history",
        cache_args=(request.thscode, request.start_date, request.end_date, request.adjust),
    )


@app.post("/market/a-share/financials")
async def get_a_share_financials(request: FinancialsRequest):
    return await _call(fuyao.get_financials, request.thscode, request.statement, request.period, request.limit, cache_name="financials", cache_args=(request.thscode, request.statement, request.period, request.limit))


@app.post("/market/a-share/financial-summary")
async def get_a_share_financial_summary(request: FinancialsRequest):
    payloads = await asyncio.gather(
        _call(fuyao.get_financials, request.thscode, "income", request.period, request.limit, cache_name="financials", cache_args=(request.thscode, "income", request.period, request.limit)),
        _call(fuyao.get_financials, request.thscode, "balance", request.period, request.limit, cache_name="financials", cache_args=(request.thscode, "balance", request.period, request.limit)),
        _call(fuyao.get_financials, request.thscode, "cashflow", request.period, request.limit, cache_name="financials", cache_args=(request.thscode, "cashflow", request.period, request.limit)),
    )
    summary = build_financial_summary(dict(zip(("income", "balance", "cashflow"), payloads)))
    summary["_cache"] = {"status": "composed", "ttl_seconds": policy("financial_summary").ttl_seconds}
    return clean_nan(summary)


@app.post("/market/a-share/research-report")
async def get_a_share_research_report(request: ResearchReportRequest):
    end_date = request.end_date or date.today().isoformat()
    start_date = request.start_date or (date.today() - timedelta(days=380)).isoformat()
    snapshot, history, financials = await asyncio.gather(
        _call(fuyao.get_a_share_snapshot, request.thscode, cache_name="snapshot", cache_args=(request.thscode,)),
        _call(fuyao.get_a_share_history, request.thscode, start=start_date, end=end_date, adjust="forward", cache_name="history", cache_args=(request.thscode, start_date, end_date, "forward")),
        get_a_share_financial_summary(FinancialsRequest(thscode=request.thscode, period=request.period, limit=request.limit)),
    )
    if any(isinstance(payload, dict) and payload.get("error") for payload in (snapshot, history, financials)):
        return clean_nan({"error": "研究报告所需数据未能完整获取", "details": {"snapshot": snapshot, "history": history, "financials": financials}})
    return clean_nan(build_research_report(request.thscode, snapshot, history, financials))


@app.post("/market/a-share/financial-indicators")
async def get_a_share_financial_indicators(request: FinancialsRequest):
    return await _call(fuyao.get_financial_indicators, request.thscode, request.period, request.limit, cache_name="financials", cache_args=(request.thscode, "indicators", request.period, request.limit))


@app.get("/market/a-share/trading-days")
async def get_a_share_trading_days():
    return await _call(fuyao.get_trading_days)


@app.post("/market/index/list")
async def list_market_indexes(request: IndexListRequest):
    return await _call(fuyao.list_ths_indexes, request.tag)


@app.post("/market/index/constituents")
async def get_market_index_constituents(request: IndexConstituentsRequest):
    return await _call(fuyao.get_index_constituents, request.thscode, cache_name="index", cache_args=("constituents", request.thscode))


@app.post("/market/index/snapshot")
async def get_market_index_snapshot(request: SnapshotRequest):
    return await _call(fuyao.get_index_snapshot, request.thscodes, cache_name="snapshot", cache_args=("index", request.thscodes))


@app.post("/market/index/history")
async def get_market_index_history(request: IndexHistoryRequest):
    return await _call(fuyao.get_index_history, request.thscode, request.start_date, request.end_date, cache_name="history", cache_args=("index", request.thscode, request.start_date, request.end_date))


@app.post("/market/a-share/hot-stock")
async def get_a_share_hot_stock(request: SpecialRankingRequest):
    return await _call(fuyao.get_hot_stock_list, request.period, request.limit, cache_name="special", cache_args=("hot", request.period, request.limit))


@app.post("/market/a-share/skyrocket")
async def get_a_share_skyrocket(request: SpecialRankingRequest):
    return await _call(fuyao.get_skyrocket_list, request.period, cache_name="special", cache_args=("sky", request.period))


@app.post("/market/a-share/hot-stock-trend")
async def get_a_share_hot_stock_trend(request: HotStockTrendRequest):
    return await _call(fuyao.get_hot_stock_rank_trend, request.thscode, request.start_date, request.end_date)


@app.post("/market/a-share/anomaly-analysis-stock")
async def get_a_share_anomaly_analysis_stock(request: AnomalyStockRequest):
    return await _call(fuyao.get_anomaly_analysis_stock, request.thscodes)


@app.post("/market/a-share/limit-up-pool")
async def get_limit_up_pool(request: SpecialRankingRequest):
    return await _call(fuyao.get_limit_up_pool, page=1, size=request.limit)


def _payload_rows(payload: dict | None) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    for key in ("item", "items", "rows", "data"):
        value = payload.get(key)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
    return []


@app.get("/market/overview")
async def get_market_overview(refresh: bool = False):
    """One aggregated market dashboard: index tape, breadth, movers and sectors."""
    policy_item = policy("overview")
    cache_key = cache.make_key("a-share", "overview", date.today().isoformat())

    async def load() -> dict:
        return await _build_overview()

    result, source = await cache.get_or_load(
        cache_key,
        policy_item.ttl_seconds,
        load,
        force=refresh,
    )
    result["_cache"] = {
        "status": "hit" if source == "cache" else "miss",
        "ttl_seconds": policy_item.ttl_seconds,
    }
    return clean_nan(result)


async def _build_overview() -> dict:
    started = time.perf_counter()
    market_snapshot, tickers, index_snapshot, index_tickers, concept_catalog = await asyncio.gather(
        _call(fuyao.get_a_share_market_snapshot, cache_name="overview", cache_args=("market",)),
        _call(fuyao.list_tickers, "a-share", 10000, cache_name="index", cache_args=("tickers", "a-share")),
        _call(fuyao.get_index_snapshot, ",".join(code for code, _ in MAJOR_INDEXES), cache_name="overview", cache_args=("indices",)),
        _call(fuyao.list_tickers, "a-share-index", 10000, cache_name="index", cache_args=("tickers", "a-share-index")),
        _call(fuyao.list_ths_indexes, "cn_concept", cache_name="index", cache_args=("concept-catalog",)),
    )

    concept_codes = [str(row.get("thscode")) for row in _payload_rows(concept_catalog) if row.get("thscode")]
    end = date.today()
    start = end - timedelta(days=70)
    history_tasks = [
        _call(
            fuyao.get_index_history,
            code,
            start.isoformat(),
            end.isoformat(),
            cache_name="history",
            cache_args=("index", code, start.isoformat(), end.isoformat()),
        )
        for code, _ in MAJOR_INDEXES
    ]
    concept_snapshot, hot_stocks, limit_up, *index_histories = await asyncio.gather(
        _call(fuyao.get_index_snapshot, ",".join(concept_codes), cache_name="overview", cache_args=("concepts",)),
        _call(fuyao.get_hot_stock_list, "day", 30, cache_name="special", cache_args=("hot", "day", 30)),
        _call(fuyao.get_limit_up_pool, page=1, size=100, cache_name="special", cache_args=("limit-up", 1, 100)),
        *history_tasks,
    )

    result = build_market_overview(
        snapshot=market_snapshot,
        tickers=tickers,
        index_snapshot=index_snapshot,
        index_tickers=index_tickers,
        index_histories={code: payload for (code, _), payload in zip(MAJOR_INDEXES, index_histories)},
        concept_catalog=concept_catalog,
        concept_snapshot=concept_snapshot,
        hot_stocks=hot_stocks,
        limit_up_pool=limit_up,
    )
    logger.info("market overview built in %.1fs", time.perf_counter() - started)
    return result


@app.get("/market/concepts/ranking")
async def get_concept_ranking(refresh: bool = False):
    """All THS concept indexes ranked by current change, for the sector map."""
    policy_item = policy("overview")
    cache_key = cache.make_key("a-share", "concept-ranking", date.today().isoformat())

    async def load() -> dict:
        catalog = await _call(fuyao.list_ths_indexes, "cn_concept", cache_name="index", cache_args=("concept-catalog",))
        codes = [str(row.get("thscode")) for row in _payload_rows(catalog) if row.get("thscode")]
        snapshot = await _call(fuyao.get_index_snapshot, ",".join(codes), cache_name="overview", cache_args=("concepts",))
        ranking = build_concept_ranking(catalog, snapshot, top_n=1000, bottom_n=0)
        return {
            "as_of": (snapshot or {}).get("timestamp"),
            "source": "Fuyao/HiThink",
            "total": ranking["total"],
            "median_change_pct": ranking["median_change_pct"],
            "items": ranking["top"],
            "warnings": [] if ranking["total"] else ["概念指数行情为空，请稍后重试。"],
        }

    result, source = await cache.get_or_load(
        cache_key,
        policy_item.ttl_seconds,
        load,
        force=refresh,
    )
    result["_cache"] = {
        "status": "hit" if source == "cache" else "miss",
        "ttl_seconds": policy_item.ttl_seconds,
    }
    return clean_nan(result)


@app.post("/market/a-share/analysis")
async def get_stock_analysis(request: StockAnalysisRequest):
    """Rule-based technical + financial analysis with explicit evidence."""
    policy_item = policy("analysis")
    cache_key = cache.make_key(
        "a-share",
        "analysis",
        request.thscode,
        request.period,
        request.limit,
        request.name or "",
    )

    async def load() -> dict:
        end = date.today()
        start = end - timedelta(days=400)
        snapshot, history, summary = await asyncio.gather(
            _call(fuyao.get_a_share_snapshot, request.thscode, cache_name="snapshot", cache_args=(request.thscode,)),
            _call(
                fuyao.get_a_share_history,
                request.thscode,
                start=start.isoformat(),
                end=end.isoformat(),
                adjust="forward",
                cache_name="history",
                cache_args=(request.thscode, start.isoformat(), end.isoformat(), "forward"),
            ),
            get_a_share_financial_summary(FinancialsRequest(thscode=request.thscode, period=request.period, limit=request.limit)),
        )
        if isinstance(snapshot, dict) and snapshot.get("error") and isinstance(history, dict) and history.get("error"):
            raise UpstreamDataError(
                "行情与历史数据均未获取，无法生成分析",
                {"snapshot": snapshot, "history": history},
            )
        result = build_stock_analysis(request.thscode, request.name, snapshot, history, summary)
        result["evidence"] = {
            "source": "Fuyao/HiThink",
            "history_points": len(_payload_rows(history)),
            "financial_periods": len(summary.get("rows") or []),
            "snapshot_time": (snapshot or {}).get("timestamp") if isinstance(snapshot, dict) else None,
        }
        return result

    try:
        result, source = await cache.get_or_load(
            cache_key,
            policy_item.ttl_seconds,
            load,
        )
    except UpstreamDataError as exc:
        # Do not cache failures: a transient upstream outage should not poison
        # the analysis endpoint for the whole TTL.
        return clean_nan({"error": str(exc), "details": exc.details})
    result["_cache"] = {
        "status": "hit" if source == "cache" else "miss",
        "ttl_seconds": policy_item.ttl_seconds,
    }
    return clean_nan(result)


@app.get("/user/watchlist/stock")
async def get_stock_watchlist():
    return {"kind": "stock", "codes": await asyncio.to_thread(storage.get_watchlist, "stock")}


@app.put("/user/watchlist/stock")
async def put_stock_watchlist(request: WatchlistRequest):
    codes = await asyncio.to_thread(storage.set_watchlist, "stock", request.codes)
    return {"kind": "stock", "codes": codes}


def main():
    import uvicorn
    uvicorn.run("fund_agent.api:app", host="0.0.0.0", port=8003, reload=True)
