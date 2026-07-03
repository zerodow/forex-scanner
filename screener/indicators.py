"""EMA / ATR / Supertrend, hand-rolled to match TradingView semantics.

TradingView specifics we replicate:
- ATR uses Wilder/RMA smoothing (ta.atr) seeded with SMA, NOT a simple
  moving average of true ranges.
- EMA here seeds with the SMA of the first `period` values. Pine's ta.ema
  actually seeds with the first raw value; the difference decays to ~1e-5
  after 100+ bars (our series are 130/250 bars), but do NOT compare EMA
  against TradingView on short series (<60 bars) — the seed still shows.
- Supertrend(10,3) derives bands from hl2 +/- mult*ATR with the usual
  carry-forward final-band rules; direction flips when close crosses the band.

All functions return new lists aligned 1:1 with the input (None during the
warm-up window) and never mutate their inputs.
"""
from __future__ import annotations

from .models import Candle

UP = 1
DOWN = -1


def ema(values: list[float], period: int) -> list[float | None]:
    if period <= 0:
        raise ValueError(f"EMA period must be positive, got {period}")
    n = len(values)
    if n < period:
        return [None] * n
    out: list[float | None] = [None] * (period - 1)
    prev = sum(values[:period]) / period
    out.append(prev)
    k = 2 / (period + 1)
    for value in values[period:]:
        prev = value * k + prev * (1 - k)
        out.append(prev)
    return out


def true_ranges(candles: list[Candle]) -> list[float]:
    out: list[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            out.append(c.high - c.low)
        else:
            prev_close = candles[i - 1].close
            out.append(max(c.high - c.low, abs(c.high - prev_close), abs(c.low - prev_close)))
    return out


def atr(candles: list[Candle], period: int = 10) -> list[float | None]:
    if period <= 0:
        raise ValueError(f"ATR period must be positive, got {period}")
    trs = true_ranges(candles)
    n = len(trs)
    if n < period:
        return [None] * n
    out: list[float | None] = [None] * (period - 1)
    prev = sum(trs[:period]) / period
    out.append(prev)
    for tr in trs[period:]:
        prev = (prev * (period - 1) + tr) / period
        out.append(prev)
    return out


def supertrend(
    candles: list[Candle], period: int = 10, multiplier: float = 3.0
) -> tuple[list[float | None], list[int | None]]:
    """Return (line_values, directions); direction is UP(+1) or DOWN(-1)."""
    atrs = atr(candles, period)
    n = len(candles)
    values: list[float | None] = [None] * n
    directions: list[int | None] = [None] * n

    prev_upper: float | None = None
    prev_lower: float | None = None
    prev_dir: int | None = None

    for i, c in enumerate(candles):
        if atrs[i] is None:
            continue
        hl2 = (c.high + c.low) / 2
        basic_upper = hl2 + multiplier * atrs[i]
        basic_lower = hl2 - multiplier * atrs[i]

        if prev_upper is None or prev_lower is None or prev_dir is None:
            final_upper, final_lower = basic_upper, basic_lower
            direction = DOWN  # Pine starts every Supertrend in a downtrend
        else:
            prev_close = candles[i - 1].close
            final_upper = (
                basic_upper if basic_upper < prev_upper or prev_close > prev_upper else prev_upper
            )
            final_lower = (
                basic_lower if basic_lower > prev_lower or prev_close < prev_lower else prev_lower
            )
            if prev_dir == DOWN:
                direction = UP if c.close > final_upper else DOWN
            else:
                direction = DOWN if c.close < final_lower else UP

        values[i] = final_lower if direction == UP else final_upper
        directions[i] = direction
        prev_upper, prev_lower, prev_dir = final_upper, final_lower, direction

    return values, directions
