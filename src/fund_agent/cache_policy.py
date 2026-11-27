"""Cache policy for A-share data categories."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CachePolicy:
    name: str
    ttl_seconds: int


POLICIES = {
    "snapshot": CachePolicy("snapshot", 20),
    "history": CachePolicy("history", 6 * 60 * 60),
    "financials": CachePolicy("financials", 24 * 60 * 60),
    "financial_summary": CachePolicy("financial_summary", 24 * 60 * 60),
    "index": CachePolicy("index", 24 * 60 * 60),
    "special": CachePolicy("special", 5 * 60),
    "overview": CachePolicy("overview", 60),
    "analysis": CachePolicy("analysis", 10 * 60),
}


def policy(name: str) -> CachePolicy:
    try:
        return POLICIES[name]
    except KeyError as exc:
        raise ValueError(f"未知缓存策略: {name}") from exc
