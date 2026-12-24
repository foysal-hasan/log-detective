"""Find what changed. Every finding lists the log lines that support it."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from .miner import Template, mine
from .parser import Event, parse

BUCKETS = 48
MAX_FINDINGS = 25
MAX_TEMPLATES = 300
CHANGE = re.compile(
    r"\b(deploy(?:ed|ing|ment)?|rollout|rolled out|config(?:uration)? (?:re)?load(?:ed)?|migrat\w+|restart(?:ed|ing)?"
    r"|feature flag|scal(?:ed|ing) (?:up|down)|failover|version)\b", re.I
)


@dataclass(frozen=True)
class Finding:
    kind: str  # new, change, spike, silence or error
    score: float
    title: str
    detail: str
    lines: list[int]
    time: float | None
    template: int | None = None


@dataclass(frozen=True)
class Timeline:
    start: float
    width: float
    buckets: list[dict[str, float]]

    def place(self, time: float) -> int:
        return int((time - self.start) // self.width)


def analyse(lines: Sequence[str], now: datetime | None = None) -> dict[str, Any]:
    events = parse(lines, now)
    templates = mine(events)
    timeline, onset = bucketise(events), find_onset(events)
    findings = detect(events, templates, timeline, onset)
    return {
        "events": len(events),
        "timed": sum(e.time is not None for e in events),
        "levels": dict(Counter(e.level for e in events)),
        "onset": {"line": onset.line, "time": onset.time} if onset else None,
        "timeline": {"width": timeline.width, "buckets": timeline.buckets} if timeline else None,
        "templates": [
            {"id": t.id, "text": t.text, "count": t.count, "level": t.level, "first_line": t.first_line,
             "lines": t.lines[:50]}
            for t in sorted(templates, key=lambda t: -t.count)[:MAX_TEMPLATES]
        ],
        "template_count": len(templates),
        "findings": [asdict(f) for f in findings],
    }


def poisson_surprise(seen: int, expected: float) -> float:
    """-log10 of an upper bound on P(X >= seen) for a Poisson count (Chernoff bound)."""
    expected = max(expected, 0.5)
    if seen <= expected:
        return 0.0
    return (seen * math.log(seen / expected) - (seen - expected)) / math.log(10)


def bucketise(events: Sequence[Event]) -> Timeline | None:
    times = [e.time for e in events if e.time is not None]
    if len(times) < 2 or max(times) <= min(times):
        return None
    start = min(times)
    width = max((max(times) - start) / BUCKETS, 1.0)
    count = int((max(times) - start) // width) + 1
    timeline = Timeline(start, width, [{"start": start + i * width, "total": 0, "errors": 0} for i in range(count)])
    for e in events:
        if e.time is not None:
            bucket = timeline.buckets[timeline.place(e.time)]
            bucket["total"] += 1
            bucket["errors"] += e.is_error
    return timeline


def find_onset(events: Sequence[Event]) -> Event | None:
    """First error of the clearest change in error rate: the split that best separates low from high.
    By time and not by line, because exports can be newest first and files can be joined."""
    timed = _by_time(events)
    total = sum(e.is_error for e in timed)
    if total < 3 or len(timed) < 20:
        return None
    best, best_gain, before = None, 0.0, 0
    overall = total / len(timed)
    base = _likelihood(total, len(timed))
    for i, event in enumerate(timed):
        if event.is_error and i:
            after = total - before
            gain = _likelihood(before, i) + _likelihood(after, len(timed) - i) - base
            if gain > best_gain and after / (len(timed) - i) > overall:
                best, best_gain = event, gain
        before += event.is_error
    return best if best_gain > 5 else None


def _by_time(events: Iterable[Event]) -> list[Event]:
    return [e for _, e in sorted(((e.time, e) for e in events if e.time is not None), key=lambda pair: pair[0])]


def _likelihood(k: int, n: int) -> float:
    p = k / n if n else 0
    return (k * math.log(p) if k else 0) + ((n - k) * math.log(1 - p) if n > k else 0)


def detect(
    events: Sequence[Event], templates: Sequence[Template], timeline: Timeline | None, onset: Event | None
) -> list[Finding]:
    by_template: dict[int, list[Event]] = defaultdict(list)
    for e in events:
        by_template[e.template].append(e)
    found: list[Finding] = []
    if timeline:
        found += _spikes(templates, by_template, timeline)
        found += _silences(events, timeline)
    if onset and onset.time is not None:
        found += _new_messages(templates, by_template, onset.time)
        found += _changes(events, onset.line, onset.time)
    else:
        found += [
            Finding("error", 8 + math.log2(t.count + 1), f"Error: {t.text}", _times(t.count), t.lines[:20],
                    by_template[t.id][0].time, t.id)
            for t in templates if t.is_error
        ]
    new = {f.template for f in found if f.kind == "new"}
    kept = [f for f in found if f.kind != "spike" or f.template not in new]
    return sorted(kept, key=lambda f: -f.score)[:MAX_FINDINGS]


def _times(count: int) -> str:
    return f"{count} times in this log." if count > 1 else "Once in this log."


def _spikes(
    templates: Sequence[Template], by_template: Mapping[int, Sequence[Event]], timeline: Timeline
) -> Iterator[Finding]:
    width = timeline.width
    for t in templates:
        hits = [(timeline.place(e.time), e.line) for e in by_template[t.id] if e.time is not None]
        if len(hits) < 5:
            continue
        peak, seen = max(Counter(place for place, _ in hits).items(), key=lambda kv: kv[1])
        usual = (len(hits) - seen) / max(len(timeline.buckets) - 1, 1)
        surprise = poisson_surprise(seen, usual)
        if surprise >= 4:
            yield Finding(
                "spike", min(surprise, 30) * (1.5 if t.is_error else 0.6), f"Burst of: {t.text}",
                f"{seen} times in {width:.0f} s; the rest of the log averages {usual:.1f} per {width:.0f} s.",
                [line for place, line in hits if place == peak][:20], timeline.start + peak * width, t.id,
            )


def _silences(events: Sequence[Event], timeline: Timeline) -> Iterator[Finding]:
    usual = len(events) / len(timeline.buckets)
    if usual < 3:
        return
    gap_from = None
    for i, bucket in enumerate(timeline.buckets):  # The last bucket always holds the last event.
        if not bucket["total"]:
            gap_from = i if gap_from is None else gap_from
        elif gap_from is not None:
            length, start = i - gap_from, timeline.start + gap_from * timeline.width
            if length >= 2:
                before = [e.line for e in _by_time(events) if e.time is not None and e.time < start]
                yield Finding(
                    "silence", 6 + length, "The log went silent",
                    f"No lines for about {length * timeline.width:.0f} s where {usual * length:.0f} were expected.",
                    before[-1:], start,
                )
            gap_from = None


def _new_messages(
    templates: Sequence[Template], by_template: Mapping[int, Sequence[Event]], onset: float
) -> Iterator[Finding]:
    for t in templates:
        seen = _by_time(by_template[t.id])
        if seen and (first := seen[0]).time is not None and first.time >= onset and (t.is_error or t.level == "WARN"):
            yield Finding(
                "new", (14 if t.is_error else 7) + math.log2(t.count + 1), f"New after errors began: {t.text}",
                f"First seen at line {first.line}. {_times(t.count)}", [e.line for e in seen[:20]], first.time, t.id,
            )


def _changes(events: Sequence[Event], onset_line: int, onset: float) -> Iterator[Finding]:
    for e in events:
        if e.time is None or not onset - 900 <= e.time <= onset or e.is_error or not CHANGE.search(e.message):
            continue
        minutes = (onset - e.time) / 60
        yield Finding(
            "change", 18 - minutes / 2, f"Change before errors began: {e.message[:140]}",
            f"{minutes:.1f} minutes before the first error of the incident (line {onset_line}). "
            "Close in time does not prove cause.", [e.line], e.time, e.template,
        )
