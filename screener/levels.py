"""Horizontal level detection v1 (BRD 3.3 filter 4).

Fractal swing highs/lows (a bar whose high/low dominates `k` neighbours on
each side) are clustered by price proximity. A cluster only becomes a level
when it was touched >= `min_touches` times AND the touches are at least
`min_separation_bars` apart — adjacent swings of one trend leg are NOT a
retest (review M2: without the separation rule, any zigzag trend produced
fake "levels" and the B-grade level filter was nearly vacuous).
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import Candle

MIN_TOUCH_SEPARATION_BARS = 6


@dataclass(frozen=True)
class Level:
    price: float   # cluster mean
    touches: int
    kind: str      # "support" | "resistance" | "mixed"


def swing_points(candles: list[Candle], k: int = 2) -> list[tuple[int, float, str]]:
    """(bar_index, price, "high"|"low") for every fractal swing. `>=` keeps
    equal double-tops/bottoms — exactly the retests that make a level."""
    points: list[tuple[int, float, str]] = []
    for i in range(k, len(candles) - k):
        window = candles[i - k : i + k + 1]
        bar = candles[i]
        if all(bar.high >= w.high for w in window):
            points.append((i, bar.high, "high"))
        if all(bar.low <= w.low for w in window):
            points.append((i, bar.low, "low"))
    return points


def find_levels(
    candles: list[Candle],
    atr_value: float,
    cluster_width_atr: float = 0.3,
    min_touches: int = 2,
    swing_k: int = 2,
    min_separation_bars: int = MIN_TOUCH_SEPARATION_BARS,
) -> list[Level]:
    if atr_value <= 0:
        raise ValueError(f"atr_value must be positive, got {atr_value}")
    width = cluster_width_atr * atr_value
    points = sorted(swing_points(candles, k=swing_k), key=lambda p: p[1])

    clusters: list[list[tuple[int, float, str]]] = []
    for point in points:
        if clusters:
            current = clusters[-1]
            mean = sum(p for _, p, _ in current) / len(current)
            if abs(point[1] - mean) <= width:
                current.append(point)
                continue
        clusters.append([point])

    levels = []
    for cluster in clusters:
        if len(cluster) < min_touches:
            continue
        indices = [i for i, _, _ in cluster]
        if max(indices) - min(indices) < min_separation_bars:
            continue  # time-adjacent swings of one leg, not a retested level
        prices = [p for _, p, _ in cluster]
        kinds = {kind for _, _, kind in cluster}
        kind = "mixed" if len(kinds) == 2 else ("resistance" if "high" in kinds else "support")
        levels.append(Level(price=sum(prices) / len(prices), touches=len(cluster), kind=kind))
    return levels


def nearest_level(levels: list[Level], price: float, atr_value: float) -> tuple[Level, float] | None:
    """Closest level and its distance in ATR units, or None."""
    if not levels:
        return None
    best = min(levels, key=lambda lv: abs(lv.price - price))
    return best, abs(best.price - price) / atr_value
