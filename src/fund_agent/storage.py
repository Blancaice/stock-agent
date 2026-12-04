"""Persistence layer: MySQL in production, SQLite for local development/tests.

SQLAlchemy is used so the same schema works on MySQL and SQLite. The API wraps
these blocking calls in ``asyncio.to_thread``; keep this module synchronous.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import DateTime, Index, Integer, String, UniqueConstraint, create_engine, delete, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import settings

WATCHLIST_KINDS = {"stock"}


def _utcnow() -> datetime:
    # MySQL DATETIME does not store timezone; use naive UTC consistently.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=_utcnow)

    __table_args__ = (
        UniqueConstraint("kind", "code", name="uq_watchlist_kind_code"),
        Index("idx_watchlist_kind_order", "kind", "sort_order", "id"),
        {
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_unicode_ci",
        },
    )


_engine: Optional[Engine] = None
_session_factory: Optional[sessionmaker[Session]] = None
_engine_url: Optional[str] = None
_engine_lock = threading.RLock()


def _sqlite_path() -> Path:
    configured = os.getenv("APP_DB_PATH", "").strip()
    return Path(configured) if configured else Path(__file__).resolve().parents[2] / "data" / "app.db"


def default_database_url() -> str:
    """DATABASE_URL wins; otherwise keep SQLite for local development."""
    configured = (settings.DATABASE_URL or os.getenv("DATABASE_URL", "")).strip()
    if configured:
        return configured
    return f"sqlite:///{_sqlite_path().as_posix()}"


def _create_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            future=True,
        )
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=settings.DATABASE_POOL_SIZE,
        max_overflow=settings.DATABASE_MAX_OVERFLOW,
        pool_timeout=10,
        connect_args={"charset": "utf8mb4"},
        future=True,
    )


def init_db(database_url: Optional[str] = None) -> None:
    """Create tables if needed. Safe to call once per process."""
    global _engine, _session_factory, _engine_url
    url = (database_url or default_database_url()).strip()
    with _engine_lock:
        if _engine is not None and _engine_url == url:
            return
        if _engine is not None:
            _engine.dispose()
        try:
            engine = _create_engine(url)
            _create_tables(engine)
        except Exception as exc:
            raise RuntimeError(
                f"无法初始化数据库 {_mask_url(url)}: {exc}. "
                "请确认 MySQL 已启动、DATABASE_URL 正确，并已创建 database。"
            ) from exc
        _engine = engine
        _session_factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
        _engine_url = url


def _create_tables(engine: Engine) -> None:
    """Create tables with a MySQL advisory lock.

    Uvicorn starts multiple workers; all of them run lifespan at the same time.
    ``create_all`` is check-then-create and can race (error 1050 "table already
    exists"). GET_LOCK makes schema creation single-flight across workers.
    """
    if engine.dialect.name != "mysql":
        Base.metadata.create_all(engine)
        return
    lock_name = f"{engine.url.database or 'aresearch'}:schema"
    with engine.begin() as connection:
        acquired = connection.execute(
            text("SELECT GET_LOCK(:name, 30)"), {"name": lock_name}
        ).scalar()
        if acquired != 1:
            raise RuntimeError("等待 MySQL schema 锁超时")
        try:
            Base.metadata.create_all(bind=connection)
        finally:
            connection.execute(text("SELECT RELEASE_LOCK(:name)"), {"name": lock_name})


def reset_engine() -> None:
    """Test helper: dispose the current engine so a new URL can be used."""
    global _engine, _session_factory, _engine_url
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
        _engine_url = None


def _factory() -> sessionmaker[Session]:
    if _session_factory is None:
        init_db()
    assert _session_factory is not None
    return _session_factory


def _get_engine() -> Engine:
    if _engine is None:
        init_db()
    assert _engine is not None
    return _engine


def _mask_url(url: str) -> str:
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(url)
    if "@" not in parts.netloc:
        return url
    credentials, host = parts.netloc.rsplit("@", 1)
    user = credentials.split(":", 1)[0]
    return urlunsplit((parts.scheme, f"{user}:***@{host}", parts.path, parts.query, parts.fragment))


def _validate_kind(kind: str) -> None:
    if kind not in WATCHLIST_KINDS:
        raise ValueError(f"kind 必须是 {sorted(WATCHLIST_KINDS)} 之一")


def get_watchlist(kind: str) -> list[str]:
    _validate_kind(kind)
    with _factory()() as session:
        rows = session.scalars(
            select(WatchlistItem.code)
            .where(WatchlistItem.kind == kind)
            .order_by(WatchlistItem.sort_order, WatchlistItem.id)
        ).all()
    return [str(code) for code in rows]


def set_watchlist(kind: str, codes: list[str]) -> list[str]:
    _validate_kind(kind)
    normalized: list[str] = []
    for code in codes:
        value = str(code).strip().upper()
        if value and value not in normalized:
            normalized.append(value)

    now = _utcnow()
    with _factory().begin() as session:
        session.execute(delete(WatchlistItem).where(WatchlistItem.kind == kind))
        session.add_all(
            [
                WatchlistItem(kind=kind, code=code, sort_order=index, updated_at=now)
                for index, code in enumerate(normalized)
            ]
        )
    return normalized


def db_info() -> dict:
    engine = _get_engine()
    with engine.connect() as conn:
        count = conn.execute(select(func.count()).select_from(WatchlistItem)).scalar_one()
    return {
        "backend": engine.dialect.name,
        "url": _mask_url(str(engine.url)),
        "watchlist_items": int(count),
    }


def ping() -> bool:
    engine = _get_engine()
    with engine.connect() as conn:
        conn.execute(select(1))
    return True
