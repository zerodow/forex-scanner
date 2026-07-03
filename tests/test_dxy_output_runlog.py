import json
from datetime import datetime, timedelta, timezone

from screener.config import Thresholds
from screener.dxy import DxyBias, assess_dxy, bias_from_total
from screener.models import Candle
from screener.output import (
    EXIT_HAS_SETUPS,
    EXIT_NOTHING,
    Report,
    exit_code,
    to_json,
    to_text,
)
from screener.runlog import backfill_outcomes, write_run
from screener.scoring import PairScore

THR = Thresholds(
    trend_min_bars_one_side=5,
    trend_min_slope_atr=0.3,
    choppy_max_crosses=3,
    pullback_max_atr=0.8,
    extended_min_atr=1.5,
    st_flip_recent_bars=3,
    level_max_dist_atr=1.0,
)

RUN_TIME = datetime(2026, 7, 3, 12, 0, tzinfo=timezone.utc)


def series(closes: list[float], spread: float = 0.5) -> list[Candle]:
    out = []
    for i, c in enumerate(closes):
        t = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=4 * i)
        out.append(Candle(time=t, open=c, high=c + spread, low=c - spread, close=c))
    return out


def pair(symbol: str, grade: str, reason: str = "r", direction: int = 0, metrics: dict | None = None) -> PairScore:
    return PairScore(symbol, grade, reason, direction, "", metrics or {})


class TestAssessDxy:
    def test_uptrend_means_strong_usd(self):
        d1 = series([100 + 0.5 * i for i in range(60)], spread=0.3)
        h4 = series([100 + 0.5 * i for i in range(60)], spread=0.3)
        bias = assess_dxy(d1, h4, THR)
        assert bias.strength == 1
        assert "long USD" in bias.text

    def test_downtrend_means_weak_usd(self):
        d1 = series([100 - 0.5 * i for i in range(60)], spread=0.3)
        h4 = series([100 - 0.5 * i for i in range(60)], spread=0.3)
        bias = assess_dxy(d1, h4, THR)
        assert bias.strength == -1
        assert "short USD" in bias.text

    def test_conflicting_frames_are_neutral(self):
        d1 = series([100 - 0.5 * i for i in range(60)], spread=0.3)
        h4 = series([100 + 0.5 * i for i in range(60)], spread=0.3)
        bias = assess_dxy(d1, h4, THR)
        # exact: votes = [-1, -1, -1, +1] = -2 -> weak
        assert bias.strength == -1

    def test_majority_needs_two_net_votes(self):
        # review H4: pin the ±2 majority rule against a ±1 mutation
        assert bias_from_total(1) == (0, "DXY: trung tính")
        assert bias_from_total(-1) == (0, "DXY: trung tính")
        assert bias_from_total(2)[0] == 1
        assert bias_from_total(-2)[0] == -1

    def test_short_data_degrades_to_neutral_not_crash(self):
        # review H2: a 10-bar Yahoo payload used to IndexError through cmd_run
        short = series([100.0 + i for i in range(10)])
        bias = assess_dxy(short, short, THR)
        assert bias.strength == 0
        assert "thiếu dữ liệu" in bias.text


def make_report(scores: list[PairScore]) -> Report:
    dxy = DxyBias(strength=-1, text="DXY: yếu, nghiêng short USD", metrics={})
    return Report(run_time_utc=RUN_TIME, dxy=dxy, scores=scores, errors={})


class TestOutput:
    def test_text_orders_a_then_b_then_skip(self):
        report = make_report([
            pair("EURUSD", "SKIP", "choppy"),
            pair("XAUUSD", "A", "pullback đẹp", 1),
            pair("NZDUSD", "B", "bounce có level", 1),
        ])
        text = to_text(report)
        lines = text.splitlines()
        assert lines[0].startswith("🦊") and "DXY" in lines[0]
        assert lines[1].startswith("🟢 XAUUSD")
        assert lines[2].startswith("🟡 NZDUSD")
        assert lines[3].startswith("🔴 Skip:") and "EURUSD" in lines[3]

    def test_no_setups_says_so_and_exit_1(self):
        report = make_report([pair("EURUSD", "SKIP", "choppy")])
        assert "Không có cặp đáng theo dõi" in to_text(report)
        assert exit_code(report) == EXIT_NOTHING

    def test_setups_exit_0(self):
        report = make_report([pair("XAUUSD", "A", "x", 1)])
        assert exit_code(report) == EXIT_HAS_SETUPS

    def test_json_round_trips_with_metrics(self):
        report = make_report([pair("XAUUSD", "A", "x", 1, {"h4_dist_ema_atr": 0.4})])
        data = json.loads(to_json(report))
        assert data["has_setups"] is True
        assert data["pairs"][0]["metrics"]["h4_dist_ema_atr"] == 0.4
        assert data["dxy"]["strength"] == -1

    def test_errors_are_visible_in_text(self):
        report = Report(RUN_TIME, DxyBias(0, "DXY: trung tính", {}), [], {"XAUUSD": "timeout"})
        assert "⚠️ XAUUSD" in to_text(report)


class TestRunlog:
    def test_write_then_backfill_after_20h(self, tmp_path):
        report_dict = {
            "run_time_utc": RUN_TIME.isoformat(),
            "pairs": [{
                "symbol": "XAUUSD", "grade": "A", "direction": 1,
                "metrics": {"h4_close": 4000.0, "h4_atr14": 40.0},
            }],
        }
        path = write_run(tmp_path, report_dict)
        assert path.exists()

        later = RUN_TIME + timedelta(hours=24)
        updated = backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, later)
        assert updated == 1
        data = json.loads(path.read_text())
        assert data["outcomes"]["XAUUSD"]["fwd_move_atr"] == 2.0  # +80 / ATR 40
        assert data["outcomes"]["XAUUSD"]["grade"] == "A"

    def test_young_runs_are_not_backfilled(self, tmp_path):
        report_dict = {
            "run_time_utc": RUN_TIME.isoformat(),
            "pairs": [{"symbol": "XAUUSD", "grade": "A", "direction": 1,
                       "metrics": {"h4_close": 4000.0, "h4_atr14": 40.0}}],
        }
        write_run(tmp_path, report_dict)
        updated = backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, RUN_TIME + timedelta(hours=4))
        assert updated == 0

    def test_backfill_is_idempotent_and_skips_corrupt_files(self, tmp_path):
        report_dict = {
            "run_time_utc": RUN_TIME.isoformat(),
            "pairs": [{"symbol": "XAUUSD", "grade": "A", "direction": 1,
                       "metrics": {"h4_close": 4000.0, "h4_atr14": 40.0}}],
        }
        write_run(tmp_path, report_dict)
        (tmp_path / "logs" / "runs" / "junk.json").write_text("{not json")
        later = RUN_TIME + timedelta(hours=24)
        assert backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, later) == 1
        assert backfill_outcomes(tmp_path, {"XAUUSD": 9999.0}, later) == 0  # already filled

    def test_foreign_json_files_never_crash_backfill(self, tmp_path):
        # review H3: one hand-edited file used to brick every future run
        report_dict = {
            "run_time_utc": RUN_TIME.isoformat(),
            "pairs": [{"symbol": "XAUUSD", "grade": "A", "direction": 1,
                       "metrics": {"h4_close": 4000.0, "h4_atr14": 40.0}}],
        }
        write_run(tmp_path, report_dict)
        runs = tmp_path / "logs" / "runs"
        (runs / "naive-ts.json").write_text(
            json.dumps({"run_time_utc": "2026-07-01T12:00:00", "pairs": []})
        )
        (runs / "bad-date.json").write_text(
            json.dumps({"run_time_utc": "not-a-date", "pairs": []})
        )
        (runs / "numeric-ts.json").write_text(json.dumps({"run_time_utc": 12345, "pairs": []}))
        (runs / "pairs-dict.json").write_text(
            json.dumps({"run_time_utc": RUN_TIME.isoformat(), "pairs": {"a": 1}})
        )
        (runs / "top-level-list.json").write_text("[1, 2, 3]")
        later = RUN_TIME + timedelta(hours=24)
        assert backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, later) == 1  # only ours

    def test_empty_outcomes_still_marks_file_as_processed(self, tmp_path):
        # review L2: unmatchable runs used to be re-parsed forever
        report_dict = {
            "run_time_utc": RUN_TIME.isoformat(),
            "pairs": [{"symbol": "RENAMED", "grade": "A", "direction": 1, "metrics": {}}],
        }
        path = write_run(tmp_path, report_dict)
        later = RUN_TIME + timedelta(hours=24)
        assert backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, later) == 1
        assert json.loads(path.read_text())["outcomes"] == {}
        assert backfill_outcomes(tmp_path, {"XAUUSD": 4080.0}, later) == 0
