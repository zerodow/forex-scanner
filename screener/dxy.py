"""USD bias from DXY D1 + H4 (BRD 3.5) — a majority vote of four signals."""
from __future__ import annotations

from dataclasses import dataclass

from .config import Thresholds
from .indicators import atr
from .models import Candle
from .scoring import ATR_PERIOD, MIN_BARS, assess_trend, frame_state


@dataclass(frozen=True)
class DxyBias:
    strength: int  # +1 USD mạnh / -1 USD yếu / 0 trung tính
    text: str
    metrics: dict


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def bias_from_total(total: int) -> tuple[int, str]:
    """Majority rule: a clear bias needs at least 2 net votes out of 4."""
    if total >= 2:
        return 1, "DXY: mạnh, nghiêng long USD"
    if total <= -2:
        return -1, "DXY: yếu, nghiêng short USD"
    return 0, "DXY: trung tính"


def assess_dxy(d1: list[Candle], h4: list[Candle], thr: Thresholds) -> DxyBias:
    if len(d1) < MIN_BARS or len(h4) < MIN_BARS:
        return DxyBias(0, "DXY: thiếu dữ liệu", {"bars_d1": len(d1), "bars_h4": len(h4)})
    atr_d1 = atr(d1, ATR_PERIOD)[-1]
    atr_h4 = atr(h4, ATR_PERIOD)[-1]
    if not atr_d1 or not atr_h4 or atr_d1 <= 0 or atr_h4 <= 0:
        return DxyBias(0, "DXY: dữ liệu bất thường (ATR = 0)", {})

    trend = assess_trend(d1, thr)
    f_d1 = frame_state(d1)
    f_h4 = frame_state(h4)

    votes = [
        _sign(f_d1.dist_ema_atr),   # price side of D1 EMA
        _sign(trend.slope_atr),     # D1 EMA slope
        f_d1.st_direction,          # D1 Supertrend
        f_h4.st_direction,          # H4 Supertrend
    ]
    strength, text = bias_from_total(sum(votes))

    return DxyBias(
        strength=strength,
        text=text,
        metrics={
            "votes": votes,
            "d1_dist_ema_atr": round(f_d1.dist_ema_atr, 3),
            "d1_slope_atr": round(trend.slope_atr, 3),
            "d1_st_direction": f_d1.st_direction,
            "h4_st_direction": f_h4.st_direction,
            "d1_choppy": trend.choppy,
        },
    )
