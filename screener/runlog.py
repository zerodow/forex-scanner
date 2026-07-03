"""Run logging + forward-return backfill.

Every run writes a snapshot JSON under logs/runs/. Later runs back-fill each
older log with what price actually did after the flags ("outcomes"), so
threshold tuning has labels instead of vibes (brainstorm guard #3).

Hardening (review H3): logs/runs/ may contain foreign or hand-edited files.
Anything unparseable is skipped, never fatal — one bad file must not brick
every future run.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

BACKFILL_AFTER_HOURS = 20.0


def runs_dir(root: Path) -> Path:
    return root / "logs" / "runs"


def write_run(root: Path, report_dict: dict) -> Path:
    directory = runs_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = report_dict["run_time_utc"].replace(":", "").replace("-", "")
    path = directory / f"{stamp}.json"
    path.write_text(json.dumps(report_dict, ensure_ascii=False, indent=2))
    return path


def _parse_run_file(path: Path) -> tuple[dict, datetime, list] | None:
    """Load one run log; None for anything not written by us / not eligible."""
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or "outcomes" in data:
            return None
        run_time = datetime.fromisoformat(str(data["run_time_utc"]))
        pairs = data.get("pairs")
    except (json.JSONDecodeError, KeyError, ValueError, TypeError, OSError):
        return None
    if run_time.tzinfo is None or not isinstance(pairs, list):
        return None
    return data, run_time, pairs


def backfill_outcomes(root: Path, prices_now: dict[str, float], now: datetime) -> int:
    """Fill `outcomes` into old run logs. `prices_now` maps symbol -> latest
    closed H4 close. Returns the number of logs updated."""
    directory = runs_dir(root)
    if not directory.exists():
        return 0
    updated = 0
    for path in sorted(directory.glob("*.json")):
        parsed = _parse_run_file(path)
        if parsed is None:
            continue
        data, run_time, pairs = parsed
        age_hours = (now - run_time).total_seconds() / 3600
        if age_hours < BACKFILL_AFTER_HOURS:
            continue
        outcomes = {}
        for pair in pairs:
            if not isinstance(pair, dict):
                continue
            symbol = pair.get("symbol")
            metrics = pair.get("metrics")
            if not isinstance(metrics, dict):
                continue
            close_then = metrics.get("h4_close")
            atr_then = metrics.get("h4_atr14")
            close_now = prices_now.get(symbol)
            if None in (close_then, atr_then, close_now) or not atr_then:
                continue
            try:
                move_atr = (close_now - close_then) / atr_then
            except TypeError:
                continue
            outcomes[symbol] = {
                "grade": pair.get("grade"),
                "direction": pair.get("direction"),
                "fwd_move_atr": round(move_atr, 3),
                "hours_elapsed": round(age_hours, 1),
            }
        # write even an empty result so the file is never re-parsed forever
        data["outcomes"] = outcomes
        data["outcomes_filled_at"] = now.isoformat()
        try:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
        except OSError:
            continue
        updated += 1
    return updated
