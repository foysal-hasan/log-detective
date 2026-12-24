"""Group messages into templates, in the style of the Drain algorithm (He et al., 2017)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from .parser import Event

WILD = "<*>"
SIMILAR = 0.6
MAX_TOKENS = 60
MAX_MESSAGE = 4000
MAX_BUCKET = 100  # Messages that resemble none of these share one template, so hostile logs stay cheap.
MAX_LABEL = 400
MASKS = (
    re.compile(r"\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b", re.I),
    re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"),
    re.compile(r"(?<![\w.+-])[\w.+-]++@[\w-]+\.[\w.]+\b"),
    re.compile(r"\b0x[0-9a-f]+\b|\b(?=[0-9a-f]*\d)[0-9a-f]{8,}\b", re.I),
    re.compile(r"(?<![A-Za-z_\d])\d+(?:\.\d+)?(?=(?:ms|s|us|kb|mb|gb|%|m|h)?\b)", re.I),
)
# Status codes carry meaning, so they stay visible: "status 500" and "status 200" are different templates.
STATUS = re.compile(r"\b(status[ =:]+)(\d{3})\b", re.I)


@dataclass
class Template:
    id: int
    tokens: list[str]
    source: str
    first_line: int
    count: int = 0
    lines: list[int] = field(default_factory=list)
    levels: Counter[str] = field(default_factory=Counter)

    @property
    def text(self) -> str:
        return ((f"[{self.source}] " if self.source else "") + " ".join(self.tokens))[:MAX_LABEL]

    @property
    def level(self) -> str:
        return self.levels.most_common(1)[0][0]

    @property
    def is_error(self) -> bool:
        return self.level in ("ERROR", "FATAL")


@dataclass
class _Bucket:
    templates: list[Template] = field(default_factory=list)
    exact: dict[tuple[str, ...], Template] = field(default_factory=dict)
    other: Template | None = None


def mask(message: str) -> list[str]:
    message = STATUS.sub(lambda m: f"{m[1]}S{m[2]}S", message[:MAX_MESSAGE])
    for pattern in MASKS:
        message = pattern.sub(WILD, message)
    return re.sub(r"\bS(\d{3})S\b", r"\1", message).split()


def mine(events: Sequence[Event]) -> list[Template]:
    buckets: dict[tuple[int, str, str, bool], _Bucket] = {}
    templates: list[Template] = []
    for event in events:
        tokens = mask(event.message)[:MAX_TOKENS]
        lead = tokens[0] if tokens and WILD not in tokens[0] else WILD
        bucket = buckets.setdefault((len(tokens), lead, event.source, event.is_error), _Bucket())
        template = _find(bucket, tokens)
        if template is None:
            full = len(bucket.templates) >= MAX_BUCKET
            template = Template(len(templates), [WILD] * len(tokens) if full else tokens, event.source, event.line)
            templates.append(template)
            if full:
                bucket.other = template
            else:
                bucket.templates.append(template)
                bucket.exact[tuple(tokens)] = template
        template.count += 1
        template.lines.append(event.line)
        template.levels[event.level] += 1
        event.template = template.id
    return templates


def _find(bucket: _Bucket, tokens: list[str]) -> Template | None:
    known = bucket.exact.get(tuple(tokens))
    if known and known.tokens == tokens:
        return known
    best, score = None, 0.0
    for candidate in bucket.templates:
        pairs = list(zip(candidate.tokens, tokens, strict=True))
        same = sum(a == b for a, b in pairs) / max(len(tokens), 1)
        if same > score and not any(a != b and a.isdigit() and b.isdigit() for a, b in pairs):
            best, score = candidate, same
    if best is None or score < SIMILAR:
        return bucket.other
    best.tokens = [a if a == b else WILD for a, b in zip(best.tokens, tokens, strict=True)]
    bucket.exact[tuple(best.tokens)] = best
    return best
