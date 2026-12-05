import json
from datetime import datetime
from urllib.parse import parse_qs

import httpx
import pytest
from langchain_core.messages import AIMessage

from fund_agent.agents import graph
from fund_agent.tools import announcement_tools


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["ok", "empty", "error"])
async def test_announcement_result_reaches_agent_audit(monkeypatch, status):
    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={
                "stockList": [{"code": "000001", "orgId": "fixture-org"}],
            })
        assert request.url.path == "/new/hisAnnouncement/query"
        form = parse_qs(request.content.decode())
        assert form["stock"] == ["000001,fixture-org"]
        assert form["column"] == ["szse"]
        assert form["seDate"] == ["2026-11-01~2026-11-30"]
        if status == "error":
            return httpx.Response(503)
        if status == "empty":
            return httpx.Response(200, json={"announcements": None, "totalRecordNum": 0})

        midnight = datetime(2026, 11, 18, tzinfo=announcement_tools.SHANGHAI)
        return httpx.Response(200, json={"announcements": [{
            "secCode": "000001",
            "announcementId": "fixture-announcement",
            "announcementTitle": "测试公告",
            "announcementTime": int(midnight.timestamp() * 1000),
            "adjunctUrl": "finalpage/fixture.PDF",
        }], "hasMore": True})

    real_client = httpx.Client

    def mock_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(announcement_tools.httpx, "Client", mock_client)
    monkeypatch.setattr(announcement_tools.cache, "get_sync", lambda key: None)
    monkeypatch.setattr(announcement_tools.cache, "set_sync", lambda *args, **kwargs: True)
    monkeypatch.setattr(announcement_tools.time, "sleep", lambda seconds: None)
    request = AIMessage(content="", tool_calls=[{
        "name": "get_company_announcements",
        "args": {"thscode": "000001", "start_date": "2026-11-01", "end_date": "2026-11-30"},
        "id": "announcement-query",
    }])
    responses = []

    class FakeModel:
        def bind_tools(self, tools):
            assert "get_company_announcements" in {tool.name for tool in tools}
            return self

        def invoke(self, messages):
            if messages[-1].type == "tool":
                responses.append(json.loads(messages[-1].content))
                return AIMessage(content="公告查询结果")
            return request

    monkeypatch.setattr(graph, "ChatOpenAI", lambda **kwargs: FakeModel())
    monkeypatch.setattr(graph, "_agent_app", None)
    result = await graph.query_market_with_audit("查一下平安银行 11 月的公告")
    audit = result["tool_audit"]
    record, = audit["evidence"]

    assert record["status"] == status
    assert record["instrument_ids"] == ["000001.SZ"]
    assert record["source"] == "巨潮资讯网"
    assert record["result_ref"] == "announcement-query"
    assert audit["has_tool_evidence"] is (status == "ok")
    if status == "ok":
        payload, = responses
        assert record["as_of"] == "2026-11-18"
        assert payload["has_more"]
        assert payload["causality"] == "not_inferred"
        assert payload["items"][0]["published_at"] is None
        assert payload["items"][0]["document_url"] == "https://static.cninfo.com.cn/finalpage/fixture.PDF"


def test_announcement_text_extracts_pages(monkeypatch):
    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class Reader:
        def __init__(self, stream):
            self.pages = [Page("第一页内容"), Page("第二页内容")]

    real_client = httpx.Client

    def mock_client(**kwargs):
        return real_client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"%PDF-1.4 fixture")),
            **kwargs,
        )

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

    monkeypatch.setattr(announcement_tools, "cache", FakeCache())
    monkeypatch.setattr(announcement_tools.httpx, "Client", mock_client)
    monkeypatch.setattr(announcement_tools, "PdfReader", Reader)

    result = announcement_tools.get_announcement_text.invoke({
        "document_url": "https://static.cninfo.com.cn/finalpage/fixture.PDF",
        "max_chars": 2000,
    })

    assert "error" not in result
    assert result["page_count"] == 2
    assert "[第1页]" in result["text"]
    assert "第二页内容" in result["text"]
    assert result["truncated"] is False


def test_announcement_cache_hit_and_title_cleaning(monkeypatch):
    calls = []

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={"stockList": [{"code": "000001", "orgId": "fixture-org"}]})
        calls.append(request)
        midnight = datetime(2026, 11, 18, tzinfo=announcement_tools.SHANGHAI)
        return httpx.Response(200, json={"announcements": [{
            "secCode": "000001",
            "announcementId": "fixture-announcement",
            "announcementTitle": "<em>测试</em>&amp;公告",
            "announcementTime": int(midnight.timestamp() * 1000),
            "adjunctUrl": "finalpage/fixture.PDF",
        }], "hasMore": False})

    real_client = httpx.Client

    def mock_client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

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

    monkeypatch.setattr(announcement_tools, "cache", FakeCache())
    monkeypatch.setattr(announcement_tools.httpx, "Client", mock_client)

    first = announcement_tools.get_company_announcements.invoke({
        "thscode": "000001.SZ", "start_date": "2026-11-01", "end_date": "2026-11-30",
    })
    second = announcement_tools.get_company_announcements.invoke({
        "thscode": "000001.SZ", "start_date": "2026-11-01", "end_date": "2026-11-30",
    })

    assert first["items"][0]["title"] == "测试&公告"
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert len(calls) == 1

