import argparse
import json
from datetime import datetime, timedelta, timezone

from screener.cli import cmd_run
from screener.config import AppConfig, DataConfig, DxyConfig, NewsConfig, Thresholds
from screener.datasource import DataSourceError
from screener.models import Candle
from screener.output import EXIT_ERROR, EXIT_HAS_SETUPS, EXIT_NOTHING


def series(closes, spread=0.5):
    out = []
    for i, c in enumerate(closes):
        t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
        out.append(Candle(time=t, open=c, high=c + spread, low=c - spread, close=c))
    return out


UPTREND = [100 + 0.5 * i for i in range(60)]
GENTLE_UP = [100 + 0.2 * i for i in range(80)]  # pullback zone (wide bars)
CHOP = [100 + (2 if i % 2 == 0 else -2) for i in range(60)]


def make_cfg(watchlist):
    return AppConfig(
        watchlist=watchlist,
        dxy=DxyConfig(symbol="DX-Y.NYB", h4_offset_hours=1),
        data=DataConfig(d1_outputsize=130, h4_outputsize=250, min_call_interval_s=0.0),
        thresholds=Thresholds(
            trend_min_bars_one_side=5, trend_min_slope_atr=0.3, choppy_max_crosses=3,
            pullback_max_atr=0.8, extended_min_atr=1.5, st_flip_recent_bars=3,
            level_max_dist_atr=1.0,
        ),
        news=NewsConfig(
            feed_url="https://feed.test/cal.json", impact_levels=("High",),
            flag_window_hours=8.0, extra_currency_map={},
        ),
        schedule_utc_hours=(7, 12),
    )


class StubTD:
    def __init__(self, table):
        self.table = table  # (provider_symbol, interval) -> candles | Exception

    def fetch(self, symbol, interval, outputsize):
        value = self.table[(symbol, interval)]
        if isinstance(value, Exception):
            raise value
        return value


class StubYahoo:
    def __init__(self, d1, hourly):
        self.d1, self.hourly = d1, hourly

    def fetch(self, symbol, interval, range_):
        return self.d1 if interval == "1d" else self.hourly


def hourly_series(closes):
    out = []
    for i, c in enumerate(closes):
        t = datetime(2026, 1, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
        out.append(Candle(time=t, open=c, high=c + 0.2, low=c - 0.2, close=c))
    return out


def run_args(tmp_path, **overrides):
    defaults = dict(format="json", quiet=False, charts=False, no_log=False, root=tmp_path)
    defaults.update(overrides)
    return argparse.Namespace(**defaults)


def stub_yahoo_down():
    # falling DXY -> weak USD
    return StubYahoo(
        d1=series([110 - 0.3 * i for i in range(60)], spread=0.3),
        hourly=hourly_series([110 - 0.05 * i for i in range(400)]),
    )


class TestCmdRun:
    def test_a_grade_pair_json_log_and_exit_zero(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        code = cmd_run(run_args(tmp_path), cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [])
        assert code == EXIT_HAS_SETUPS
        data = json.loads(capsys.readouterr().out)
        assert data["has_setups"] is True
        assert data["pairs"][0]["grade"] == "A"
        assert data["dxy"]["strength"] == -1
        assert data["pairs"][0]["dxy_note"] == "thuận DXY"  # long EURUSD + weak USD
        assert len(list((tmp_path / "logs" / "runs").glob("*.json"))) == 1

    def test_all_skip_exits_one_and_quiet_prints_nothing(self, tmp_path, capsys):
        cfg = make_cfg({"GBPUSD": "GBP/USD"})
        td = StubTD({
            ("GBP/USD", "1day"): series(CHOP),
            ("GBP/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        code = cmd_run(
            run_args(tmp_path, format="text", quiet=True),
            cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [],
        )
        assert code == EXIT_NOTHING
        assert capsys.readouterr().out == ""

    def test_partial_fetch_failure_reports_error_but_continues(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD", "GBPUSD": "GBP/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
            ("GBP/USD", "1day"): DataSourceError("boom"),
            ("GBP/USD", "4h"): DataSourceError("boom"),
        })
        code = cmd_run(run_args(tmp_path), cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [])
        assert code == EXIT_HAS_SETUPS
        data = json.loads(capsys.readouterr().out)
        assert data["errors"]["GBPUSD"] == "boom"
        assert [p["symbol"] for p in data["pairs"]] == ["EURUSD"]

    def test_total_failure_exits_two(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): DataSourceError("down"),
            ("EUR/USD", "4h"): DataSourceError("down"),
        })
        code = cmd_run(run_args(tmp_path), cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [])
        assert code == EXIT_ERROR
        assert "EURUSD" in capsys.readouterr().err

    def test_dxy_failure_degrades_to_neutral_not_crash(self, tmp_path, capsys):
        class DeadYahoo:
            def fetch(self, *a, **k):
                raise DataSourceError("yahoo down")

        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        code = cmd_run(run_args(tmp_path), cfg, td_client=td, yahoo_client=DeadYahoo(), news_fetch=lambda: [])
        assert code == EXIT_HAS_SETUPS
        data = json.loads(capsys.readouterr().out)
        assert data["dxy"]["strength"] == 0
        assert "DXY" in data["errors"]

    def test_no_log_flag_skips_logging(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        cmd_run(run_args(tmp_path, no_log=True), cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [])
        assert not (tmp_path / "logs").exists()

    def test_charts_flag_renders_png_for_flagged_pair(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        cmd_run(
            run_args(tmp_path, format="text", charts=True),
            cfg, td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: [],
        )
        pngs = list((tmp_path / "logs" / "charts").rglob("*.png"))
        assert len(pngs) == 1
        assert pngs[0].stat().st_size > 10_000  # a real image, not an empty file

    def test_news_flag_attached_to_affected_pair(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })
        soon = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        feed = [{"title": "CPI y/y", "country": "USD", "date": soon,
                 "impact": "High", "forecast": "", "previous": ""}]
        code = cmd_run(
            run_args(tmp_path), cfg,
            td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=lambda: feed,
        )
        assert code == EXIT_HAS_SETUPS
        data = json.loads(capsys.readouterr().out)
        flags = data["news_flags"]["EURUSD"]
        assert flags[0]["title"] == "CPI y/y"
        assert 0 < flags[0]["minutes_until"] <= 8 * 60

    def test_dead_news_feed_degrades_to_warning(self, tmp_path, capsys):
        cfg = make_cfg({"EURUSD": "EUR/USD"})
        td = StubTD({
            ("EUR/USD", "1day"): series(UPTREND, spread=0.3),
            ("EUR/USD", "4h"): series(GENTLE_UP, spread=2.0),
        })

        def dead_feed():
            raise DataSourceError("feed 503")

        code = cmd_run(
            run_args(tmp_path), cfg,
            td_client=td, yahoo_client=stub_yahoo_down(), news_fetch=dead_feed,
        )
        assert code == EXIT_HAS_SETUPS  # the screen itself must survive
        data = json.loads(capsys.readouterr().out)
        assert data["news_warning"] is not None
        assert data["news_flags"] == {}
