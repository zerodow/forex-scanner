"""Economic calendar via the ForexFactory weekly feed (BRD 3.6, pulled to v1).

Principles from the brainstorm:
- News is a ⚠️ FLAG on a pair, never a grade change — it describes timing
  risk, not setup quality.
- The feed is cached once per UTC day under logs/calendar/. If the feed dies,
  we degrade to the newest cache WITH a staleness warning — the screener run
  itself must never fail because of the calendar.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .datasource import DataSourceError, _http_get_json
from .models import VN_TZ

FEED_HEADERS = {"User-Agent": "Mozilla/5.0"}


@dataclass(frozen=True)
class NewsEvent:
    time_utc: datetime
    currency: str
    title: str
    impact: str  # "High" | "Medium" | "Low" | "Holiday"


def parse_events(raw: list[dict]) -> list[NewsEvent]:
    events = []
    for row in raw:
        try:
            when = datetime.fromisoformat(row["date"]).astimezone(timezone.utc)
            events.append(
                NewsEvent(
                    time_utc=when,
                    currency=str(row["country"]).upper(),
                    title=str(row["title"]),
                    impact=str(row["impact"]),
                )
            )
        except (KeyError, TypeError, ValueError) as err:
            raise DataSourceError(f"Lịch kinh tế có dòng không hợp lệ {row!r}: {err}") from err
    return sorted(events, key=lambda e: e.time_utc)


def calendar_dir(root: Path) -> Path:
    return root / "logs" / "calendar"


def load_calendar(
    root: Path,
    now: datetime,
    feed_url: str,
    fetch: Callable[[], list[dict]] | None = None,
    use_cache: bool = True,
) -> tuple[list[NewsEvent], str | None]:
    """Return (events, staleness_warning). Fetches at most once per UTC day;
    a dead feed falls back to the newest cached day with a warning.
    `use_cache=False` (e.g. `run --no-log`) fetches without touching disk."""
    if not use_cache:
        fetch = fetch or (lambda: _http_get_json(feed_url, headers=FEED_HEADERS))
        return parse_events(fetch()), None
    directory = calendar_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    today_path = directory / f"ff_{now:%Y%m%d}.json"
    if today_path.exists():
        return parse_events(json.loads(today_path.read_text())), None

    fetch = fetch or (lambda: _http_get_json(feed_url, headers=FEED_HEADERS))
    try:
        raw = fetch()
        events = parse_events(raw)  # validate BEFORE caching a broken payload
        today_path.write_text(json.dumps(raw, ensure_ascii=False))
        return events, None
    except DataSourceError as err:
        cached = sorted(directory.glob("ff_*.json"))
        if not cached:
            raise DataSourceError(f"Lịch kinh tế: feed lỗi và chưa có cache — {err}") from err
        newest = cached[-1]
        warning = f"feed lịch lỗi, dùng cache {newest.stem[3:]}"
        return parse_events(json.loads(newest.read_text())), warning


def affected_symbols(
    currency: str, watchlist: list[str], extra_map: dict[str, list[str]]
) -> list[str]:
    """Watchlist symbols touched by an event currency. Default rule: substring
    match (USD hits every USD pair incl. XAUUSD); extra_map routes currencies
    that appear in no symbol (e.g. CNY -> antipodeans)."""
    if currency in extra_map:
        return [s for s in extra_map[currency] if s in watchlist]
    return [s for s in watchlist if currency in s]


def upcoming_events(
    events: list[NewsEvent],
    now: datetime,
    window_hours: float,
    impact_levels: tuple[str, ...],
) -> list[NewsEvent]:
    horizon = now + timedelta(hours=window_hours)
    return [e for e in events if e.impact in impact_levels and now <= e.time_utc <= horizon]


def events_on_vn_date(
    events: list[NewsEvent], now: datetime, impact_levels: tuple[str, ...]
) -> list[NewsEvent]:
    """Events falling on 'today' as a Vietnam calendar date (for the daily brief)."""
    vn_today = now.astimezone(VN_TZ).date()
    return [
        e
        for e in events
        if e.impact in impact_levels and e.time_utc.astimezone(VN_TZ).date() == vn_today
    ]


def week_highlights(
    events: list[NewsEvent], now: datetime, impact_levels: tuple[str, ...]
) -> list[NewsEvent]:
    """High-impact events later this week (after today, VN calendar)."""
    vn_today = now.astimezone(VN_TZ).date()
    return [
        e
        for e in events
        if e.impact in impact_levels and e.time_utc.astimezone(VN_TZ).date() > vn_today
    ]
