"""Public Eastmoney news search, normalized for the research agent.

The endpoint is a public JSONP search endpoint, not an authenticated API. It is
used with a short cache, a page-size cap and retries; results are titles and
short summaries with links back to the source, never a claim of full-text access.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from html import unescape
from urllib.parse import urlsplit

import httpx
from langchain_core.tools import tool

from ..cache import cache
from ..services.sentiment import aggregate, score_text

SEARCH_API = "https://search-api-web.eastmoney.com/search/jsonp"
SEARCH_PAGE = "https://so.eastmoney.com/news/s"
SHANGHAI = timezone(timedelta(hours=8))
SOURCE = "东方财富"
CACHE_TTL_SECONDS = 600
RETRY_DELAYS = (0.3, 0.8)
CALLBACK = "jQuery35101792940631092459_1764599530165"


def _clean(value: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", "", str(value)))
    return re.sub(r"\s+", " ", text).strip()


def _news_url(code: str) -> str | None:
    url = urlsplit(f"https://finance.eastmoney.com/a/{code}.html")
    if url.netloc != "finance.eastmoney.com" or not url.path.endswith(".html"):
        return None
    return url.geturl()


def _request_json(client: httpx.Client, params: dict) -> dict:
    last_error: Exception | None = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            response = client.get(SEARCH_API, params=params)
            if response.status_code in {429, 500, 502, 503, 504} and attempt < len(RETRY_DELAYS):
                time.sleep(RETRY_DELAYS[attempt])
                continue
            response.raise_for_status()
            text = response.text.strip()
            start = text.find("(")
            end = text.rfind(")")
            if start < 0 or end <= start:
                raise ValueError("unexpected JSONP payload")
            return json.loads(text[start + 1:end])
        except httpx.HTTPStatusError as exc:
            last_error = exc
            if exc.response.status_code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == len(RETRY_DELAYS):
                raise
        except httpx.TransportError as exc:
            last_error = exc
            if attempt == len(RETRY_DELAYS):
                raise
            time.sleep(RETRY_DELAYS[attempt])
    raise last_error or RuntimeError("news request failed")


@tool
def get_stock_news(
    thscode: str,
    days: int = 30,
    page: int = 1,
    limit: int = 10,
) -> dict:
    """查询个股近期公开新闻，返回标题、摘要、发布时间、来源和原文链接。

    用户问“最近新闻/消息/发生了什么”时必须先调用本工具，不能用行情代替。
    数据来自东方财富公开搜索页，只返回标题和短摘要，不保证全文；
    默认最近 30 天，page 最大 5，limit 最大 20。新闻情绪是词典基线，
    只用于排序和汇总，不代表价格方向；同期新闻不等于涨跌原因。
    """
    thscode = thscode.strip().upper()
    match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ))?", thscode)
    result = {
        "source": SOURCE,
        "source_url": SEARCH_PAGE,
        "thscode": thscode,
        "causality": "not_inferred",
    }
    if not match:
        return {**result, "error": "请输入六位 A 股代码或带 .SH/.SZ 后缀的代码"}
    code = match.group(1)
    result["thscode"] = f"{code}.{match.group(2) or ('SH' if code.startswith('6') else 'SZ')}"
    if not 1 <= days <= 90 or not 1 <= page <= 5 or not 1 <= limit <= 20:
        return {**result, "error": "days 必须为 1–90，page 必须为 1–5，limit 必须为 1–20"}

    cache_key = cache.make_key("news", code, page, limit, days)
    cached = cache.get_sync(cache_key)
    if isinstance(cached, dict):
        return {**cached, "cache_hit": True}

    cutoff = datetime.now(SHANGHAI) - timedelta(days=days)
    inner = {
        "uid": "",
        "keyword": code,
        "type": ["cmsArticleWebOld"],
        "client": "web",
        "clientType": "web",
        "clientVersion": "curr",
        "param": {
            "cmsArticleWebOld": {
                "searchScope": "default",
                "sort": "default",
                "pageIndex": page,
                "pageSize": limit,
                "preTag": "<em>",
                "postTag": "</em>",
            }
        },
    }
    params = {
        "cb": CALLBACK,
        "param": json.dumps(inner, ensure_ascii=False),
        "_": str(int(time.time() * 1000)),
    }
    try:
        with httpx.Client(
            timeout=10,
            headers={
                "Accept": "*/*",
                "Referer": f"{SEARCH_PAGE}?keyword={code}",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
                ),
            },
        ) as client:
            payload = _request_json(client, params)
    except httpx.HTTPError:
        return {**result, "error": "新闻搜索请求失败，请稍后重试或打开东方财富搜索页"}
    except (ValueError, KeyError, TypeError, OSError):
        return {**result, "error": "新闻搜索结果格式异常，未能确认查询结果"}

    rows = (payload.get("result") or {}).get("cmsArticleWebOld") or []
    if not isinstance(rows, list):
        return {**result, "error": "新闻搜索结果格式异常，未能确认查询结果"}

    items = []
    seen = set()
    for row in rows:
        published_at = str(row.get("date") or "").strip()
        try:
            published = datetime.strptime(published_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=SHANGHAI)
        except ValueError:
            continue
        if published < cutoff:
            continue
        title = _clean(row.get("title") or "")
        content = _clean(row.get("content") or "")
        url = _news_url(str(row.get("code") or ""))
        if not title or not url or url in seen:
            continue
        seen.add(url)
        sentiment = score_text(title, content)
        items.append(
            {
                "title": title,
                "summary": content[:300],
                "published_at": published.isoformat(timespec="seconds"),
                "source_name": _clean(row.get("mediaName") or ""),
                "url": url,
                "sentiment": sentiment,
            }
        )

    total = int(payload.get("hitsTotal") or 0)
    final = {
        **result,
        "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        "as_of": max((item["published_at"] for item in items), default=None),
        "items": items,
        "has_more": page * limit < total,
        "sentiment": aggregate(items),
        "cache_hit": False,
    }
    cache.set_sync(cache_key, final, CACHE_TTL_SECONDS)
    return final
