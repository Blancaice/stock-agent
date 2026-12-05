import json

import httpx

from fund_agent.tools import news_tools


def _jsonp(payload: dict) -> str:
    return f"{news_tools.CALLBACK}({json.dumps(payload, ensure_ascii=False)})"


def _response(request):
    return httpx.Response(200, text=_jsonp({
        "hitsTotal": 1,
        "result": {
            "cmsArticleWebOld": [{
                "date": "2026-12-04 10:33:00",
                "mediaName": "证券时报",
                "title": "贵州茅台股价突破<em>1500</em>元",
                "content": "贵州茅台今日上涨，市场关注其增长与回购进展。",
                "code": "202612043947498681",
            }]
        },
    }))


def test_stock_news_normalizes_and_caches(monkeypatch):
    calls = []
    real_client = httpx.Client

    def mock_client(**kwargs):
        def handler(request):
            calls.append(request)
            return _response(request)
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    memory = {}

    class FakeCache:
        @staticmethod
        def make_key(prefix, *args):
            return ":".join([prefix, *map(str, args)])

        @staticmethod
        def get_sync(key):
            return memory.get(key)

        @staticmethod
        def set_sync(key, value, ttl):
            memory[key] = value
            return True

    monkeypatch.setattr(news_tools, "cache", FakeCache())
    monkeypatch.setattr(news_tools.httpx, "Client", mock_client)

    args = {"thscode": "600519.SH", "days": 30, "page": 1, "limit": 10}
    first = news_tools.get_stock_news.invoke(args)
    second = news_tools.get_stock_news.invoke(args)

    assert "error" not in first
    item = first["items"][0]
    assert item["title"] == "贵州茅台股价突破1500元"
    assert item["source_name"] == "证券时报"
    assert item["url"].startswith("https://finance.eastmoney.com/a/")
    assert item["sentiment"]["label"] in {"positive", "neutral", "negative"}
    assert first["has_more"] is False
    assert second["cache_hit"] is True
    assert len(calls) == 1


def test_stock_news_rejects_bad_code():
    result = news_tools.get_stock_news.invoke({"thscode": "not-a-code"})
    assert "error" in result
