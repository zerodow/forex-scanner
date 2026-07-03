from datetime import datetime, timedelta, timezone

import pytest

from dataclasses import replace

from screener.config import Thresholds
from screener.models import Candle
from screener.scoring import (
    GRADE_A,
    GRADE_B,
    GRADE_SKIP,
    _flip_age,
    assess_trend,
    dxy_alignment,
    frame_state,
    score_pair,
)

THR = Thresholds(
    trend_min_bars_one_side=5,
    trend_min_slope_atr=0.3,
    choppy_max_crosses=3,
    pullback_max_atr=0.8,
    extended_min_atr=1.5,
    st_flip_recent_bars=3,
    level_max_dist_atr=1.0,
)


def bar(i: int, close: float, spread: float) -> Candle:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
    return Candle(time=t, open=close, high=close + spread, low=close - spread, close=close)


def series(closes: list[float], spread: float = 0.5) -> list[Candle]:
    return [bar(i, c, spread) for i, c in enumerate(closes)]


def d1_uptrend(n: int = 60) -> list[Candle]:
    return series([100 + 0.5 * i for i in range(n)], spread=0.3)


def d1_downtrend(n: int = 60) -> list[Candle]:
    return series([100 - 0.5 * i for i in range(n)], spread=0.3)


def d1_choppy(n: int = 60) -> list[Candle]:
    return series([100 + (2 if i % 2 == 0 else -2) for i in range(n)], spread=0.5)


def h4_gentle_uptrend(n: int = 80) -> list[Candle]:
    # slope small vs bar range -> price hugs EMA (pullback zone), ST turns up
    return series([100 + 0.2 * i for i in range(n)], spread=2.0)


def h4_steep_runaway(n: int = 80) -> list[Candle]:
    # slope large vs bar range -> price far above EMA -> extended
    return series([100 + 1.0 * i for i in range(n)], spread=0.4)


def append_wide_bars(candles: list[Candle], n: int, step: float) -> list[Candle]:
    out = list(candles)
    for _ in range(n):
        close = out[-1].close + step
        t = out[-1].time + timedelta(hours=4)
        out.append(Candle(time=t, open=close - 2, high=close + 3, low=close - 3, close=close))
    return out


def h4_bounce_with_level() -> list[Candle]:
    closes = [100 - 0.3 * i for i in range(17)]                 # fall to ~95.2
    # pause: double top (touches 6 bars apart — a real retest per levels rule)
    closes += [95.8, 94.6, 94.7, 94.5, 94.8, 94.6, 95.8, 94.5]
    last = closes[-1]
    closes += [last - 0.3 * i for i in range(1, 21)]            # resume fall to ~88.5
    return append_wide_bars(series(closes, spread=1.0), 3, 2.2)  # bounce


class TestAssessTrend:
    def test_clean_uptrend_is_clear_and_up(self):
        trend = assess_trend(d1_uptrend(), THR)
        assert trend.direction == 1
        assert trend.clear
        assert not trend.choppy
        assert trend.slope_atr > THR.trend_min_slope_atr

    def test_clean_downtrend_is_clear_and_down(self):
        trend = assess_trend(d1_downtrend(), THR)
        assert trend.direction == -1
        assert trend.clear

    def test_oscillating_series_is_choppy(self):
        trend = assess_trend(d1_choppy(), THR)
        assert trend.choppy
        assert not trend.clear
        assert trend.crosses >= THR.choppy_max_crosses


class TestScorePair:
    def test_with_trend_pullback_grades_a(self):
        h4 = h4_gentle_uptrend()
        state = frame_state(h4)
        assert abs(state.dist_ema_atr) <= THR.pullback_max_atr  # setup sanity
        assert state.st_direction == 1
        score = score_pair("EURUSD", d1_uptrend(), h4, THR)
        assert score.grade == GRADE_A
        assert score.direction == 1
        assert "pullback" in score.reason

    def test_counter_trend_bounce_with_level_grades_b(self):
        h4 = h4_bounce_with_level()
        state = frame_state(h4)
        assert state.st_direction == 1                      # bounce flipped ST up
        assert state.st_flip_bars_ago <= THR.st_flip_recent_bars
        assert abs(state.dist_ema_atr) < THR.extended_min_atr
        score = score_pair("NZDUSD", d1_downtrend(), h4, THR)
        assert score.grade == GRADE_B
        assert score.direction == 1                         # bounce long against D1 down
        assert "level" in score.reason

    def test_choppy_d1_is_skipped(self):
        score = score_pair("GBPUSD", d1_choppy(), h4_gentle_uptrend(), THR)
        assert score.grade == GRADE_SKIP
        assert "choppy" in score.reason

    def test_extended_h4_is_skipped(self):
        h4 = h4_steep_runaway()
        assert abs(frame_state(h4).dist_ema_atr) >= THR.extended_min_atr
        score = score_pair("XAUUSD", d1_uptrend(), h4, THR)
        assert score.grade == GRADE_SKIP
        assert "extended" in score.reason

    def test_too_little_data_is_skipped_not_crashed(self):
        score = score_pair("AUDUSD", d1_uptrend(10), h4_gentle_uptrend(10), THR)
        assert score.grade == GRADE_SKIP
        assert "thiếu dữ liệu" in score.reason

    def test_metrics_expose_raw_numbers(self):
        score = score_pair("EURUSD", d1_uptrend(), h4_gentle_uptrend(), THR)
        for key in ("d1_slope_atr", "h4_dist_ema_atr", "h4_st_direction", "extended"):
            assert key in score.metrics


class TestFlipAge:
    def test_flip_on_latest_bar_is_zero(self):
        assert _flip_age([1, -1, 1]) == 0

    def test_flip_one_bar_earlier_is_one(self):
        assert _flip_age([1, -1, -1]) == 1

    def test_stable_series_is_none(self):
        assert _flip_age([1, 1, 1]) is None

    def test_warmup_boundary_is_none(self):
        assert _flip_age([None, 1, 1]) is None


class TestGradeGatesNegative:
    """Review H4: mutation testing showed the gates weren't pinned. Each test
    here kills one specific mutation of the grading logic."""

    def test_stale_flip_is_not_b(self):
        # kill: dropping `and recent_flip` from the B-gate
        h4 = append_wide_bars(h4_bounce_with_level(), 4, 0.3)
        state = frame_state(h4)
        assert state.st_direction == 1
        assert state.st_flip_bars_ago > THR.st_flip_recent_bars
        assert abs(state.dist_ema_atr) < THR.extended_min_atr
        score = score_pair("NZDUSD", d1_downtrend(), h4, THR)
        assert score.grade == GRADE_SKIP

    def test_bounce_without_level_is_not_b(self):
        # kill: dropping `and has_level` from the B-gate
        v_shape = append_wide_bars(series([100 - 0.3 * i for i in range(43)], spread=1.0), 3, 2.2)
        state = frame_state(v_shape)
        assert state.st_direction == 1
        assert state.st_flip_bars_ago <= THR.st_flip_recent_bars
        assert abs(state.dist_ema_atr) < THR.extended_min_atr
        score = score_pair("NZDUSD", d1_downtrend(), v_shape, THR)
        assert score.grade == GRADE_SKIP
        assert score.metrics["nearest_level"] is None

    def test_pullback_against_h4_supertrend_is_not_a(self):
        # kill: dropping `st_direction == trend.direction` from the A-gate
        h4 = series([100 - 0.2 * i for i in range(80)], spread=2.0)
        state = frame_state(h4)
        assert state.st_direction == -1
        assert abs(state.dist_ema_atr) <= THR.pullback_max_atr
        score = score_pair("EURUSD", d1_uptrend(), h4, THR)
        assert score.grade == GRADE_SKIP

    def test_extended_boundary_is_inclusive(self):
        # kill: `>=` -> `>` on the extended check
        h4 = h4_gentle_uptrend()
        exact = abs(frame_state(h4).dist_ema_atr)
        score = score_pair("EURUSD", d1_uptrend(), h4, replace(THR, extended_min_atr=exact))
        assert score.grade == GRADE_SKIP
        assert "extended" in score.reason

    def test_choppy_boundary_is_inclusive(self):
        # kill: `>=` -> `>` on the choppy check
        crosses = assess_trend(d1_choppy(), THR).crosses
        assert assess_trend(d1_choppy(), replace(THR, choppy_max_crosses=crosses)).choppy

    def test_flat_data_atr_zero_skips_instead_of_crashing(self):
        # review H1: stuck feed -> ATR = 0 must not ZeroDivisionError
        flat = series([100.0] * 60, spread=0.0)
        score = score_pair("EURUSD", flat, flat, THR)
        assert score.grade == GRADE_SKIP
        assert "ATR" in score.reason


class TestDxyAlignment:
    def test_xxxusd_long_aligns_with_weak_usd(self):
        assert dxy_alignment("EURUSD", 1, -1) == "thuận DXY"

    def test_xxxusd_long_conflicts_with_strong_usd(self):
        assert dxy_alignment("EURUSD", 1, 1) == "ngược DXY"

    def test_usdjpy_long_aligns_with_strong_usd(self):
        assert dxy_alignment("USDJPY", 1, 1) == "thuận DXY"

    def test_neutral_dxy_gives_no_note(self):
        assert dxy_alignment("EURUSD", 1, 0) == ""

    def test_non_usd_cross_gets_no_note(self):
        assert dxy_alignment("EURGBP", 1, 1) == ""
