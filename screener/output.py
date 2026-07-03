"""Render a screening run for humans (text) and agents (json + exit code)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .dxy import DxyBias
from .models import VN_TZ
from .scoring import GRADE_A, GRADE_B, PairScore

EXIT_HAS_SETUPS = 0
EXIT_NOTHING = 1
EXIT_ERROR = 2


@dataclass(frozen=True)
class Report:
    run_time_utc: datetime
    dxy: DxyBias
    scores: list[PairScore]
    errors: dict[str, str]  # symbol -> fetch/parse error message
    news_flags: dict[str, list[dict]] = field(default_factory=dict)
    news_warning: str | None = None
    charts: list[str] = field(default_factory=list)


def has_setups(report: Report) -> bool:
    return any(s.grade in (GRADE_A, GRADE_B) for s in report.scores)


def exit_code(report: Report) -> int:
    return EXIT_HAS_SETUPS if has_setups(report) else EXIT_NOTHING


def _news_suffix(report: Report, symbol: str) -> str:
    flags = report.news_flags.get(symbol) or []
    if not flags:
        return ""
    first = flags[0]
    more = f" (+{len(flags) - 1} tin)" if len(flags) > 1 else ""
    return f" ⚠️ {first['title']} {first['time_vn']} VN{more}"


def to_text(report: Report) -> str:
    vn = report.run_time_utc.astimezone(VN_TZ)
    lines = [f"🦊 H4 screen ({vn:%H:%M} VN {vn:%d/%m}) · {report.dxy.text}"]
    if report.news_warning:
        lines.append(f"⚠ {report.news_warning}")

    for grade, emoji in ((GRADE_A, "🟢"), (GRADE_B, "🟡")):
        for score in report.scores:
            if score.grade != grade:
                continue
            note = f" · {score.dxy_note}" if score.dxy_note else ""
            lines.append(
                f"{emoji} {score.symbol} — {score.reason}{note}{_news_suffix(report, score.symbol)}"
            )

    skips = [s for s in report.scores if s.grade not in (GRADE_A, GRADE_B)]
    if skips:
        parts = ", ".join(f"{s.symbol} ({s.reason})" for s in skips)
        lines.append(f"🔴 Skip: {parts}")
    for symbol, message in report.errors.items():
        lines.append(f"⚠️ {symbol}: lỗi data — {message}")

    if not has_setups(report):
        lines.append("Không có cặp đáng theo dõi hôm nay.")
    for path in report.charts:
        lines.append(f"📈 {path}")
    return "\n".join(lines)


def to_dict(report: Report) -> dict:
    return {
        "run_time_utc": report.run_time_utc.isoformat(),
        "dxy": asdict(report.dxy),
        "pairs": [asdict(s) for s in report.scores],
        "errors": dict(report.errors),
        "news_flags": dict(report.news_flags),
        "news_warning": report.news_warning,
        "charts": list(report.charts),
        "has_setups": has_setups(report),
    }


def to_json(report: Report) -> str:
    return json.dumps(to_dict(report), ensure_ascii=False, indent=2)
