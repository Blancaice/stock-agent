import os

import pytest

from fund_agent import storage


@pytest.fixture
def sqlite_db(tmp_path):
    storage.reset_engine()
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    storage.init_db(url)
    yield url
    storage.reset_engine()


def test_watchlist_roundtrip_and_normalization(sqlite_db):
    assert storage.get_watchlist("stock") == []

    saved = storage.set_watchlist("stock", [" 600519.sh ", "300033.sz", "600519.SH", ""])
    assert saved == ["600519.SH", "300033.SZ"]
    assert storage.get_watchlist("stock") == ["600519.SH", "300033.SZ"]

    storage.set_watchlist("stock", ["000001.SZ"])
    assert storage.get_watchlist("stock") == ["000001.SZ"]


def test_watchlist_keeps_insert_order(sqlite_db):
    codes = ["600519.SH", "000001.SZ", "300033.SZ"]
    storage.set_watchlist("stock", codes)
    assert storage.get_watchlist("stock") == codes


def test_db_info_reports_backend_and_count(sqlite_db):
    storage.set_watchlist("stock", ["600519.SH"])
    info = storage.db_info()
    assert info["backend"] == "sqlite"
    assert info["watchlist_items"] == 1
    assert "test.db" in info["url"]


def test_invalid_kind_is_rejected(sqlite_db):
    with pytest.raises(ValueError):
        storage.get_watchlist("fund")


def test_database_url_password_is_masked():
    masked = storage._mask_url(
        "mysql+pymysql://aresearch:super-secret@db.internal:3306/aresearch?charset=utf8mb4"
    )
    assert "super-secret" not in masked
    assert "aresearch:***@db.internal" in masked


@pytest.mark.skipif(
    not os.getenv("MYSQL_TEST_URL"),
    reason="set MYSQL_TEST_URL to run the MySQL integration test",
)
def test_mysql_roundtrip():
    storage.reset_engine()
    try:
        storage.init_db(os.environ["MYSQL_TEST_URL"])
        storage.set_watchlist("stock", ["600519.SH", "300033.SZ"])
        assert storage.get_watchlist("stock") == ["600519.SH", "300033.SZ"]
        info = storage.db_info()
        assert info["backend"] == "mysql"
        assert info["watchlist_items"] >= 2
        assert storage.ping() is True
    finally:
        storage.set_watchlist("stock", [])
        storage.reset_engine()
