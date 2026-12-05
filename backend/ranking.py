"""Deterministic ranking. The LLM never reorders results."""
from __future__ import annotations

from typing import Callable

from .models import Filters

WEIGHTS = {"price": 25, "commute": 25, "semantic": 20, "building": 15, "safety": 15}
IMPORTANCE = {"high": 2.0, "normal": 1.0, "low": 0.5}


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def component_scores(listing: dict, f: Filters, median: float | None, sem_range: tuple[float, float] | None) -> dict[str, float]:
    """Each available component scored 0..1. Components that don't apply are left out."""
    s: dict[str, float] = {}
    price = listing["price"]
    if f.max_price:
        s["price"] = _clamp((f.max_price - price) / (0.5 * f.max_price))      # at max -> 0, at half of max -> 1
    elif median:
        s["price"] = _clamp(1.5 - price / median)                             # at median -> 0.5
    c = listing.get("commute")
    if f.commute and c and c.get("minutes") is not None:
        s["commute"] = _clamp(1 - c["minutes"] / f.commute.max_minutes)       # 0 min -> 1, max_minutes -> 0
    if f.soft and listing.get("semantic") is not None and sem_range:
        lo, hi = sem_range
        s["semantic"] = (listing["semantic"] - lo) / (hi - lo) if hi > lo else 0.5
    b = listing.get("building")
    if b and "eviction_pct" in b:
        s["building"] = _clamp(1 - (b["eviction_pct"] + b["complaint_pct"]) / 2)
    if b and "crime_pct" in b:
        s["safety"] = _clamp(1 - b["crime_pct"])
    return s


def rank(listings: list[dict], f: Filters, median_for: Callable[[dict], float | None]) -> list[dict]:
    """Attach a score breakdown to each listing and sort best-first. Ties break by price, then id."""
    sems = [l["semantic"] for l in listings if l.get("semantic") is not None]
    sem_range = (min(sems), max(sems)) if sems else None
    for l in listings:
        scores = component_scores(l, f, median_for(l), sem_range)
        weights = {k: WEIGHTS[k] * IMPORTANCE[f.importance.get(k, "normal")] for k in scores}
        total_w = sum(weights.values()) or 1.0  # renormalize over the components that are present
        l["score"] = {
            "total": round(sum(scores[k] * weights[k] for k in scores) / total_w, 4),
            "components": {k: {"score": round(scores[k], 3), "weight": round(weights[k] / total_w, 3)} for k in scores},
        }
    return sorted(listings, key=lambda l: (-l["score"]["total"], l["price"], l["id"]))
