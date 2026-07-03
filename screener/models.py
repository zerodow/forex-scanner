"""Immutable market-data primitives shared by every module."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))  # single definition, imported everywhere


@dataclass(frozen=True, slots=True)
class Candle:
    """One OHLC bar.

    `time` is the bar's *open* time in UTC.
    `complete` is False while the bar is still forming — indicator maths must
    only ever run on completed bars, otherwise scores drift intra-bar.
    """

    time: datetime
    open: float
    high: float
    low: float
    close: float
    complete: bool = True


def closed_only(candles: list[Candle]) -> list[Candle]:
    """Return only fully-closed bars (new list, input untouched)."""
    return [c for c in candles if c.complete]
