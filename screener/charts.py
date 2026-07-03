"""PNG chart rendering: one image, D1 panel on top + H4 panel below, with
EMA21, Supertrend (green/red) and detected levels — the trader's two-timeframe
view in a single glance. Heavy deps (mplfinance/pandas) are imported lazily so
the core screener keeps working if they are missing.
"""
from __future__ import annotations

import math
from pathlib import Path

from .indicators import DOWN, UP, atr, ema, supertrend
from .levels import find_levels
from .models import Candle

SHOW_BARS = 90
EMA_PERIOD = 21


def _panel(ax, candles: list[Candle], label: str, draw_levels: bool) -> None:
    import mplfinance as mpf
    import pandas as pd

    closes = [c.close for c in candles]
    ema21 = ema(closes, EMA_PERIOD)
    st_values, st_dirs = supertrend(candles)

    shown = candles[-SHOW_BARS:]
    index = pd.DatetimeIndex([c.time for c in shown])
    df = pd.DataFrame(
        {
            "Open": [c.open for c in shown],
            "High": [c.high for c in shown],
            "Low": [c.low for c in shown],
            "Close": [c.close for c in shown],
        },
        index=index,
    )

    def tail(values, when=None):
        cut = values[-SHOW_BARS:]
        picked = [
            v if v is not None and (when is None or when[i]) else math.nan
            for i, v in enumerate(cut)
        ]
        return pd.Series(picked, index=index)

    dirs_tail = st_dirs[-SHOW_BARS:]
    addplots = [
        mpf.make_addplot(tail(ema21), ax=ax, color="orange", width=1.2),
        mpf.make_addplot(
            tail(st_values, [d == UP for d in dirs_tail]), ax=ax, color="green", width=1.0
        ),
        mpf.make_addplot(
            tail(st_values, [d == DOWN for d in dirs_tail]), ax=ax, color="red", width=1.0
        ),
    ]
    mpf.plot(df, type="candle", ax=ax, addplot=addplots, axtitle=label, xrotation=15)

    if draw_levels:
        atr_now = atr(candles, 14)[-1]
        if atr_now:
            close_now = candles[-1].close
            nearby = [
                lv for lv in find_levels(candles, atr_now)
                if abs(lv.price - close_now) <= 3 * atr_now  # only levels in play
            ]
            for level in sorted(nearby, key=lambda lv: -lv.touches)[:6]:
                ax.axhline(y=level.price, linestyle="--", linewidth=0.8, color="gray")


def render_pair_chart(
    symbol: str, d1: list[Candle], h4: list[Candle], title: str, out_path: Path
) -> Path:
    import logging

    import matplotlib

    matplotlib.use("Agg")  # headless — never try to open a window
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    import matplotlib.pyplot as plt
    import mplfinance as mpf

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig = mpf.figure(style="charles", figsize=(11, 8.5))
    try:
        ax_d1 = fig.add_subplot(2, 1, 1)
        ax_h4 = fig.add_subplot(2, 1, 2)
        _panel(ax_d1, d1, f"{symbol} D1", draw_levels=False)
        _panel(ax_h4, h4, f"{symbol} H4", draw_levels=True)
        fig.suptitle(title, fontsize=12)
        fig.savefig(out_path, dpi=110, bbox_inches="tight")
    finally:
        plt.close(fig)  # never leak figures in a long-lived process
    return out_path
