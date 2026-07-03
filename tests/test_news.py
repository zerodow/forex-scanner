import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from screener.datasource import DataSourceError
from screener.news import (
    NewsEvent,
    affected_symbols,
    events_on_vn_date,
    load_calendar,
    parse_events,
    upcoming_events,
    week_highlights,
)

FIXTURE = Path(__file__).parent / "fixtures" / "ff_calendar.json"
WATCHLIST = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "NZDUSD", "AUDUSD"]
FEED_URL = "https://feed.test/cal.json"
# fixture captured 2026-07-03; contains 110 events incl. 7 High
NOW = datetime(2026, 7, 3, 4, 0, tzinfo=timezone.utc)


def load_raw() -> list[dict]:
    return json.loads(FIXTURE.read_text())


class TestParseEvents:
    def test_real_feed_parses_to_utc(self):
        events = parse_events(load_raw())
        assert len(events) == 110
        assert all(e.time_utc.tzinfo == timezone.utc for e in events)
        times = [e.time_utc for e in events]
        assert times == sorted(times)
        # source row 2026-06-30T08:30:00-04:00 CAD GDP -> 12:30 UTC
        gdp = next(e for e in events if e.title == "GDP m/m" and e.currency == "CAD")
        assert gdp.time_utc.hour == 12 and gdp.time_utc.minute == 30

    def test_malformed_row_raises(self):
        with pytest.raises(DataSourceError, match="không hợp lệ"):
            parse_events([{"title": "x", "country": "USD", "date": "not-a-date", "impact": "High"}])


class TestAffectedSymbols:
    def test_usd_hits_every_pair_including_gold(self):
        assert affected_symbols("USD", WATCHLIST, {}) == WATCHLIST

    def test_single_currency_hits_its_pair_only(self):
        assert affected_symbols("AUD", WATCHLIST, {}) == ["AUDUSD"]
        assert affected_symbols("NZD", WATCHLIST, {}) == ["NZDUSD"]

    def test_unmapped_currency_hits_nothing(self):
        assert affected_symbols("CHF", WATCHLIST, {}) == []

    def test_extra_map_routes_and_respects_watchlist(self):
        extra = {"CNY": ["AUDUSD", "NZDUSD", "USDCNH"]}
        assert affected_symbols("CNY", WATCHLIST, extra) == ["AUDUSD", "NZDUSD"]


class TestLoadCalendar:
    def test_fetches_once_then_uses_cache(self, tmp_path):
        calls = {"n": 0}

        def fake_fetch():
            calls["n"] += 1
            return load_raw()

        events1, warn1 = load_calendar(tmp_path, NOW, FEED_URL, fetch=fake_fetch)
        events2, warn2 = load_calendar(tmp_path, NOW, FEED_URL, fetch=fake_fetch)
        assert calls["n"] == 1
        assert len(events1) == len(events2) == 110
        assert warn1 is None and warn2 is None

    def test_dead_feed_falls_back_to_stale_cache_with_warning(self, tmp_path):
        yesterday = datetime(2026, 7, 2, 4, 0, tzinfo=timezone.utc)
        load_calendar(tmp_path, yesterday, FEED_URL, fetch=load_raw)

        def dead_fetch():
            raise DataSourceError("503")

        events, warning = load_calendar(tmp_path, NOW, FEED_URL, fetch=dead_fetch)
        assert len(events) == 110
        assert warning is not None and "20260702" in warning

    def test_dead_feed_without_cache_raises(self, tmp_path):
        def dead_fetch():
            raise DataSourceError("503")

        with pytest.raises(DataSourceError, match="chưa có cache"):
            load_calendar(tmp_path, NOW, FEED_URL, fetch=dead_fetch)

    def test_broken_payload_is_not_cached(self, tmp_path):
        def broken_fetch():
            return [{"nope": 1}]

        with pytest.raises(DataSourceError):
            load_calendar(tmp_path, NOW, FEED_URL, fetch=broken_fetch)
        assert list((tmp_path / "logs" / "calendar").glob("*.json")) == []


def event(hours_from_now: float, currency: str = "USD", impact: str = "High") -> NewsEvent:
    from datetime import timedelta

    return NewsEvent(NOW + timedelta(hours=hours_from_now), currency, "Event", impact)


class TestWindows:
    def test_upcoming_respects_window_and_impact(self):
        events = [event(-1), event(2), event(2, impact="Medium"), event(12)]
        hits = upcoming_events(events, NOW, window_hours=8, impact_levels=("High",))
        assert len(hits) == 1
        assert hits[0].time_utc.hour == 6  # NOW 04:00 + 2h

    def test_vn_date_grouping(self):
        # NOW is 04:00 UTC = 11:00 VN on 03/07. An event at 20:00 UTC is
        # 03:00 VN NEXT day -> belongs to tomorrow's brief, not today's.
        today_evt = event(6)     # 10:00 UTC = 17:00 VN same day
        tomorrow_evt = event(16)  # 20:00 UTC = 03:00 VN 04/07
        todays = events_on_vn_date([today_evt, tomorrow_evt], NOW, ("High",))
        assert todays == [today_evt]
        later = week_highlights([today_evt, tomorrow_evt], NOW, ("High",))
        assert later == [tomorrow_evt]
