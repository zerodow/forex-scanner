"""CLI entry point: `run` (screen + report), `news` (daily brief),
`chart` (PNG), `calibrate` (TradingView comparison).

Error philosophy (review M1/M3/H1): the report is the product, telemetry is
optional. Per-pair failures degrade to ⚠️ entries; logging/chart failures go
to stderr; only a run with zero scored pairs exits EXIT_ERROR. Errors always
reach stderr even under --quiet.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from .charts import render_pair_chart
from .config import AppConfig, ConfigError, load_config, load_dotenv
from .datasource import DataSourceError, TwelveDataClient, YahooClient
from .dxy import DxyBias, assess_dxy
from .indicators import UP, atr, ema, supertrend
from .models import VN_TZ, Candle, closed_only
from .news import (
    affected_symbols,
    events_on_vn_date,
    load_calendar,
    upcoming_events,
    week_highlights,
)
from .output import (
    EXIT_ERROR,
    Report,
    exit_code,
    has_setups,
    to_dict,
    to_json,
    to_text,
)
from .resample import to_h4
from .runlog import backfill_outcomes, write_run
from .scoring import GRADE_A, GRADE_B, score_pair

MIN_BARS_FOR_EMA21 = 21


def _twelvedata(cfg: AppConfig) -> TwelveDataClient:
    return TwelveDataClient(
        api_key=os.environ.get("TWELVEDATA_API_KEY", ""),
        min_call_interval_s=cfg.data.min_call_interval_s,
    )


def _fetch_dxy(cfg: AppConfig, yahoo: YahooClient, now: datetime) -> tuple[list[Candle], list[Candle]]:
    d1 = closed_only(yahoo.fetch(cfg.dxy.symbol, "1d", "6mo"))
    hourly = closed_only(yahoo.fetch(cfg.dxy.symbol, "60m", "1mo"))
    h4 = closed_only(to_h4(hourly, offset_hours=cfg.dxy.h4_offset_hours, now=now))
    return d1, h4


def _fetch_pair(cfg: AppConfig, client: TwelveDataClient, symbol: str) -> tuple[list[Candle], list[Candle]]:
    provider_symbol = cfg.watchlist.get(symbol)
    if provider_symbol is None:
        known = ", ".join([*cfg.watchlist, "DXY"])
        raise ConfigError(f"'{symbol}' không có trong watchlist. Có: {known}")
    d1 = closed_only(client.fetch(provider_symbol, "1day", cfg.data.d1_outputsize))
    h4 = closed_only(client.fetch(provider_symbol, "4h", cfg.data.h4_outputsize))
    return d1, h4


# ---------------------------------------------------------------- news helpers

def _event_dict(event, now: datetime) -> dict:
    return {
        "title": event.title,
        "currency": event.currency,
        "impact": event.impact,
        "time_utc": event.time_utc.isoformat(),
        "time_vn": f"{event.time_utc.astimezone(VN_TZ):%H:%M}",
        "minutes_until": round((event.time_utc - now).total_seconds() / 60),
    }


def _news_flags(cfg: AppConfig, root: Path, now: datetime, news_fetch, use_cache: bool) -> tuple[dict, str | None]:
    """symbol -> upcoming high-impact events. Never raises: a dead calendar
    degrades to a warning — news must not break the screen (design principle)."""
    try:
        events, warning = load_calendar(
            root, now, cfg.news.feed_url, fetch=news_fetch, use_cache=use_cache
        )
    except Exception as err:  # noqa: BLE001 — any calendar failure degrades
        return {}, f"lịch tin không khả dụng: {err}"
    soon = upcoming_events(events, now, cfg.news.flag_window_hours, cfg.news.impact_levels)
    flags: dict[str, list[dict]] = {}
    for event in soon:
        symbols = affected_symbols(event.currency, list(cfg.watchlist), cfg.news.extra_currency_map)
        for symbol in symbols:
            flags.setdefault(symbol, []).append(_event_dict(event, now))
    return flags, warning


# ---------------------------------------------------------------- run

def cmd_run(
    args: argparse.Namespace,
    cfg: AppConfig,
    td_client: TwelveDataClient | None = None,
    yahoo_client: YahooClient | None = None,
    news_fetch=None,
) -> int:
    now = datetime.now(timezone.utc)
    yahoo = yahoo_client or YahooClient()
    errors: dict[str, str] = {}

    try:
        dxy_d1, dxy_h4 = _fetch_dxy(cfg, yahoo, now)
        bias = assess_dxy(dxy_d1, dxy_h4, cfg.thresholds)
    except Exception as err:  # noqa: BLE001 — DXY is context, not the product
        bias = DxyBias(0, "DXY: không có dữ liệu", {"error": str(err)})
        errors["DXY"] = str(err)

    client = td_client or _twelvedata(cfg)
    scores = []
    pair_data: dict[str, tuple[list[Candle], list[Candle]]] = {}
    for symbol in cfg.watchlist:
        try:
            d1, h4 = _fetch_pair(cfg, client, symbol)
            pair_data[symbol] = (d1, h4)
            scores.append(score_pair(symbol, d1, h4, cfg.thresholds, bias.strength))
        except Exception as err:  # noqa: BLE001 — one bad pair must not kill the run
            errors[symbol] = str(err)

    if not scores:
        for symbol, message in errors.items():
            print(f"Lỗi {symbol}: {message}", file=sys.stderr)
        return EXIT_ERROR

    news_flags, news_warning = _news_flags(cfg, args.root, now, news_fetch, use_cache=not args.no_log)

    chart_paths: list[str] = []
    if args.charts:
        stamp = now.strftime("%Y%m%dT%H%MZ")
        for score in scores:
            if score.grade not in (GRADE_A, GRADE_B):
                continue
            try:
                d1, h4 = pair_data[score.symbol]
                path = render_pair_chart(
                    score.symbol, d1, h4,
                    title=f"{score.symbol} [{score.grade}] {score.reason}",
                    out_path=args.root / "logs" / "charts" / stamp / f"{score.symbol}.png",
                )
                chart_paths.append(str(path))
            except Exception as err:  # noqa: BLE001 — a chart is decoration
                errors[f"{score.symbol} (chart)"] = str(err)

    report = Report(
        run_time_utc=now, dxy=bias, scores=scores, errors=errors,
        news_flags=news_flags, news_warning=news_warning, charts=chart_paths,
    )

    # 1) the report itself — the product
    if args.format == "json":
        print(to_json(report))
    elif not (args.quiet and not has_setups(report)):
        print(to_text(report))
    # 2) errors always reach stderr, even under --quiet (review M3)
    for symbol, message in errors.items():
        print(f"⚠️ {symbol}: {message}", file=sys.stderr)
    # 3) telemetry last; its failure must never destroy the report (review M1)
    if not args.no_log:
        try:
            write_run(args.root, to_dict(report))
            prices_now = {
                s.symbol: s.metrics["h4_close"] for s in scores if "h4_close" in s.metrics
            }
            backfill_outcomes(args.root, prices_now, now)
        except Exception as err:  # noqa: BLE001
            print(f"⚠️ ghi log thất bại: {err}", file=sys.stderr)
    return exit_code(report)


# ---------------------------------------------------------------- news

def cmd_news(args: argparse.Namespace, cfg: AppConfig) -> int:
    now = datetime.now(timezone.utc)
    events, warning = load_calendar(args.root, now, cfg.news.feed_url)
    todays = events_on_vn_date(events, now, cfg.news.impact_levels)
    later = week_highlights(events, now, cfg.news.impact_levels)

    if args.format == "json":
        payload = {
            "date_vn": f"{now.astimezone(VN_TZ):%Y-%m-%d}",
            "warning": warning,
            "today": [
                {**_event_dict(e, now),
                 "symbols": affected_symbols(e.currency, list(cfg.watchlist), cfg.news.extra_currency_map)}
                for e in todays
            ],
            "later_this_week": [_event_dict(e, now) for e in later],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    vn_now = now.astimezone(VN_TZ)
    print(f"📅 Tin high-impact hôm nay ({vn_now:%d/%m}) · giờ VN")
    if warning:
        print(f"⚠ {warning}")
    if not todays:
        print("Không có tin high-impact hôm nay.")
    for event in todays:
        symbols = affected_symbols(event.currency, list(cfg.watchlist), cfg.news.extra_currency_map)
        touched = ", ".join(symbols) if symbols else "—"
        print(f"{event.time_utc.astimezone(VN_TZ):%H:%M}  {event.currency:<4} {event.title} → {touched}")
    if later:
        print("⏰ Tuần này còn:")
        for event in later[:8]:
            when = event.time_utc.astimezone(VN_TZ)
            print(f"  {when:%d/%m %H:%M}  {event.currency:<4} {event.title}")
    return 0


# ---------------------------------------------------------------- chart

def cmd_chart(args: argparse.Namespace, cfg: AppConfig) -> int:
    symbol = args.symbol.upper()
    now = datetime.now(timezone.utc)
    if symbol == "DXY":
        d1, h4 = _fetch_dxy(cfg, YahooClient(), now)
        title = f"DXY ({cfg.dxy.symbol})"
    else:
        d1, h4 = _fetch_pair(cfg, _twelvedata(cfg), symbol)
        score = score_pair(symbol, d1, h4, cfg.thresholds)
        title = f"{symbol} [{score.grade}] {score.reason}"
    out = Path(args.out) if args.out else (
        args.root / "logs" / "charts" / "manual" / f"{symbol}_{now:%Y%m%dT%H%M}Z.png"
    )
    path = render_pair_chart(symbol, d1, h4, title=title, out_path=out)
    print(f"📈 {path}")
    return 0


# ---------------------------------------------------------------- calibrate

def _describe_frame(name: str, candles: list[Candle]) -> list[str]:
    if len(candles) < MIN_BARS_FOR_EMA21:
        return [f"{name}: chỉ có {len(candles)} nến — không đủ tính EMA21"]
    closes = [c.close for c in candles]
    ema21 = ema(closes, 21)
    atr14 = atr(candles, 14)
    st_values, st_dirs = supertrend(candles, 10, 3.0)
    last = candles[-1]
    direction = "UP" if st_dirs[-1] == UP else "DOWN"
    lines = [
        f"[{name}] {len(candles)} nến đã đóng · nến cuối mở {last.time:%Y-%m-%d %H:%M} UTC"
        f" ({last.time.astimezone(VN_TZ):%d/%m %H:%M} VN)",
        f"  close cuối     : {last.close:.5f}",
        f"  EMA21          : {ema21[-1]:.5f}",
        f"  ATR14          : {atr14[-1]:.5f}",
        f"  Supertrend(10,3): {st_values[-1]:.5f} [{direction}]",
        "  3 nến gần nhất (so biên nến với TradingView):",
    ]
    if len(candles) < 60:
        lines.append("  ⚠ chuỗi <60 nến — EMA seed chưa hội tụ, đừng so EMA với TradingView")
    for c in candles[-3:]:
        lines.append(
            f"    {c.time:%Y-%m-%d %H:%M} UTC ({c.time.astimezone(VN_TZ):%d/%m %H:%M} VN)"
            f"  O={c.open:.5f} H={c.high:.5f} L={c.low:.5f} C={c.close:.5f}"
        )
    return lines


def cmd_calibrate(args: argparse.Namespace, cfg: AppConfig) -> int:
    symbol = args.symbol.upper()
    now = datetime.now(timezone.utc)
    if symbol == "DXY":
        d1, h4 = _fetch_dxy(cfg, YahooClient(), now)
        source = f"Yahoo {cfg.dxy.symbol} (H4 tổng hợp từ 60m, offset {cfg.dxy.h4_offset_hours}h)"
    else:
        d1, h4 = _fetch_pair(cfg, _twelvedata(cfg), symbol)
        source = f"TwelveData {cfg.watchlist[symbol]}"
    print(f"=== Calibrate {symbol} · nguồn: {source} ===")
    for line in _describe_frame("D1", d1):
        print(line)
    for line in _describe_frame("H4", h4):
        print(line)
    print()
    print("Đối chiếu với TradingView: mở đúng cặp, so (1) giờ mở 3 nến H4 cuối,")
    print("(2) giá trị EMA21 D1/H4, (3) hướng Supertrend. Với DXY lệch biên nến ->")
    print("chỉnh [dxy] h4_offset_hours trong config.toml. Với cặp TwelveData lệch")
    print("biên nến -> báo lại kết quả so sánh (cần chuyển sang gộp từ nến 1h).")
    return 0


# ---------------------------------------------------------------- wiring

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="forex-screener", description="Daily watchlist screener (BRD v1)")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Quét watchlist, in bảng A/B/Skip + DXY bias + cờ tin")
    run.add_argument("--format", choices=["text", "json"], default="text")
    run.add_argument("--quiet", action="store_true", help="Im lặng nếu không có cặp A/B")
    run.add_argument("--charts", action="store_true", help="Vẽ PNG cho các cặp A/B")
    run.add_argument("--no-log", action="store_true", help="Không ghi logs/ (kể cả cache lịch tin)")
    run.set_defaults(handler=cmd_run)

    news = sub.add_parser("news", help="Brief tin high-impact hôm nay + highlight tuần (giờ VN)")
    news.add_argument("--format", choices=["text", "json"], default="text")
    news.set_defaults(handler=cmd_news)

    chart = sub.add_parser("chart", help="Vẽ PNG 2 panel D1+H4 cho một cặp")
    chart.add_argument("symbol", help="Ví dụ: XAUUSD hoặc DXY")
    chart.add_argument("--out", default=None, help="Đường dẫn file PNG")
    chart.set_defaults(handler=cmd_chart)

    cal = sub.add_parser("calibrate", help="In nến + indicator để đối chiếu TradingView")
    cal.add_argument("symbol", help="Ví dụ: XAUUSD, EURUSD hoặc DXY")
    cal.set_defaults(handler=cmd_calibrate)
    return parser


def main(argv: list[str] | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env")
    args = build_parser().parse_args(argv)
    args.root = root
    try:
        cfg = load_config(root)
        return args.handler(args, cfg)
    except (ConfigError, DataSourceError) as err:
        print(f"Lỗi: {err}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as err:  # noqa: BLE001 — a crash must never look like "no setups"
        print(f"Lỗi không lường trước ({type(err).__name__}): {err}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
