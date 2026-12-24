"""Turn log lines into events. Unknown formats still work; they only lose time-based checks."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

ISO = re.compile(r"(\d{4}[-/]\d\d[-/]\d\d)[T ](\d\d:\d\d:\d\d)(?:[.,](\d{1,9}))?\s?(Z|[+-]\d\d:?\d\d)?")
SYSLOG = re.compile(r"^(?:<\d+>)?([A-Z][a-z]{2}\s+\d{1,2} \d\d:\d\d:\d\d) (\S+) ([\w./-]+)(?:\[\d+\])?: (.*)$")
ACCESS = re.compile(r'\[(\d\d/[A-Z][a-z]{2}/\d{4}:\d\d:\d\d:\d\d [+-]\d{4})\] "([^"]*)" (\d{3}) ?(.*)$')
LEVEL = re.compile(r"\b(TRACE|DEBUG|INFO|NOTICE|WARN(?:ING)?|ERROR|ERR|SEVERE|FATAL|CRITICAL|CRIT|PANIC)\b")
# In lower case, a word is a level only where it is marked as one: level=error, [error], [core:error] or "error: ..."
_NAME = r"(trace|debug|info|notice|warn(?:ing)?|error|err|severe|fatal|critical|crit|panic|alert|emerg(?:ency)?)"
MARKED_LEVEL = re.compile(
    rf"\b(?:level|lvl|severity)=\"?{_NAME}\b\"?|\[(?:\w{{1,40}}:)?{_NAME}\]|^\s*{_NAME}:", re.I
)
SOURCE = re.compile(r"^\[?([A-Za-z][\w.-]{1,40})\]?\s*[:|]\s+|^\[([A-Za-z][\w.-]{1,40})\]\s*")
LEVELS = {
    "DEBUG": "DEBUG", "INFO": "INFO", "WARN": "WARN", "ERROR": "ERROR", "FATAL": "FATAL",
    "TRACE": "DEBUG", "NOTICE": "INFO", "WARNING": "WARN", "ERR": "ERROR", "SEVERE": "ERROR",
    "CRITICAL": "FATAL", "CRIT": "FATAL", "PANIC": "FATAL", "ALERT": "FATAL", "EMERG": "FATAL", "EMERGENCY": "FATAL",
    "10": "DEBUG", "20": "DEBUG", "30": "INFO", "40": "WARN", "50": "ERROR", "60": "FATAL",  # Node loggers
}
CONTINUATION = re.compile(r"^(\s+\S|Traceback |Caused by:|\.\.\. \d+ more|[\w.]+(?:Error|Exception)\b)")
IMPLIED_ERROR = re.compile(
    r"\b(exception|traceback|fatal|panic|failed|failure|refused|timed? ?out|out of memory)\b", re.I
)
TIMES = ("timestamp", "time", "ts", "@timestamp")
KNOWN = {*TIMES, "message", "msg", "event", "log", "level", "severity", "service", "logger", "source"}
LATEST = datetime(2200, 1, 1, tzinfo=UTC).timestamp()


@dataclass(slots=True)
class Event:
    line: int  # Counted from 1.
    time: float | None
    level: str
    source: str
    message: str
    end_line: int = 0
    template: int = -1

    @property
    def is_error(self) -> bool:
        return self.level in ("ERROR", "FATAL")


def parse(lines: Sequence[str], now: datetime | None = None) -> list[Event]:
    now = now or datetime.now(UTC)
    events: list[Event] = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if events and CONTINUATION.match(line):
            above = events[-1]
            if line.startswith("Traceback ") and above.level in ("DEBUG", "INFO"):  # A crash below an ordinary line.
                events.append(Event(number, above.time, "ERROR", "", line, number))
            else:
                above.end_line = number  # Stack trace lines belong to the event above.
            continue
        event = _parse_line(line, number, now)
        event.end_line = number
        events.append(event)
    return events


def _parse_line(line: str, number: int, now: datetime) -> Event:
    if line.startswith("{") and (event := _parse_json(line, number)):
        return event
    if m := ACCESS.search(line):
        status = int(m[3])
        level = "ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO"
        return Event(number, _access_time(m[1]), level, "access", f"{m[2]} status {status} {m[4]}".strip())
    if m := SYSLOG.match(line):
        return Event(number, _syslog_time(m[1], now), _level(_find_level(m[4]), m[4]), m[3][:100], m[4])
    return _parse_text(line, number)


def _parse_text(line: str, number: int) -> Event:
    when, rest = None, line
    if (m := ISO.search(line)) and m.start() < 12:
        when = _iso_time(m)
        rest = _tidy(line[: m.start()] + line[m.end() :])
    level, source = _find_level(rest[:80]), ""
    if level:
        rest = _tidy(rest[: level.start()] + rest[level.end() :])
        if s := SOURCE.match(rest):
            source, rest = s[1] or s[2], rest[s.end() :]
    return Event(number, when, _level(level, rest), source, rest or line)


def _parse_json(line: str, number: int) -> Event | None:
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(row, dict):
        return None

    def pick(*names: str) -> Any:
        return next((row[n] for n in names if row.get(n) is not None), None)

    message = pick("message", "msg", "event", "log", "error")  # Docker writes `log`.
    text = line
    if message is not None:
        extra = " ".join(f"{k}={v}" for k, v in row.items() if k not in KNOWN and isinstance(v, str | int | float))
        text = f"{message} {extra}".strip()
    level = LEVELS.get(str(pick("level", "severity")).upper()) or _level(_find_level(text[:80]), text)
    return Event(number, _json_time(pick(*TIMES)), level, str(pick("service", "logger", "source") or "")[:100], text)


def _find_level(text: str) -> re.Match[str] | None:
    """The first level in the text."""
    found = [m for m in (LEVEL.search(text), MARKED_LEVEL.search(text)) if m]
    return min(found, key=lambda m: m.start(), default=None)


def _level(found: re.Match[str] | None, message: str) -> str:
    if found:
        return LEVELS[found[found.lastindex or 0].upper()]
    return "ERROR" if IMPLIED_ERROR.search(message) else "INFO"


def _tidy(text: str) -> str:
    """Removes the brackets, separators and empty `time=` left behind once a timestamp or level is cut out."""
    return re.sub(r"^(?:\s*\[\s*\]|(?:time|ts|timestamp)=(?:\"\")?(?=\s)|[\s|:,-]+)+", "", text).strip()


def _iso_time(match: re.Match[str]) -> float | None:
    day, clock, fraction, zone = match.groups()
    try:
        stamp = datetime.fromisoformat(f"{day.replace('/', '-')}T{clock}{zone or 'Z'}")
        return _plausible(stamp.timestamp() + (float(f"0.{fraction}") if fraction else 0))
    except ValueError:
        return None


def _json_time(stamp: object) -> float | None:
    if isinstance(stamp, str):
        found = ISO.search(stamp)
        return _iso_time(found) if found else None
    if not isinstance(stamp, int | float) or isinstance(stamp, bool):
        return None
    for unit in (1, 1e3, 1e6, 1e9):  # Seconds, milliseconds, microseconds, nanoseconds.
        if abs(stamp) <= 1e11 * unit:
            return _plausible(stamp / unit)
    return None


def _access_time(text: str) -> float | None:
    try:
        return _plausible(datetime.strptime(text, "%d/%b/%Y:%H:%M:%S %z").timestamp())
    except ValueError:
        return None


def _syslog_time(text: str, now: datetime) -> float | None:
    """These lines have no year. The latest one that is not in the future is assumed."""
    for year in (now.year, now.year - 1):
        try:
            stamp = datetime.strptime(f"{year} {text}", "%Y %b %d %H:%M:%S").replace(tzinfo=UTC)
        except ValueError:
            continue
        if stamp <= now + timedelta(days=1):
            return stamp.timestamp()
    return None


def _plausible(stamp: float) -> float | None:
    return stamp if 0 < stamp < LATEST else None
