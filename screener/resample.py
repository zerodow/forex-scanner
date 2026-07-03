"""Aggregate 1h candles into H4 buckets (used for the Yahoo DXY path only —
the main pairs come from TwelveData with native 4h bars).

`offset_hours` shifts the bucket grid: offset 0 -> 00/04/08... UTC,
offset 1 -> 01/05/09... UTC (TwelveData's grid, so DXY aligns with the pairs).

Completeness is TIME-based, not bar-count-based: market-closed hours around
weekends/holidays legitimately leave buckets short of 4 bars, and those
buckets are still real, finished H4 candles. A bucket is complete once its
4h window has elapsed at `now` and none of its source bars is still forming.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .models import Candle

BUCKET_SPAN = timedelta(hours=4)


def to_h4(hourly: list[Candle], offset_hours: int = 0, *, now: datetime) -> list[Candle]:
    buckets: dict[datetime, list[Candle]] = {}
    for c in hourly:
        shifted = c.time - timedelta(hours=offset_hours)
        bucket_open = shifted.replace(
            hour=(shifted.hour // 4) * 4, minute=0, second=0, microsecond=0
        ) + timedelta(hours=offset_hours)
        buckets.setdefault(bucket_open, []).append(c)

    out: list[Candle] = []
    for bucket_open in sorted(buckets):
        bars = sorted(buckets[bucket_open], key=lambda b: b.time)
        window_elapsed = bucket_open + BUCKET_SPAN <= now
        out.append(
            Candle(
                time=bucket_open,
                open=bars[0].open,
                high=max(b.high for b in bars),
                low=min(b.low for b in bars),
                close=bars[-1].close,
                complete=window_elapsed and all(b.complete for b in bars),
            )
        )
    return out
