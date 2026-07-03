"""Grade each pair A / B / SKIP per Kelvin's playbook (BRD 3.3-3.4).

Every threshold comes from config; every raw measurement lands in
`PairScore.metrics` so borderline cases stay visible in JSON output instead
of hiding behind a label (anti "cliff effect").
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import Thresholds
from .indicators import atr, ema, supertrend
from .levels import find_levels, nearest_level
from .models import Candle

EMA_PERIOD = 21
ATR_PERIOD = 14
SLOPE_LOOKBACK = 5
CROSS_WINDOW = 10
MIN_BARS = 40  # EMA21 + slope lookback + sane warm-up

GRADE_A = "A"
GRADE_B = "B"
GRADE_SKIP = "SKIP"


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


@dataclass(frozen=True)
class FrameState:
    close: float
    ema21: float
    atr14: float
    dist_ema_atr: float          # (close - ema21) / atr14, signed
    st_direction: int
    st_flip_bars_ago: int | None  # 0 = flipped on the latest bar; None = stable


def frame_state(candles: list[Candle]) -> FrameState:
    closes = [c.close for c in candles]
    ema21 = ema(closes, EMA_PERIOD)
    atr14 = atr(candles, ATR_PERIOD)
    _, st_dirs = supertrend(candles)
    return FrameState(
        close=closes[-1],
        ema21=ema21[-1],
        atr14=atr14[-1],
        dist_ema_atr=(closes[-1] - ema21[-1]) / atr14[-1],
        st_direction=st_dirs[-1],
        st_flip_bars_ago=_flip_age(st_dirs),
    )


def _flip_age(directions: list[int | None]) -> int | None:
    last = directions[-1]
    age = 0
    for d in reversed(directions[:-1]):
        if d is None:
            return None
        if d != last:
            return age
        age += 1
    return None


@dataclass(frozen=True)
class TrendState:
    direction: int      # +1 up / -1 down / 0 unclear
    clear: bool
    choppy: bool
    slope_atr: float
    bars_one_side: int
    crosses: int


def assess_trend(candles: list[Candle], thr: Thresholds) -> TrendState:
    closes = [c.close for c in candles]
    ema21 = ema(closes, EMA_PERIOD)
    atr14 = atr(candles, ATR_PERIOD)
    diffs = [c - e for c, e in zip(closes, ema21) if e is not None]

    side = _sign(diffs[-1])
    bars_one_side = 0
    for d in reversed(diffs):
        if _sign(d) != side or side == 0:
            break
        bars_one_side += 1

    window = [_sign(d) for d in diffs[-CROSS_WINDOW:]]
    window = [s for s in window if s != 0]  # exact EMA touches are not crossings
    crosses = sum(1 for prev, cur in zip(window, window[1:]) if prev != cur)
    slope_atr = (ema21[-1] - ema21[-1 - SLOPE_LOOKBACK]) / atr14[-1]

    choppy = crosses >= thr.choppy_max_crosses
    direction = side if bars_one_side >= 2 else 0
    clear = (
        not choppy
        and direction != 0
        and bars_one_side >= thr.trend_min_bars_one_side
        and abs(slope_atr) >= thr.trend_min_slope_atr
        and _sign(slope_atr) == direction
    )
    return TrendState(direction, clear, choppy, slope_atr, bars_one_side, crosses)


@dataclass(frozen=True)
class PairScore:
    symbol: str
    grade: str
    reason: str
    direction: int  # expected watch direction: +1 long / -1 short / 0
    dxy_note: str
    metrics: dict


def dxy_alignment(symbol: str, direction: int, dxy_strength: int) -> str:
    """USD-leg check: does the setup trade in the same direction the DXY bias
    pushes the USD? (BRD 3.5 — a priority note, never a grade change)."""
    if direction == 0 or dxy_strength == 0:
        return ""
    if not (symbol.startswith("USD") or symbol.endswith("USD")):
        return ""  # crosses without a USD leg get no DXY note
    usd_is_quote = symbol.endswith("USD")
    implied_usd = -direction if usd_is_quote else direction
    return "thuận DXY" if implied_usd == dxy_strength else "ngược DXY"


def _label(direction: int) -> str:
    return "tăng" if direction > 0 else "giảm"


def score_pair(
    symbol: str,
    d1: list[Candle],
    h4: list[Candle],
    thr: Thresholds,
    dxy_strength: int = 0,
) -> PairScore:
    if len(d1) < MIN_BARS or len(h4) < MIN_BARS:
        return PairScore(
            symbol, GRADE_SKIP, f"thiếu dữ liệu (D1={len(d1)}, H4={len(h4)} nến)", 0, "", {}
        )
    atr_d1 = atr(d1, ATR_PERIOD)[-1]
    atr_h4 = atr(h4, ATR_PERIOD)[-1]
    if not atr_d1 or not atr_h4 or atr_d1 <= 0 or atr_h4 <= 0:
        # flat/stuck feed — every ATR-normalized measure would divide by zero
        return PairScore(symbol, GRADE_SKIP, "dữ liệu bất thường (ATR = 0)", 0, "", {})

    trend = assess_trend(d1, thr)
    f_d1 = frame_state(d1)
    f_h4 = frame_state(h4)
    levels = find_levels(h4, f_h4.atr14)
    near = nearest_level(levels, f_h4.close, f_h4.atr14)
    abs_dist = abs(f_h4.dist_ema_atr)
    extended = abs_dist >= thr.extended_min_atr

    metrics = {
        "d1_direction": trend.direction,
        "d1_clear": trend.clear,
        "d1_choppy": trend.choppy,
        "d1_slope_atr": round(trend.slope_atr, 3),
        "d1_bars_one_side": trend.bars_one_side,
        "d1_crosses_10bars": trend.crosses,
        "d1_dist_ema_atr": round(f_d1.dist_ema_atr, 3),
        "d1_st_direction": f_d1.st_direction,
        "h4_close": f_h4.close,
        "h4_ema21": round(f_h4.ema21, 6),
        "h4_atr14": round(f_h4.atr14, 6),
        "h4_dist_ema_atr": round(f_h4.dist_ema_atr, 3),
        "h4_st_direction": f_h4.st_direction,
        "h4_st_flip_bars_ago": f_h4.st_flip_bars_ago,
        "nearest_level": round(near[0].price, 6) if near else None,
        "nearest_level_dist_atr": round(near[1], 3) if near else None,
        "nearest_level_touches": near[0].touches if near else None,
        "extended": extended,
    }

    def skip(reason: str) -> PairScore:
        return PairScore(symbol, GRADE_SKIP, reason, 0, "", metrics)

    if trend.choppy:
        return skip(f"D1 choppy (cắt EMA {trend.crosses} lần/10 nến)")
    if extended:
        return skip(f"giá extended {abs_dist:.1f}×ATR khỏi EMA H4")

    is_pullback = abs_dist <= thr.pullback_max_atr
    if trend.clear and is_pullback and f_h4.st_direction == trend.direction:
        direction = trend.direction
        reason = f"D1 {_label(direction)} rõ, H4 pullback về EMA cùng chiều ({abs_dist:.1f}×ATR)"
        return PairScore(
            symbol, GRADE_A, reason, direction,
            dxy_alignment(symbol, direction, dxy_strength), metrics,
        )

    recent_flip = (
        f_h4.st_flip_bars_ago is not None
        and f_h4.st_flip_bars_ago <= thr.st_flip_recent_bars
    )
    has_level = near is not None and near[1] <= thr.level_max_dist_atr
    if (
        trend.direction != 0
        and f_h4.st_direction == -trend.direction
        and recent_flip
        and has_level
    ):
        direction = -trend.direction
        reason = (
            f"bounce ngược D1 {_label(trend.direction)}, ST H4 mới flip"
            f", level {near[0].price:.5g} ({near[0].touches} lần chạm)"
        )
        return PairScore(
            symbol, GRADE_B, reason, direction,
            dxy_alignment(symbol, direction, dxy_strength), metrics,
        )

    return skip("cấu trúc không rõ")
