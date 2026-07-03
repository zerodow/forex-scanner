from datetime import datetime, timedelta, timezone

import pytest

from screener.indicators import DOWN, UP, atr, ema, supertrend, true_ranges
from screener.models import Candle


def make_candle(i: int, open_: float, high: float, low: float, close: float) -> Candle:
    t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
    return Candle(time=t, open=open_, high=high, low=low, close=close)


def trending_candles(closes: list[float]) -> list[Candle]:
    return [make_candle(i, c - 0.2, c + 0.5, c - 0.5, c) for i, c in enumerate(closes)]


class TestEma:
    def test_constant_series_stays_constant(self):
        result = ema([5.0] * 30, 21)
        assert result[:20] == [None] * 20
        assert all(v == pytest.approx(5.0) for v in result[20:])

    def test_hand_computed_small_case(self):
        # period 3, k = 0.5; seed = SMA(1,2,3) = 2
        result = ema([1.0, 2.0, 3.0, 4.0, 5.0], 3)
        assert result == [None, None, pytest.approx(2.0), pytest.approx(3.0), pytest.approx(4.0)]

    def test_too_short_series_is_all_none(self):
        assert ema([1.0, 2.0], 21) == [None, None]

    def test_output_aligned_with_input(self):
        values = [float(i) for i in range(50)]
        assert len(ema(values, 21)) == len(values)

    def test_rejects_bad_period(self):
        with pytest.raises(ValueError):
            ema([1.0], 0)


class TestAtr:
    def test_hand_computed_rma_case(self):
        candles = [
            make_candle(0, 9, 10, 8, 9),     # TR = 2 (no prev close)
            make_candle(1, 10, 11, 9, 10),   # TR = max(2, |11-9|, |9-9|) = 2
            make_candle(2, 13, 14, 10, 13),  # TR = max(4, |14-10|, |10-10|) = 4
        ]
        assert true_ranges(candles) == [2, 2, 4]
        # period 2: seed = (2+2)/2 = 2, then RMA = (2*1 + 4)/2 = 3
        assert atr(candles, 2) == [None, pytest.approx(2.0), pytest.approx(3.0)]

    def test_too_short_series_is_all_none(self):
        candles = [make_candle(0, 9, 10, 8, 9)]
        assert atr(candles, 10) == [None]


class TestSupertrend:
    def test_uptrend_ends_bullish_with_line_below_price(self):
        closes = [100.0 + i for i in range(40)]
        candles = trending_candles(closes)
        values, directions = supertrend(candles, 10, 3.0)
        assert directions[-1] == UP
        assert values[-1] < candles[-1].close
        assert all(d is None for d in directions[:9])

    def test_crash_flips_to_downtrend(self):
        closes = [100.0 + i for i in range(40)] + [139.0 - 4 * i for i in range(10)]
        candles = trending_candles(closes)
        _, directions = supertrend(candles, 10, 3.0)
        assert directions[39] == UP
        assert directions[-1] == DOWN

    def test_warmup_shorter_than_period_all_none(self):
        candles = trending_candles([100.0, 101.0, 102.0])
        values, directions = supertrend(candles, 10, 3.0)
        assert values == [None] * 3
        assert directions == [None] * 3

    def test_does_not_mutate_input(self):
        candles = trending_candles([100.0 + i for i in range(30)])
        snapshot = list(candles)
        supertrend(candles, 10, 3.0)
        assert candles == snapshot
