"""On-demand access to the public CNINFO announcement search page."""

import re
import time
from datetime import date, datetime, timedelta, timezone
from html import unescape
from io import BytesIO
from urllib.parse import urljoin, urlsplit

import httpx
from langchain_core.tools import tool
from pypdf import PdfReader

from ..cache import cache

BASE = "https://www.cninfo.com.cn"
SEARCH_PAGE = f"{BASE}/new/fulltextSearch"
SHANGHAI = timezone(timedelta(hours=8))
SOURCE = "巨潮资讯网"
CACHE_TTL_SECONDS = 600
TEXT_CACHE_TTL_SECONDS = 86400
RETRY_DELAYS = (0.3, 0.8)
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 30


def _document_url(value: str) -> str:
    url = urlsplit(urljoin("https://static.cninfo.com.cn/", value))
    if (
        url.scheme not in {"http", "https"}
        or url.netloc not in {"static.cninfo.com.cn", "www.cninfo.com.cn"}
        or not url.path.lower().endswith(".pdf")
    ):
        raise ValueError("unexpected announcement attachment")
    return url._replace(scheme="https").geturl()


def _clean_title(value: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", "", str(value)))
    return re.sub(r"\s+", " ", text).strip()


def _request_json(client: httpx.Client, method: str, url: str, **kwargs) -> dict:
    """Retry transport errors and transient 429/5xx responses."""
    last_error: Exception | None = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            response = client.request(method, url, **kwargs)
            if response.status_code in {429, 500, 502, 503, 504} and attempt < len(RETRY_DELAYS):
                time.sleep(RETRY_DELAYS[attempt])
                continue
            response.raise_for_status()
            return response.json()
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
    raise last_error or RuntimeError("announcement request failed")


@tool
def get_company_announcements(
    thscode: str,
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    limit: int = 10,
) -> dict:
    """查询沪深 A 股公司公告，返回标题、披露日期和官方 PDF 原文链接。

    用户问“公告/披露/业绩预告/减持/问询”时必须先调用本工具。
    用于查询业绩预告、减持、问询等公司公告，或核对行情异动附近的公开披露。
    thscode 为六位代码或带 .SH/.SZ 后缀的代码。日期用 YYYY-MM-DD，
    默认最近 30 天。has_more 为真时可传下一页。仅返回公告索引，不读取 PDF 正文。
    published_at 为空时，不能判断公告在当日涨跌之前是否已经发布。
    causality 固定为 not_inferred：同期公告不等于涨跌原因。
    """
    thscode = thscode.strip().upper()
    result = {
        "source": SOURCE,
        "source_url": SEARCH_PAGE,
        "thscode": thscode,
        "causality": "not_inferred",
    }
    match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ))?", thscode)
    if not match:
        return {**result, "error": "请输入沪深 A 股六位代码或带 .SH/.SZ 后缀的代码"}
    code, market = match.groups()
    market = market or ("SH" if code.startswith("6") else "SZ")
    if not (code.startswith("6") if market == "SH" else code.startswith(("0", "3"))):
        return {**result, "error": "仅支持沪深 A 股公司公告，请核对代码与市场"}
    result["thscode"] = f"{code}.{market}"

    try:
        end = date.fromisoformat(end_date) if end_date else datetime.now(SHANGHAI).date()
        start = date.fromisoformat(start_date) if start_date else end - timedelta(days=29)
        if not 0 <= (end - start).days <= 365:
            raise ValueError
    except (ValueError, OverflowError):
        return {**result, "error": "日期范围无效，请使用 YYYY-MM-DD，跨度不超过 365 天"}
    if not 1 <= page <= 100 or not 1 <= limit <= 30:
        return {**result, "error": "page 必须为 1–100，limit 必须为 1–30"}

    column = {"SH": "sse", "SZ": "szse"}[market]
    result.update(start_date=start.isoformat(), end_date=end.isoformat(), page=page)
    cache_key = cache.make_key(
        "announcements", code, market, start.isoformat(), end.isoformat(), page, limit
    )
    cached = cache.get_sync(cache_key)
    if isinstance(cached, dict):
        return {**cached, "cache_hit": True}
    try:
        with httpx.Client(timeout=8, headers={"Referer": SEARCH_PAGE, "Accept": "application/json"}) as client:
            directory = _request_json(client, "GET", f"{BASE}/new/data/szse_stock.json")["stockList"]
            org_ids = {row["orgId"] for row in directory if row["code"] == code and row.get("orgId")}
            if len(org_ids) != 1:
                return {**result, "error": "巨潮资讯证券目录未能唯一匹配该股票"}
            org_id = org_ids.pop()
            payload = _request_json(
                client,
                "POST",
                f"{BASE}/new/hisAnnouncement/query",
                data={
                    "pageNum": page, "pageSize": limit, "column": column,
                    "tabName": "fulltext", "stock": f"{code},{org_id}",
                    "seDate": f"{start.isoformat()}~{end.isoformat()}",
                    "searchkey": "", "category": "", "plate": "", "secid": "",
                    "trade": "", "sortName": "", "sortType": "", "isHLtitle": "false",
                },
            )

        rows = payload["announcements"]
        total = payload.get("totalAnnouncement", payload.get("totalRecordNum"))
        if rows is None and total in (0, "0"):
            rows = []
        if not isinstance(rows, list):
            raise ValueError("unexpected announcement list")

        items = []
        for row in rows:
            if row["secCode"] != code:
                raise ValueError("unexpected security code")
            disclosure_date = datetime.fromtimestamp(
                int(row["announcementTime"]) / 1000, SHANGHAI
            ).date()
            if not start <= disclosure_date <= end:
                raise ValueError("unexpected disclosure date")
            items.append({
                "announcement_id": str(row["announcementId"]),
                "title": _clean_title(row["announcementTitle"]),
                "disclosure_date": disclosure_date.isoformat(),
                "published_at": None,
                "document_url": _document_url(row["adjunctUrl"]),
            })
        has_more = payload.get("hasMore")
        if not isinstance(has_more, bool):
            has_more = page * limit < int(total or 0)
        final = {
            **result,
            "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
            "as_of": max((item["disclosure_date"] for item in items), default=None),
            "items": items,
            "has_more": has_more,
            "cache_hit": False,
        }
        cache.set_sync(cache_key, final, CACHE_TTL_SECONDS)
        return final
    except httpx.HTTPError:
        return {**result, "error": "巨潮资讯公告请求失败，请稍后重试或查阅官网"}
    except (ValueError, KeyError, TypeError, OverflowError, OSError, AttributeError):
        return {**result, "error": "巨潮资讯返回的公告格式异常，未能确认查询结果"}


@tool
def get_announcement_text(document_url: str, max_chars: int = 8000) -> dict:
    """下载并提取巨潮公告 PDF 的正文，返回页码、文本和是否截断。

    document_url 必须是 get_company_announcements 返回的 PDF 链接。
    只提取可选中文本；扫描件可能为空。文本会按页加 [第N页] 标记，
    回答引用时必须保留页码，不能把摘要当成全文。
    """
    try:
        url = _document_url(document_url)
    except ValueError:
        return {"source": SOURCE, "error": "只支持巨潮资讯的 PDF 公告链接"}
    if not 500 <= max_chars <= 20000:
        return {"source": SOURCE, "error": "max_chars 必须为 500–20000"}

    cache_key = cache.make_key("announcement-text", url, max_chars)
    cached = cache.get_sync(cache_key)
    if isinstance(cached, dict):
        return {**cached, "cache_hit": True}

    try:
        with httpx.Client(timeout=25, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            content = response.content
        if len(content) > MAX_PDF_BYTES:
            return {"source": SOURCE, "document_url": url, "error": "PDF 超过 20MB，暂不解析"}
        if not content.startswith(b"%PDF"):
            return {"source": SOURCE, "document_url": url, "error": "下载内容不是 PDF"}
        reader = PdfReader(BytesIO(content))
        pages = []
        for index, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
            text = page.extract_text() or ""
            text = re.sub(r"[ \t]+", " ", text)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            if text:
                pages.append(f"[第{index}页]\n{text}")
        full_text = "\n\n".join(pages).strip()
        if not full_text:
            return {
                "source": SOURCE,
                "document_url": url,
                "error": "PDF 未提取到可选中文本，可能是扫描件；请查看原文链接",
            }
        truncated = len(full_text) > max_chars
        final = {
            "source": SOURCE,
            "document_url": url,
            "fetched_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
            "page_count": len(reader.pages),
            "pages_read": min(len(reader.pages), MAX_PDF_PAGES),
            "text": full_text[:max_chars],
            "truncated": truncated,
            "cache_hit": False,
        }
        cache.set_sync(cache_key, final, TEXT_CACHE_TTL_SECONDS)
        return final
    except httpx.HTTPError:
        return {"source": SOURCE, "document_url": url, "error": "公告 PDF 下载失败，请稍后重试"}
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return {"source": SOURCE, "document_url": url, "error": "PDF 解析失败，未能确认正文"}
