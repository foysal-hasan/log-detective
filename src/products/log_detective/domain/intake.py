"""Turns an uploaded or pasted log into clean lines. Secrets are removed here, before anything is saved."""

from __future__ import annotations

from foundation.domain.errors import InvalidInput
from foundation.domain.redaction import SHAPES, redact

from .investigations import CleanLog

MAX_LINES = 200_000
MAX_LINE = 10_000
LINES_AT_ONCE = 2000


def decode_log(data: bytes) -> str:
    if b"\0" in data[:4096]:
        raise InvalidInput("This looks like a binary, compressed or UTF-16 file. Unpack it or save it as UTF-8 first.")
    return data.decode("utf-8-sig", "replace")


def clean_log(text: str) -> CleanLog:
    text = text.encode("utf-8", "replace").decode("utf-8").replace("\0", "\ufffd")
    text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not text.strip():
        raise InvalidInput("The log is empty.")
    total = text.count("\n") + 1
    if total > MAX_LINES:
        raise InvalidInput(f"The log has {total:,} lines; the limit is {MAX_LINES:,}. Cut it to the hours around it.")
    text, redacted = redact(text, SHAPES)  # A private key can span many lines, so this sees the whole text.
    raw, lines = text.split("\n"), list[str]()
    # In pieces, because a pattern that runs over megabytes would hold up every other request.
    for start in range(0, len(raw), LINES_AT_ONCE):
        piece, found = redact("\n".join(raw[start : start + LINES_AT_ONCE]))
        lines += piece.split("\n")
        redacted += found
    cut = sum(len(line) > MAX_LINE for line in lines)
    lines = [line[:MAX_LINE] for line in lines]
    return CleanLog(lines, sum(map(len, lines)) + len(lines), redacted, cut)
