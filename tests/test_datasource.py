import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from screener.datasource import DataSourceError, parse_twelvedata, parse_yahoo

FIXTURES = Path(__file__).parent / "fixtures"
# Both fixtures were captured live on 2026-07-03 ~03:00 UTC.
CAPTURE_TIME = datetime(2026, 7, 3, 3, 0, tzinfo=timezone.utc)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class TestParseTwelvedata:
    def test_xau_4h_fixture_parses_ascending(self):
        candles = parse_twelvedata(load_fixture("twelvedata_xau_4h.json"), "4h", CAPTURE_TIME)
        assert len(candles) == 5
        times = [c.time for c in candles]
        assert times == sorted(times)
        assert all(isinstance(c.close, float) for c in candles)

    def test_forming_bar_marked_incomplete(self):
        candles = parse_twelvedata(load_fixture("twelvedata_xau_4h.json"), "4h", CAPTURE_TIME)
        # Last bar opened 01:00 UTC, capture at 03:00 -> still forming.
        assert not candles[-1].complete
        assert all(c.complete for c in candles[:-1])

    def test_daily_fixture_marks_today_incomplete(self):
        candles = parse_twelvedata(load_fixture("twelvedata_eur_1d.json"), "1day", CAPTURE_TIME)
        assert not candles[-1].complete
        assert all(c.complete for c in candles[:-1])

    def test_error_payload_raises(self):
        payload = {"code": 401, "message": "Invalid API key", "status": "error"}
        with pytest.raises(DataSourceError, match="Invalid API key"):
            parse_twelvedata(payload, "4h", CAPTURE_TIME)

    def test_missing_values_raises(self):
        with pytest.raises(DataSourceError):
            parse_twelvedata({"meta": {}}, "4h", CAPTURE_TIME)


class TestParseYahoo:
    def test_dxy_fixture_parses(self):
        candles = parse_yahoo(load_fixture("yahoo_dxy_60m.json"), "60m", CAPTURE_TIME)
        assert len(candles) > 50
        times = [c.time for c in candles]
        assert times == sorted(times)

    def test_live_snapshot_bar_marked_incomplete(self):
        candles = parse_yahoo(load_fixture("yahoo_dxy_60m.json"), "60m", CAPTURE_TIME)
        # Yahoo appends an in-progress bar stamped at "now" (02:59 UTC).
        assert not candles[-1].complete

    def test_error_payload_raises(self):
        payload = {"chart": {"result": None, "error": {"code": "Not Found"}}}
        with pytest.raises(DataSourceError, match="Yahoo error"):
            parse_yahoo(payload, "60m", CAPTURE_TIME)

    def test_empty_result_raises(self):
        with pytest.raises(DataSourceError, match="empty"):
            parse_yahoo({"chart": {"result": []}}, "60m", CAPTURE_TIME)
