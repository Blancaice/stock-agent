"""Small, explainable Chinese financial-news sentiment helper.

This is intentionally a lexicon baseline, not a trained model. The output is
used to sort/aggregate news and to expose *why* an item was scored; it must not
be presented as a price prediction.
"""

from __future__ import annotations

import re
from typing import Iterable

POSITIVE_TERMS = (
    "增长", "上涨", "突破", "中标", "回购", "增持", "盈利", "扭亏", "利好",
    "签约", "创新高", "超预期", "分红", "提价", "扩产", "获批", "订单",
)
NEGATIVE_TERMS = (
    "下跌", "亏损", "减持", "问询", "处罚", "立案", "诉讼", "违约", "退市",
    "风险", "下调", "终止", "爆雷", "质押", "冻结", "警示", "亏损扩大",
)


def score_text(title: str = "", content: str = "") -> dict:
    text = re.sub(r"\s+", " ", f"{title} {content}").strip()
    positive = [term for term in POSITIVE_TERMS if term in text]
    negative = [term for term in NEGATIVE_TERMS if term in text]
    raw = len(positive) - len(negative)
    # Keep the score bounded and interpretable; 0 means no clear direction.
    score = max(-1.0, min(1.0, raw / 3))
    if score > 0.15:
        label = "positive"
    elif score < -0.15:
        label = "negative"
    else:
        label = "neutral"
    return {
        "score": round(score, 3),
        "label": label,
        "positive_terms": positive,
        "negative_terms": negative,
        "method": "lexicon_v1",
    }


def aggregate(items: Iterable[dict]) -> dict:
    rows = list(items)
    if not rows:
        return {
            "label": "neutral",
            "average_score": 0.0,
            "positive": 0,
            "neutral": 0,
            "negative": 0,
            "method": "lexicon_v1",
        }
    scores = [float(row.get("sentiment", {}).get("score") or 0) for row in rows]
    labels = [row.get("sentiment", {}).get("label") or "neutral" for row in rows]
    average = sum(scores) / len(scores)
    return {
        "label": "positive" if average > 0.15 else "negative" if average < -0.15 else "neutral",
        "average_score": round(average, 3),
        "positive": labels.count("positive"),
        "neutral": labels.count("neutral"),
        "negative": labels.count("negative"),
        "method": "lexicon_v1",
    }
