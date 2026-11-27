"""Manual smoke test for the local A-share API.

Usage:
    python scripts/smoke_a_share.py --code 600519.SH
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request


def request(base: str, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{base.rstrip('/')}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{method} {path} -> HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接 {base}，请先启动后端: {exc.reason}") from exc
    if isinstance(payload, dict) and payload.get("error") and not payload.get("_cache"):
        raise RuntimeError(f"{method} {path} -> {payload['error']}")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8003")
    parser.add_argument("--code", default="600519.SH")
    args = parser.parse_args()

    checks = [
        ("GET", "/health", None),
        ("GET", "/data-sources/status", None),
        ("POST", "/market/tickers/search", {"keyword": args.code, "asset_type": "a-share", "limit": 5}),
        ("POST", "/market/a-share/snapshot", {"thscodes": args.code}),
        ("POST", "/market/a-share/history", {"thscode": args.code, "start_date": "2025-01-01", "end_date": "2025-12-31", "adjust": "forward"}),
        ("POST", "/market/a-share/financial-summary", {"thscode": args.code, "period": "quarterly", "limit": 8}),
        ("POST", "/market/a-share/research-report", {"thscode": args.code, "period": "quarterly", "limit": 8}),
    ]
    for method, path, body in checks:
        payload = request(args.base, method, path, body)
        if path == "/data-sources/status":
            print(f"PASS {path}: Fuyao configured={payload.get('fuyao', {}).get('api_key_configured')}, cache={payload.get('cache', {}).get('connected')}")
        elif path.endswith("financial-summary"):
            print(f"PASS {path}: rows={len(payload.get('rows', []))}, metrics={list(payload.get('metrics', {}))}")
        elif path.endswith("research-report"):
            print(f"PASS {path}: market={list(payload.get('market', {}))}, financial={list(payload.get('financial', {}))}")
        else:
            print(f"PASS {path}: keys={list(payload)[:8]}")
    print("smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
