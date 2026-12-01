"""Turn a raw search_catalog response into derived rows (no text kept)."""
from __future__ import annotations

import re

STOP = {"a", "an", "the", "for", "with", "and", "or", "to", "of", "in", "on", "my", "i", "me", "that", "is", "under"}


def query_terms(query: str) -> list[str]:
    seen, out = set(), []
    for t in re.findall(r"[a-z0-9]+", query.lower()):
        if t not in STOP and len(t) > 1 and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _text(v) -> str:
    """Description comes back as {"plain": ...}; accept plain strings too."""
    if isinstance(v, dict):
        return " ".join(str(x) for x in v.values() if isinstance(x, str))
    return v or ""


def _words(text) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", _text(text).lower()))


def derive_rows(body: dict, query: str) -> list[dict]:
    terms = query_terms(query)
    rows = []
    for i, p in enumerate(body.get("products") or [], start=1):
        variants = p.get("variants") or []
        v0 = variants[0] if variants else {}
        seller = v0.get("seller") or {}
        price = v0.get("price") or (p.get("price_range") or {}).get("min") or {}
        currency = price.get("currency") if isinstance(price, dict) else None
        title_w = _words(p.get("title"))
        meta = p.get("metadata") or {}
        extra = " ".join(str(x) for x in (meta.get("unique_selling_points") or []) + (meta.get("top_features") or []))
        desc_w = _words(p.get("description")) | _words(extra)
        rows.append({
            "rank": i,
            "product_id": p["id"],
            "seller_domain": seller.get("domain"),
            "usd": None if currency is None else currency == "USD",
            "title_terms": [t for t in terms if t in title_w],
            "desc_terms": [t for t in terms if t in desc_w],
        })
    return rows
