"""Copy the legacy SQLite watchlist into MySQL.

Usage (PowerShell):
    $env:DATABASE_URL="mysql+pymysql://aresearch:password@127.0.0.1:3306/aresearch?charset=utf8mb4"
    .\\venv\\Scripts\\python.exe scripts\\migrate_sqlite_to_mysql.py --sqlite data/app.db

The script is intentionally small: only watchlist data exists in the old schema.
It does not delete the SQLite file, so it can be rerun safely (set semantics).
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fund_agent import storage  # noqa: E402


def read_sqlite(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        raise SystemExit(f"SQLite file not found: {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT kind, code FROM watchlist_items ORDER BY kind, sort_order, id"
        ).fetchall()
    except sqlite3.OperationalError as exc:
        raise SystemExit(f"Legacy table not found: {exc}") from exc
    finally:
        conn.close()

    grouped: dict[str, list[str]] = {}
    for row in rows:
        grouped.setdefault(str(row["kind"]), []).append(str(row["code"]))
    return grouped


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sqlite", default="data/app.db")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    args = parser.parse_args()

    if not args.database_url:
        raise SystemExit("Set DATABASE_URL or pass --database-url")
    if args.database_url.startswith("sqlite"):
        raise SystemExit("--database-url must point at MySQL, not SQLite")

    grouped = read_sqlite(Path(args.sqlite))
    storage.init_db(args.database_url)
    total = 0
    for kind, codes in grouped.items():
        saved = storage.set_watchlist(kind, codes)
        total += len(saved)
        print(f"{kind}: migrated {len(saved)} codes")
    print(f"done: {total} codes -> {storage.db_info()['url']}")


if __name__ == "__main__":
    main()
