"""Load config.toml + .env into frozen config objects; fail fast on gaps."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

_MISSING = object()


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class DxyConfig:
    symbol: str
    h4_offset_hours: int


@dataclass(frozen=True)
class DataConfig:
    d1_outputsize: int
    h4_outputsize: int
    min_call_interval_s: float


@dataclass(frozen=True)
class Thresholds:
    trend_min_bars_one_side: int
    trend_min_slope_atr: float
    choppy_max_crosses: int
    pullback_max_atr: float
    extended_min_atr: float
    st_flip_recent_bars: int
    level_max_dist_atr: float


@dataclass(frozen=True)
class NewsConfig:
    feed_url: str
    impact_levels: tuple[str, ...]
    flag_window_hours: float
    extra_currency_map: dict[str, list[str]]


@dataclass(frozen=True)
class AppConfig:
    watchlist: dict[str, str]  # display symbol -> provider symbol
    dxy: DxyConfig
    data: DataConfig
    thresholds: Thresholds
    news: NewsConfig
    schedule_utc_hours: tuple[int, ...]


def load_dotenv(path: Path) -> None:
    """Populate os.environ from a .env file without overriding real env vars."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]  # KEY="abc" -> abc, matching python-dotenv
        os.environ.setdefault(key.strip(), value)


def _coerce(table: dict, key: str, section: str, cast, default=_MISSING):
    if key in table:
        value = table[key]
    elif default is not _MISSING:
        value = default
    else:
        raise ConfigError(f"config.toml is missing [{section}] {key}")
    try:
        return cast(value)
    except (TypeError, ValueError) as err:
        raise ConfigError(f"[{section}] {key} = {value!r} is not a valid {cast.__name__}") from err


def _parse_schedule(sched_raw: dict) -> tuple[int, ...]:
    raw_hours = sched_raw.get("utc_hours", [7, 12])
    try:
        hours = tuple(int(h) for h in raw_hours)
    except (TypeError, ValueError) as err:
        raise ConfigError(f"[schedule] utc_hours = {raw_hours!r} must be integers") from err
    if any(not 0 <= h <= 23 for h in hours):
        raise ConfigError(f"[schedule] utc_hours must be within 0-23, got {raw_hours!r}")
    return hours


def load_config(root: Path) -> AppConfig:
    path = root / "config.toml"
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    watchlist = raw.get("watchlist") or {}
    if not watchlist:
        raise ConfigError("config.toml needs a non-empty [watchlist] section")
    if not all(isinstance(v, str) and v for v in watchlist.values()):
        raise ConfigError("[watchlist] values must be non-empty provider symbol strings")

    dxy_raw = raw.get("dxy") or {}
    data_raw = raw.get("data") or {}
    thr_raw = raw.get("thresholds") or {}
    news_raw = raw.get("news") or {}
    extra_map = news_raw.get("extra_currency_map") or {}
    if not all(
        isinstance(v, list) and all(isinstance(s, str) for s in v) for v in extra_map.values()
    ):
        raise ConfigError("[news.extra_currency_map] values must be lists of symbols")

    return AppConfig(
        watchlist=dict(watchlist),
        dxy=DxyConfig(
            symbol=_coerce(dxy_raw, "symbol", "dxy", str),
            h4_offset_hours=_coerce(dxy_raw, "h4_offset_hours", "dxy", int, default=1),
        ),
        data=DataConfig(
            d1_outputsize=_coerce(data_raw, "d1_outputsize", "data", int, default=130),
            h4_outputsize=_coerce(data_raw, "h4_outputsize", "data", int, default=250),
            min_call_interval_s=_coerce(data_raw, "min_call_interval_s", "data", float, default=8.0),
        ),
        thresholds=Thresholds(
            trend_min_bars_one_side=_coerce(thr_raw, "trend_min_bars_one_side", "thresholds", int),
            trend_min_slope_atr=_coerce(thr_raw, "trend_min_slope_atr", "thresholds", float),
            choppy_max_crosses=_coerce(thr_raw, "choppy_max_crosses", "thresholds", int),
            pullback_max_atr=_coerce(thr_raw, "pullback_max_atr", "thresholds", float),
            extended_min_atr=_coerce(thr_raw, "extended_min_atr", "thresholds", float),
            st_flip_recent_bars=_coerce(thr_raw, "st_flip_recent_bars", "thresholds", int),
            level_max_dist_atr=_coerce(thr_raw, "level_max_dist_atr", "thresholds", float, default=1.0),
        ),
        news=NewsConfig(
            feed_url=_coerce(
                news_raw, "feed_url", "news", str,
                default="https://nfs.faireconomy.media/ff_calendar_thisweek.json",
            ),
            impact_levels=tuple(news_raw.get("impact_levels", ["High"])),
            flag_window_hours=_coerce(news_raw, "flag_window_hours", "news", float, default=8.0),
            extra_currency_map={k: list(v) for k, v in extra_map.items()},
        ),
        schedule_utc_hours=_parse_schedule(raw.get("schedule") or {}),
    )
