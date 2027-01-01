"""Optional Telegram views. Neither the first reply nor the subtitle cues are edited."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sokhan_bot.texts import fa_digits


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str
    raw_text: str
    confidence: float | None = None
    review: bool = False
    speaker: str | None = None


# Only compact numeric forms that already carry their separators. Never infer
# a time from spoken numbers, or an order for ambiguous day/month pairs.
_CLOCK = re.compile(r"(?<![\w:])(\d{1,2}) *: *(\d{2})(?: *: *(\d{2}))?(?![\w:])")
_DATE = re.compile(r"(?<![\w/])(\d{4}) */ *(\d{1,2}) */ *(\d{1,2})(?![\w/])")
_GROUP = re.compile(r"(?<![\w,])(\d{1,3}(?:,\d{3})+)(?![\w,])")
_DECIMAL = re.compile(r"(?<![\w.])(\d+)\.(\d+)(?!\w|\.\d)")
_PERCENT = re.compile(r"(?<=\d) *[%٪](?!\w)")


def _clock(match: re.Match[str]) -> str:
    hour, minute, second = match.groups()
    if int(hour) >= 24 or int(minute) >= 60 or int(second or 0) >= 60:
        return match[0]
    return ":".join(part for part in (hour, minute, second) if part is not None)


def _date(match: re.Match[str]) -> str:
    year, month, day = match.groups()
    if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
        return f"{year}/{month}/{day}"
    return match[0]


def for_reading(text: str) -> str:
    text = _CLOCK.sub(_clock, text)
    text = _DATE.sub(_date, text)
    text = _GROUP.sub(lambda match: match[0].replace(",", "٬"), text)
    text = _DECIMAL.sub(r"\1٫\2", text)
    return _PERCENT.sub("٪", text)


def paragraphs(lines: Sequence[Line]) -> str:
    paragraphs = []
    current = []
    previous_end = 0.0
    for line in lines:
        if current and (line.start - previous_end >= 1.5 or len(current) >= 4):
            paragraphs.append(" ".join(current))
            current = []
        current.append(for_reading(line.text))
        previous_end = line.end
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def timed(lines: Sequence[Line]) -> str:
    rows = []
    for line in lines:
        minutes, seconds = divmod(int(line.start), 60)
        stamp = fa_digits(f"{minutes:02d}:{seconds:02d}")
        rows.append(f"[{stamp}] {line.text}")
    return "\n".join(rows)


def review(lines: Sequence[Line]) -> str:
    flagged = [line for line in lines if line.review]
    return "این بخش‌ها را دوباره بشنو؛ پایین بودن اطمینان مدل لزوماً به معنی خطا نیست.\n\n" + timed(
        flagged
    )


def raw(lines: Sequence[Line]) -> str:
    return " ".join(line.raw_text for line in lines).strip()
