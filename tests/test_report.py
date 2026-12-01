"""Reading the hub's answer."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from custom_components.omabook.report import (
    BadAnswer,
    NewerReport,
    Refused,
    parse,
)

from .fake_hub import COVER_ID, PICTURE, line, refusal, report


def test_the_documented_report() -> None:
    read = parse(line(report()))
    assert (read.version, read.daemon, read.hub_version) == (1, "running", "0.10.0")
    assert read.generated == datetime(2026, 11, 30, 19, tzinfo=UTC)
    assert (read.work.state, read.work.done, read.work.total) == ("running", 2, 7)
    assert read.work.title == "Dune"
    assert read.failures[0].code == "AiTimedOut"
    assert read.backups.warnings[0].medium == "disk"
    assert read.reading.date == date(2026, 11, 30)
    assert read.reading.current.percent == 42.5
    assert read.reading.current.cover.id == COVER_ID
    assert read.reading.current.cover.data.startswith(PICTURE[:4])
    assert read.reading.goal.target == 24


@pytest.mark.parametrize("daemon", ["down", "not-answering"])
def test_without_a_running_daemon(daemon: str) -> None:
    read = parse(
        line(
            {
                "report": 1,
                "generated": "2026-11-30T19:00:00Z",
                "hub": {"version": "0.10.0", "daemon": daemon},
            }
        )
    )
    assert read.daemon == daemon
    assert (read.work, read.failures, read.backups, read.reading) == (None,) * 4


def test_optional_and_null_fields() -> None:
    answer = report()
    answer["work"] = {"state": "idle", "waiting": 0}
    answer["failures"] = []
    answer["backups"] = {"set_up": False, "last_snapshot": None, "warnings": []}
    answer["reading"]["goal"] = None
    answer["reading"]["current"] = None
    read = parse(line(answer))
    assert read.work.title is None and read.work.done is None
    assert read.failures == () and read.backups.last_snapshot is None
    assert read.reading.current is None and read.reading.goal is None


def test_titles_without_a_cover_and_no_titles() -> None:
    answer = report()
    del answer["reading"]["current"]["cover"]
    assert parse(line(answer)).reading.current.cover is None
    del answer["reading"]["current"]["title"]
    del answer["work"]["title"]
    del answer["failures"][0]["title"]
    read = parse(line(answer))
    assert read.reading.current.title is None and read.work.title is None
    assert read.failures[0].title is None


def test_a_warning_without_a_medium() -> None:
    answer = report()
    answer["backups"]["warnings"] = [{"kind": "no-second-disk", "medium": None}]
    assert parse(line(answer)).backups.warnings[0].medium is None


def test_a_library_that_is_gone() -> None:
    answer = report()
    answer["reading"] = {"available": False}
    assert parse(line(answer)).reading.available is False


def test_unknown_fields_and_values_are_passed_over() -> None:
    answer = report()
    answer["later"] = {"anything": [1, 2]}
    answer["hub"]["more"] = True
    answer["work"] = {"state": "paused", "waiting": 1, "kind": "x", "done": 1}
    answer["reading"]["new_figure"] = 5
    read = parse(line(answer))
    # What belongs to a job under way is read only of one.
    assert (read.work.state, read.work.kind, read.work.done) == ("paused", None, None)
    assert read.reading.streak_days == 3


@pytest.mark.parametrize(
    "value", ["7", -1, True, None, [], {}, float("nan"), float("inf"), 2**70]
)
def test_a_figure_that_is_none(value: object) -> None:
    answer = report()
    answer["reading"]["streak_days"] = value
    answer["reading"]["current"]["percent"] = value
    read = parse(line(answer))
    assert read.reading.streak_days is None
    assert read.reading.current.percent is None


def test_sections_of_the_wrong_shape() -> None:
    answer = report()
    answer.update(work=[], failures={}, backups="x", reading={"available": "yes"})
    read = parse(line(answer))
    assert (read.work, read.failures, read.backups, read.reading) == (None,) * 4


def test_text_is_bounded_and_clean() -> None:
    answer = report()
    answer["reading"]["current"]["title"] = "a\x00\n\ud800" + "b" * 999
    title = parse(line(answer)).reading.current.title
    assert title == "a" + "b" * 254


def test_times_need_a_zone() -> None:
    answer = report()
    answer["backups"]["last_snapshot"] = "2026-11-30T02:00:00"
    answer["generated"] = "yesterday"
    read = parse(line(answer))
    assert read.backups.last_snapshot is None and read.generated is None


@pytest.mark.parametrize(
    "cover",
    [
        {"id": "short"},
        {"id": COVER_ID.upper()},
        {"id": COVER_ID + "\n"},
        {"id": COVER_ID, "type": "image/png", "data": "/9j/4A=="},
        {"id": COVER_ID, "type": "image/jpeg", "data": "not base64!"},
        {"id": COVER_ID, "type": "image/jpeg", "data": "aGVsbG8="},
        {"id": COVER_ID, "type": "image/jpeg", "data": "/9j/" + "A" * 100_000},
        {"id": COVER_ID, "type": "image/jpeg", "data": None},
        "x",
    ],
)
def test_a_cover_that_is_none(cover: object) -> None:
    answer = report()
    answer["reading"]["current"]["cover"] = cover
    assert parse(line(answer)).reading.current.cover is None


def test_a_cover_said_to_be_had() -> None:
    answer = report()
    del answer["reading"]["current"]["cover"]["data"]
    cover = parse(line(answer)).reading.current.cover
    assert cover.id == COVER_ID and cover.data is None


@pytest.mark.parametrize(
    "code",
    [
        "only-report",
        "not-an-observer",
        "busy",
        "bad-input",
        "too-often",
        "unavailable",
        "some-later-code",
    ],
)
def test_refusals(code: str) -> None:
    with pytest.raises(Refused) as refused:
        parse(refusal(code, 30))
    assert (refused.value.code, refused.value.retry_after) == (code, 30)


def test_a_newer_report() -> None:
    answer = report()
    answer["report"] = 2
    with pytest.raises(NewerReport) as newer:
        parse(line(answer))
    assert newer.value.version == 2
    # Its refusals are still read.
    with pytest.raises(Refused):
        parse(line({"report": 2, "error": {"code": "busy"}}))


@pytest.mark.parametrize(
    "answer",
    [
        b"",
        b"This hub runs Omabook's hub session",
        b'{"report": 1, "hub": {"daemon": "run',
        b"\xff\xfe",
        b"[1]",
        b"null",
        b"{}",
        b"[" * 100_000,
        line({"report": "1", "hub": {"daemon": "running"}}),
        line({"report": True, "hub": {"daemon": "running"}}),
        line({"report": 0, "hub": {"daemon": "running"}}),
        line({"report": 1}),
        line({"report": 1, "hub": {}}),
        line({"report": 1, "error": "busy"}),
        line({"report": 1, "error": {"code": "A Title"}}),
    ],
)
def test_no_report_at_all(answer: bytes) -> None:
    with pytest.raises(BadAnswer):
        parse(answer)


def test_errors_never_quote_the_answer() -> None:
    cut = json.dumps(report()).encode()[:-5]
    with pytest.raises(BadAnswer) as bad:
        parse(cut)
    assert "Dune" not in str(bad.value)
    assert bad.value.__cause__ is None and bad.value.__suppress_context__


@pytest.mark.parametrize(
    "value", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"]
)
def test_a_time_outside_the_calendar(value: str) -> None:
    answer = report()
    answer["generated"] = value
    assert parse(line(answer)).generated is None
