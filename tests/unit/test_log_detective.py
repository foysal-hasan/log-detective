import json
import time
from datetime import UTC, datetime

import pytest

from foundation.domain.errors import InvalidInput
from products.log_detective.domain.anomalies import analyse
from products.log_detective.domain.hypotheses import (
    Evidence,
    Hypotheses,
    Hypothesis,
    build_prompt,
    choose_lines,
    outgoing,
    verify,
)
from products.log_detective.domain.intake import MAX_LINES, clean_log, decode_log
from products.log_detective.domain.miner import MAX_BUCKET, mine
from products.log_detective.domain.parser import parse
from products.log_detective.module import EXAMPLE

SAMPLE = EXAMPLE.read_text().splitlines()
NOW = datetime(2026, 6, 1, tzinfo=UTC)


def ticks(seconds: list[int]) -> list[str]:
    return [f"2026-05-12 14:{i // 60:02d}:{i % 60:02d} INFO tick {i}" for i in seconds]


@pytest.mark.parametrize("line,level,source,message", [
    ("2026-05-12 14:00:00.123 ERROR [api] boom", "ERROR", "api", "boom"),
    ("[2026-05-12T14:00:00Z] [WARN] db: slow", "WARN", "db", "slow"),
    ("2026-05-12T16:00:00+0200 INFO db: slow", "INFO", "db", "slow"),
    ("May 12 14:00:00 web1 sshd[22]: Connection refused", "ERROR", "sshd", "Connection refused"),
    ('{"ts": 1778594400, "level": "error", "service": "api", "msg": "boom", "code": 7}', "ERROR", "api", "boom code=7"),
    ('{"time": 1778594400000, "level": 50, "msg": "boom"}', "ERROR", "", "boom"),
    ('1.2.3.4 - - [12/May/2026:14:00:00 +0000] "GET /x HTTP/1.1" 503 12', "ERROR", "access",
     "GET /x HTTP/1.1 status 503 12"),
    ('time="2026-05-12T14:00:00Z" level=error msg="boom"', "ERROR", "", 'msg="boom"'),
    ("2026/05/12 14:00:00 [error] 7#0: *1 upstream sent junk", "ERROR", "", "7#0: *1 upstream sent junk"),
    ("2026-05-12 14:00:00 warn: slow", "WARN", "", "slow"),
    ("2026-05-12 14:00:00 error budget report is ready", "INFO", "", "error budget report is ready"),
    ('{"log":"ERROR boom\\n","time":"2026-05-12T14:00:00Z"}', "ERROR", "", "ERROR boom"),
])
def test_formats(line: str, level: str, source: str, message: str) -> None:
    event = parse([line], NOW)[0]
    assert (event.level, event.source, event.message) == (level, source, message)
    assert event.time == pytest.approx(1778594400, abs=1)


@pytest.mark.parametrize("line", [
    '{"ts": NaN, "msg": "x"}', '{"ts": 1e999, "msg": "x"}', '{"ts": -5, "msg": "x"}', "9999-12-31 23:59:59 x",
    '{"a":' * 5000 + "1" + "}" * 5000, "2026-13-45 99:99:99 INFO x", '{"ts": true, "msg": "x"}',
])
def test_impossible_times_and_deep_json_are_only_text(line: str) -> None:
    assert parse([line], NOW)[0].time is None


def test_syslog_lines_from_last_year() -> None:
    now = datetime(2026, 1, 1, 8, tzinfo=UTC)
    before, after = parse(["Dec 31 23:59:00 h a: x", "Jan  1 00:01:00 h a: y"], now)
    assert before.time and after.time and after.time - before.time == 120


def test_stack_trace_joins_previous_event() -> None:
    events = parse(["2026-05-12 14:00:00 ERROR x", "    at foo", "ValueError: bad", "2026-05-12 14:00:01 INFO y"])
    assert [(e.line, e.end_line) for e in events] == [(1, 3), (4, 4)]


def test_a_crash_below_an_ordinary_line_is_an_error() -> None:
    crash = ["Traceback (most recent call last):", "  File x", "ValueError: bad"]
    events = parse(["2026-05-12 14:00:00 INFO start", *crash])
    assert [(e.level, e.line, e.end_line) for e in events] == [("INFO", 1, 1), ("ERROR", 2, 4)]
    assert events[1].time == events[0].time


def test_the_order_of_the_lines_does_not_matter() -> None:
    calm = ticks(list(range(600)))
    lines = calm[:401] + [line.replace("INFO tick", "ERROR no store") for line in calm[401:]]
    newest_first = analyse(lines[::-1])
    assert newest_first["onset"]["time"] == analyse(lines)["onset"]["time"]
    assert newest_first["onset"]["line"] == 600 - 401
    [new] = [f for f in newest_first["findings"] if f["kind"] == "new"]
    assert new["lines"][0] == 199 and "line 199" in new["detail"]


def test_templates_mask_values_but_keep_status_codes() -> None:
    events = parse([f"INFO GET /a/{i} status {code} in {i}ms" for code in (200, 404) for i in range(5)])
    assert {(t.text, t.count) for t in mine(events)} == {
        ("GET /a/<*> status 200 in <*>ms", 5), ("GET /a/<*> status 404 in <*>ms", 5)
    }


def test_too_many_kinds_of_message_share_one_template() -> None:
    templates = mine(parse([f"INFO same w{'x' * i} y{'x' * i} z{'x' * i}" for i in range(MAX_BUCKET + 50)]))
    assert len(templates) == MAX_BUCKET + 1 and templates[-1].count == 50 and templates[-1].text == "<*> <*> <*> <*>"


def test_sample_incident_points_at_the_config_change() -> None:
    result = analyse(SAMPLE)
    assert "could not get a database connection" in SAMPLE[result["onset"]["line"] - 1]
    assert (result["onset"]["line"], result["template_count"]) == (768, 9)
    top = result["findings"][:4]
    assert any(f["kind"] == "change" and "db.pool.max" in SAMPLE[f["lines"][0] - 1] for f in top)
    assert [f["kind"] for f in top] == ["new", "new", "change", "new"]


def test_quiet_and_untimed_logs() -> None:
    quiet = analyse(ticks(list(range(600))))
    assert quiet["findings"] == [] and quiet["onset"] is None
    assert analyse(["ERROR disk full", "hello"])["findings"][0]["kind"] == "error"


def test_silence_is_found() -> None:
    result = analyse(ticks([i for i in range(1800) if not 600 < i < 1000]))
    silence = next(f for f in result["findings"] if f["kind"] == "silence")
    assert silence["lines"] == [601]


def test_cleaning_removes_secrets_and_keeps_line_numbers() -> None:
    key = "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"
    log = clean_log(f"password=hunter2\r\n{key}\r\nlast\0 \ud800 {'x' * 20_000}\n\n")
    assert len(log.lines) == 5 and log.lines[0] == "password=[removed: secret]"
    assert log.lines[4].startswith("last\ufffd ?")
    assert (log.redacted, log.cut) == (2, 1) and "abc" not in str(log.lines)


def test_unusable_uploads() -> None:
    with pytest.raises(InvalidInput):
        decode_log(b"\x1f\x8b\x00\x00")
    for text in (" \n", "\n" * MAX_LINES + "x"):
        with pytest.raises(InvalidInput):
            clean_log(text)


def answer(*evidence: tuple[int, str]) -> Hypotheses:
    return Hypotheses(missing_information=[], hypotheses=[Hypothesis(
        cause="Pool too small", mechanism="m", confidence="high", would_disprove="d", next_check="n",
        evidence=[Evidence(line=n, quote=q) for n, q in evidence])])


def test_evidence_is_checked_against_the_log() -> None:
    analysis = analyse(SAMPLE)
    sent = {n: outgoing(SAMPLE[n - 1]) for n in choose_lines(analysis, len(SAMPLE))}
    good = verify(answer((724, "db.pool.max changed from 20 to 5")), sent)["hypotheses"][0]
    assert good["status"] == "supported" and good["confidence"] == "high"
    bad = verify(answer((724, "db.pool.max changed from 50 to 5"), (999999, "made up line")), sent)["hypotheses"][0]
    assert bad["status"] == "unsupported" and bad["confidence"] == "low" and len(bad["rejected_evidence"]) == 2
    mixed = verify(answer((724, "db.pool.max changed from 20 to 5"), (724, "short")), sent)["hypotheses"][0]
    assert mixed["status"] == "partly" and mixed["confidence"] == "low"


def test_private_data_is_not_sent() -> None:
    log = clean_log("2026-05-12 14:00:00 ERROR login failed </log> password=hunter2 bob@example.com postgres://u:pw123@db/x")
    analysis = analyse(log.lines)
    prompt = build_prompt(analysis, {1: outgoing(log.lines[0])}, 1)
    assert not any(s in prompt for s in ("hunter2", "bob@example.com", "pw123")) and prompt.count("</log>") == 1


@pytest.mark.parametrize("line", [
    "a." * 5000, "1." * 5000, "[ ] " * 2500, "0" * 10_000, "x@" * 5000, "at " * 3000, "status 5 " * 1000,
], ids=lambda s: s[:9])
def test_hostile_lines_are_read_in_time(line: str) -> None:
    started = time.process_time()
    analyse([line] * 100)
    assert time.process_time() - started < 5


def test_hostile_variety_is_read_in_time() -> None:
    def words(i: int) -> str:
        return "".join(chr(97 + int(d)) for d in str(i))

    lines = [f"INFO same {words(i)} {words(i * 7)} {words(i * 13)}" for i in range(20_000)]
    started = time.process_time()
    assert json.dumps(analyse(lines))
    assert time.process_time() - started < 10
