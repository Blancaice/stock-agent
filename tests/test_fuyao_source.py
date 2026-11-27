from fund_agent.data_sources.fuyao_source import FuyaoDataSource


def test_normalize_stock_codes():
    assert FuyaoDataSource.normalize_thscode("600519") == "600519.SH"
    assert FuyaoDataSource.normalize_thscode("000001") == "000001.SZ"
    assert FuyaoDataSource.normalize_thscode("886042.TI") == "886042.TI"
    assert FuyaoDataSource.normalize_thscodes("600519,000001") == "600519.SH,000001.SZ"
