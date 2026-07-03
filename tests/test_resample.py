from datetime import datetime, timedelta, timezone

from screener.models import Candle
from screener.resample import to_h4

DAY = datetime(2026, 1, 5, tzinfo=timezone.utc)  # a Monday
FAR_FUTURE = datetime(2026, 2, 1, tzinfo=timezone.utc)


def hourly(start_hour: int, n: int, base: float = 100.0, day: datetime = DAY) -> list[Candle]:
    out = []
    for i in range(n):
        t = day + timedelta(hours=start_hour + i)
        price = base + i
        out.append(Candle(time=t, open=price, high=price + 1, low=price - 1, close=price + 0.5))
    return out


class TestToH4:
    def test_eight_hourly_bars_make_two_full_buckets(self):
        result = to_h4(hourly(0, 8), now=FAR_FUTURE)
        assert len(result) == 2
        first, second = result
        assert first.time.hour == 0 and second.time.hour == 4
        assert first.complete and second.complete
        # bucket 1 covers prices 100..103
        assert first.open == 100.0
        assert first.high == 104.0   # last bar high = 103 + 1
        assert first.low == 99.0     # first bar low = 100 - 1
        assert first.close == 103.5  # last bar close

    def test_bucket_incomplete_while_window_still_open(self):
        # 6 bars: second bucket (04:00-08:00) has 2 bars; now = 07:00 -> window open
        result = to_h4(hourly(0, 6), now=DAY + timedelta(hours=7))
        assert result[0].complete
        assert not result[1].complete

    def test_short_bucket_after_market_gap_is_still_complete(self):
        # Regression (review H2): FX/index sessions leave buckets with <4 bars
        # around weekends. Once the 4h window has elapsed those buckets are
        # real closed candles and must NOT be dropped.
        gap_bucket = hourly(22, 2)  # e.g. Sunday session opens 22:00 -> 2 bars
        result = to_h4(gap_bucket, now=FAR_FUTURE)
        assert len(result) == 1
        assert result[0].complete

    def test_offset_shifts_grid(self):
        # offset 1 -> buckets open at 01/05/09... like TwelveData's 4h grid
        result = to_h4(hourly(1, 8), offset_hours=1, now=FAR_FUTURE)
        assert [c.time.hour for c in result] == [1, 5]
        assert all(c.complete for c in result)

    def test_forming_hourly_bar_poisons_its_bucket(self):
        bars = hourly(0, 4)
        bars[-1] = Candle(
            time=bars[-1].time, open=bars[-1].open, high=bars[-1].high,
            low=bars[-1].low, close=bars[-1].close, complete=False,
        )
        result = to_h4(bars, now=FAR_FUTURE)
        assert len(result) == 1
        assert not result[0].complete

    def test_input_not_mutated(self):
        bars = hourly(0, 8)
        snapshot = list(bars)
        to_h4(bars, now=FAR_FUTURE)
        assert bars == snapshot
