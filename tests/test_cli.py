from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from screener.cli import _describe_frame, _fetch_pair, build_parser
from screener.config import ConfigError, load_config
from screener.models import Candle

PROJECT_ROOT = Path(__file__).parent.parent


def candles(n: int, base: float = 100.0) -> list[Candle]:
    out = []
    for i in range(n):
        t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
        price = base + i * 0.3
        out.append(Candle(time=t, open=price, high=price + 0.5, low=price - 0.5, close=price + 0.2))
    return out


class TestParser:
    def test_calibrate_parses_symbol(self):
        args = build_parser().parse_args(["calibrate", "xauusd"])
        assert args.command == "calibrate"
        assert args.symbol == "xauusd"

    def test_missing_command_exits(self):
        with pytest.raises(SystemExit):
            build_parser().parse_args([])


class TestFetchPair:
    def test_unknown_symbol_raises_config_error_before_any_network(self):
        cfg = load_config(PROJECT_ROOT)
        with pytest.raises(ConfigError, match="watchlist"):
            _fetch_pair(cfg, client=None, symbol="FOOBAR")


class TestDescribeFrame:
    def test_too_few_bars_reports_instead_of_crashing(self):
        lines = _describe_frame("D1", candles(5))
        assert len(lines) == 1
        assert "không đủ" in lines[0]

    def test_full_frame_reports_all_indicators(self):
        lines = _describe_frame("H4", candles(100))
        text = "\n".join(lines)
        assert "EMA21" in text and "ATR14" in text and "Supertrend" in text
        assert "100 nến" in text

    def test_short_series_gets_seed_warning(self):
        text = "\n".join(_describe_frame("H4", candles(30)))
        assert "chuỗi <60 nến" in text

    def test_long_series_has_no_seed_warning(self):
        text = "\n".join(_describe_frame("H4", candles(100)))
        assert "chuỗi <60 nến" not in text
