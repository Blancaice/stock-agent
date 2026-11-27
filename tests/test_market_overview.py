from fund_agent.services.market_overview import (
    build_breadth,
    build_concept_ranking,
    build_distribution,
    build_market_overview,
    limit_threshold,
)


def _quote(code, pct, price=10.0, turnover=1e8):
    return {
        "thscode": code,
        "ticker": code.split(".")[0],
        "last_price": price,
        "prev_price": price / (1 + pct / 100) if pct != -100 else 1,
        "price_change_ratio_pct": pct,
        "turnover": turnover,
        "volume": 1000,
    }


def test_limit_threshold_distinguishes_boards_and_st():
    assert limit_threshold("600519.SH") == 9.7
    assert limit_threshold("300750.SZ") == 19.5
    assert limit_threshold("688981.SH") == 19.5
    assert limit_threshold("430047.BJ") == 29.5
    assert limit_threshold("600519.SH", "ST 示例") == 4.8


def test_breadth_counts_valid_quotes_and_limits():
    rows = [
        _quote("600001.SH", 3.0),
        _quote("600002.SH", -2.0),
        _quote("600003.SH", 0.0),
        _quote("600004.SH", 9.9),
        _quote("300001.SZ", -19.9),
        {"thscode": "600005.SH", "last_price": 0, "prev_price": 10, "price_change_ratio_pct": 0},
    ]
    breadth = build_breadth(rows, limit_up_total=7)

    assert breadth["total"] == 5
    assert breadth["up"] == 2
    assert breadth["down"] == 2
    assert breadth["flat"] == 1
    assert breadth["limit_up"] == 7
    assert breadth["limit_up_estimated"] == 1
    assert breadth["limit_down_estimated"] == 1
    assert breadth["limit_down"] == 1
    assert breadth["up_ratio_pct"] == 40


def test_distribution_conserves_sample_size():
    rows = [_quote("600001.SH", pct) for pct in (-9, -6, -4, -2, -0.5, 0, 0.5, 2, 4, 6, 9)]
    buckets = build_distribution(rows)
    assert sum(bucket["count"] for bucket in buckets) == len(rows)


def test_concept_ranking_sorts_and_maps_names():
    catalog = {"item": [{"thscode": "885001.TI", "name": "机器人"}, {"thscode": "885002.TI", "name": "半导体"}]}
    snapshot = {
        "item": [
            {"thscode": "885001.TI", "price_change_ratio_pct": 2.5, "turnover": 1e9},
            {"thscode": "885002.TI", "price_change_ratio_pct": -1.5, "turnover": 2e9},
        ]
    }
    ranking = build_concept_ranking(catalog, snapshot, top_n=1, bottom_n=1)
    assert ranking["total"] == 2
    assert ranking["top"][0]["name"] == "机器人"
    assert ranking["bottom"][0]["name"] == "半导体"


def test_overview_degrades_gracefully_without_payloads():
    overview = build_market_overview(None, None, None, None, {}, None, None, None, None)
    assert overview["indices"] == []
    assert overview["breadth"]["total"] == 0
    assert overview["gainers"] == []
    assert overview["limit_up_pool"]["total"] == 0
    assert overview["warnings"]
    assert "不构成投资建议" in overview["disclaimer"]


def test_overview_joins_names_and_index_tape():
    overview = build_market_overview(
        snapshot={"timestamp": 1700000000000, "item": [_quote("600519.SH", 1.5)]},
        tickers={"item": [{"thscode": "600519.SH", "name": "贵州茅台"}]},
        index_snapshot={
            "item": [
                {"thscode": "000001.SH", "last_price": 3000, "price_change": 10, "price_change_ratio_pct": 0.33}
            ]
        },
        index_tickers={"item": [{"thscode": "000001.SH", "name": "上证指数"}]},
        index_histories={"000001.SH": {"item": [{"close_price": 2990}, {"close_price": 3000}]}},
        concept_catalog={},
        concept_snapshot={},
        hot_stocks={"item": [{"thscode": "600519.SH", "name": "贵州茅台", "rank": 1, "heat": "1000"}]},
        limit_up_pool={"pagination": {"total": 0}, "item": []},
    )
    assert overview["gainers"][0]["name"] == "贵州茅台"
    assert overview["indices"][0]["name"] == "上证指数"
    assert overview["indices"][0]["spark"] == [2990.0, 3000.0]
    assert overview["hot_stocks"][0]["rank"] == 1


def test_overview_falls_back_to_estimated_limit_up_when_pool_is_empty():
    overview = build_market_overview(
        snapshot={"item": [_quote("600001.SH", 9.9)]},
        tickers={"item": [{"thscode": "600001.SH", "name": "示例"}]},
        index_snapshot={},
        index_tickers={},
        index_histories={"000001.SH": {"item": [{"date_ms": 1794556800000}]}},
        concept_catalog={},
        concept_snapshot={},
        hot_stocks={},
        limit_up_pool={"pagination": {"total": 0}, "item": []},
    )
    assert overview["limit_up_pool"]["total"] == 1
    assert overview["limit_up_pool"]["estimated"] is True
    assert overview["trade_date"] == 1794556800000
