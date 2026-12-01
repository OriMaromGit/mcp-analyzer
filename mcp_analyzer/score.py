"""Visibility scores. Pure functions over ranked lists of group keys.

A probe result is a list of group keys in rank order (rank 1 first), already
deduplicated so each model counts once at its best rank.
"""
from __future__ import annotations

from collections import defaultdict
from statistics import mean, pstdev

TOP = 10


def dedupe(groups: list[str]) -> list[str]:
    seen, out = set(), []
    for g in groups:
        if g not in seen:
            seen.add(g)
            out.append(g)
    return out


def need_scores(probes: list[list[str]], top: int = TOP) -> dict[str, dict]:
    """Scores per group across the phrasings of one need (one probe per phrasing).

    presence: share of phrasings where the group is in the top N
    mean_rank: mean rank where it appears in the top N
    share: share of all top-N slots it holds
    near_miss: share of phrasings where it is returned but just outside the top N (N+1..2N)
    """
    n = len(probes)
    if n == 0:
        return {}
    hits, ranks, near = defaultdict(int), defaultdict(list), defaultdict(int)
    slots = 0
    for p in probes:
        p = dedupe(p)
        slots += min(top, len(p))
        for r, g in enumerate(p, start=1):
            if r <= top:
                hits[g] += 1
                ranks[g].append(r)
            elif r <= 2 * top:
                near[g] += 1
    out = {}
    for g in set(hits) | set(near):
        out[g] = {
            "presence": hits[g] / n,
            "mean_rank": mean(ranks[g]) if ranks[g] else None,
            "share": hits[g] / slots if slots else 0.0,
            "near_miss": near[g] / n,
        }
    return out


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return 1.0 if not sa and not sb else len(sa & sb) / len(sa | sb)


def noise(repeats: list[list[str]], top: int = TOP) -> dict:
    """Noise from identical repeated calls of one phrasing.

    churn: 1 - mean pairwise Jaccard of the top-N sets
    rank_sd: mean over groups of the std-dev of rank (groups absent count as top+1)
    """
    tops = [dedupe(r)[:top] for r in repeats]
    if len(tops) < 2:
        return {"churn": None, "rank_sd": None}
    pairs = [(i, j) for i in range(len(tops)) for j in range(i + 1, len(tops))]
    churn = 1 - mean(jaccard(tops[i], tops[j]) for i, j in pairs)
    groups = set().union(*tops)
    sds = []
    for g in groups:
        rs = [t.index(g) + 1 if g in t else top + 1 for t in tops]
        sds.append(pstdev(rs))
    return {"churn": churn, "rank_sd": mean(sds) if sds else 0.0}


def judge(before: float, after: float, noise_level: float, factor: float = 2.0) -> tuple[float, str]:
    """Lift in presence for a natural experiment. Supported only if lift > factor x noise."""
    lift = after - before
    if noise_level is None:
        return lift, "inconclusive"
    if abs(lift) <= factor * noise_level:
        return lift, "inconclusive"
    return lift, "supported" if lift > 0 else "not supported"
