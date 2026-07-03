from datetime import datetime, timedelta, timezone

import pytest

from screener.levels import find_levels, nearest_level, swing_points
from screener.models import Candle

# peaks at index 2 and 8 — 6 bars apart, satisfying the retest separation rule
DOUBLE_TOP = [1, 2, 5, 2, 1, 0, 1, 2, 5, 2, 1]


def candle(i: int, close: float, spread: float = 0.5) -> Candle:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
    return Candle(time=t, open=close, high=close + spread, low=close - spread, close=close)


def series(closes: list[float], spread: float = 0.5) -> list[Candle]:
    return [candle(i, c, spread) for i, c in enumerate(closes)]


class TestSwingPoints:
    def test_finds_a_clean_peak_and_trough_with_indices(self):
        points = swing_points(series([1, 2, 3, 2, 1, 0, 1, 2]), k=2)
        assert (2, 3.5, "high") in points   # peak bar high = 3 + 0.5
        assert (5, -0.5, "low") in points   # trough bar low = 0 - 0.5

    def test_flat_series_every_interior_bar_ties_both_ways(self):
        # review L5: pin the actual behavior — with 5 bars and k=2 there is
        # exactly one interior bar and it registers as both high and low
        points = swing_points(series([5, 5, 5, 5, 5]), k=2)
        assert len(points) == 2
        assert {kind for _, _, kind in points} == {"high", "low"}


class TestFindLevels:
    def test_separated_double_top_becomes_resistance_level(self):
        levels = find_levels(series(DOUBLE_TOP), atr_value=1.0, min_touches=2)
        resistances = [lv for lv in levels if lv.kind == "resistance"]
        assert len(resistances) == 1
        assert resistances[0].price == pytest.approx(5.5)  # high = close + spread
        assert resistances[0].touches == 2

    def test_time_adjacent_swings_are_not_a_level(self):
        # review M2: two swings of the same leg (2 bars apart) must NOT count
        # as a retested level even though their prices cluster
        closes = [1, 2, 5, 2, 5, 2, 1]
        levels = find_levels(series(closes), atr_value=1.0, min_touches=2)
        assert [lv for lv in levels if lv.kind == "resistance"] == []

    def test_far_apart_prices_do_not_cluster(self):
        closes = [1, 2, 5, 2, 1, 0, 1, 2, 9, 2, 1]  # peaks at 5 and 9
        levels = find_levels(series(closes), atr_value=1.0, min_touches=2)
        assert [lv for lv in levels if lv.kind == "resistance"] == []

    def test_rejects_nonpositive_atr(self):
        with pytest.raises(ValueError):
            find_levels(series([1, 2, 1]), atr_value=0.0)


class TestNearestLevel:
    def test_returns_closest_with_atr_distance(self):
        levels = find_levels(series(DOUBLE_TOP), atr_value=1.0)
        found = nearest_level(levels, price=6.0, atr_value=2.0)
        assert found is not None
        level, dist_atr = found
        assert level.price == pytest.approx(5.5)
        assert dist_atr == pytest.approx(0.25)

    def test_empty_levels_gives_none(self):
        assert nearest_level([], price=1.0, atr_value=1.0) is None
