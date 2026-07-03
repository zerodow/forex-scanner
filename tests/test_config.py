import os
from pathlib import Path

import pytest

from screener.config import ConfigError, load_config, load_dotenv

PROJECT_ROOT = Path(__file__).parent.parent


class TestLoadConfig:
    def test_real_project_config_is_valid(self):
        cfg = load_config(PROJECT_ROOT)
        assert cfg.watchlist["XAUUSD"] == "XAU/USD"
        assert len(cfg.watchlist) == 6
        assert cfg.dxy.symbol == "DX-Y.NYB"
        assert cfg.dxy.h4_offset_hours == 1
        assert cfg.thresholds.extended_min_atr > cfg.thresholds.pullback_max_atr
        assert all(0 <= h <= 23 for h in cfg.schedule_utc_hours)

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ConfigError, match="not found"):
            load_config(tmp_path)

    def test_empty_watchlist_raises(self, tmp_path):
        (tmp_path / "config.toml").write_text("[watchlist]\n")
        with pytest.raises(ConfigError, match="watchlist"):
            load_config(tmp_path)

    def test_missing_threshold_raises(self, tmp_path):
        (tmp_path / "config.toml").write_text(
            '[watchlist]\nEURUSD = "EUR/USD"\n[dxy]\nsymbol = "DX-Y.NYB"\n[thresholds]\n'
        )
        with pytest.raises(ConfigError, match="trend_min_bars_one_side"):
            load_config(tmp_path)

    def test_wrong_typed_value_raises_config_error_not_traceback(self, tmp_path):
        (tmp_path / "config.toml").write_text(
            '[watchlist]\nEURUSD = "EUR/USD"\n'
            '[dxy]\nsymbol = "DX-Y.NYB"\nh4_offset_hours = "one"\n'
        )
        with pytest.raises(ConfigError, match="h4_offset_hours"):
            load_config(tmp_path)

    def test_schedule_hours_out_of_range_raises(self, tmp_path):
        (tmp_path / "config.toml").write_text(
            '[watchlist]\nEURUSD = "EUR/USD"\n[dxy]\nsymbol = "DX-Y.NYB"\n'
            "[thresholds]\ntrend_min_bars_one_side = 5\ntrend_min_slope_atr = 0.3\n"
            "choppy_max_crosses = 3\npullback_max_atr = 0.8\nextended_min_atr = 1.5\n"
            "st_flip_recent_bars = 3\n[schedule]\nutc_hours = [7, 25]\n"
        )
        with pytest.raises(ConfigError, match="0-23"):
            load_config(tmp_path)


class TestLoadDotenv:
    def test_parses_and_does_not_override_existing(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ALREADY_SET", "keep-me")
        env_file = tmp_path / ".env"
        env_file.write_text(
            '# comment\nNEW_KEY=hello\nALREADY_SET=clobber\nQUOTED="abc"\n\nBROKEN LINE\n'
        )
        monkeypatch.delenv("NEW_KEY", raising=False)
        monkeypatch.delenv("QUOTED", raising=False)
        load_dotenv(env_file)
        assert os.environ["NEW_KEY"] == "hello"
        assert os.environ["ALREADY_SET"] == "keep-me"
        assert os.environ["QUOTED"] == "abc"

    def test_missing_file_is_noop(self, tmp_path):
        load_dotenv(tmp_path / "nope.env")
