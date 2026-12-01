"""The hub's report, version 1, read from the one line the hub answers.

The shape is Omabook's docs/hub-report.md. Nothing here depends on Home
Assistant. What the hub sends is not taken on trust: a field that is missing,
null or of the wrong type reads as None, unknown fields are ignored, and only
an answer that can't be a report at all is an error.

Error messages never quote the answer: it may hold book titles.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

VERSION = 1

# Home Assistant takes states of at most 255 characters.
_MAX_TEXT = 255
# The hub makes covers of at most 48 KiB; anything far over that is not one.
_MAX_COVER = 64 * 1024
# The hub tells at most 10 failures, and each warning once per kind and medium.
_MAX_LIST = 50
_MAX_NUMBER = 2**53
_COVER_ID = re.compile(r"[0-9a-f]{64}")


class BadAnswer(Exception):
    """The answer is no report."""


class NewerReport(Exception):
    """The report has a version this integration doesn't know."""

    def __init__(self, version: int) -> None:
        super().__init__(f"the hub's report is version {version}")
        self.version = version


class Refused(Exception):
    """The hub refused to answer, with one of its codes."""

    def __init__(self, code: str, retry_after: int | None = None) -> None:
        super().__init__(f"the hub refused: {code}")
        self.code = code
        self.retry_after = retry_after


@dataclass(frozen=True)
class Work:
    state: str | None
    waiting: int | None
    kind: str | None
    done: int | None
    total: int | None
    title: str | None


@dataclass(frozen=True)
class Failure:
    kind: str | None
    code: str | None
    at: datetime | None
    title: str | None


@dataclass(frozen=True)
class Warning_:
    kind: str
    medium: str | None


@dataclass(frozen=True)
class Backups:
    set_up: bool | None
    last_snapshot: datetime | None
    warnings: tuple[Warning_, ...] | None


@dataclass(frozen=True)
class Cover:
    id: str
    # None when the hub left it out, as it was said to be had already.
    data: bytes | None


@dataclass(frozen=True)
class Current:
    percent: float | None
    last_read: datetime | None
    title: str | None
    cover: Cover | None


@dataclass(frozen=True)
class Goal:
    kind: str | None
    target: float | None
    done: float | None


@dataclass(frozen=True)
class Reading:
    available: bool
    date: date | None = None
    current: Current | None = None
    books_being_read: int | None = None
    today_seconds: int | None = None
    year_seconds: int | None = None
    streak_days: int | None = None
    longest_streak_days: int | None = None
    finished_this_year: int | None = None
    goal: Goal | None = None


@dataclass(frozen=True)
class Report:
    version: int
    generated: datetime | None
    daemon: str
    hub_version: str | None
    # Each is None when the hub didn't send it, as when its daemon isn't running.
    work: Work | None
    failures: tuple[Failure, ...] | None
    backups: Backups | None
    reading: Reading | None


def _object(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    # No control characters, and no half of a surrogate pair, which can't be stored.
    cleaned = "".join(
        c for c in value if c >= " " and c != "\x7f" and not "\ud800" <= c <= "\udfff"
    ).strip()
    return cleaned[:_MAX_TEXT] or None


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value if 0 <= value <= _MAX_NUMBER else None


def _count(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
        # A time without its zone can't be placed.
        if when.tzinfo is None:
            return None
        # One at the very end of the calendar has no UTC to be shown in.
        return when.astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def _day(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _work(value: Any) -> Work | None:
    if (work := _object(value)) is None:
        return None
    state = _text(work.get("state"))
    running = state == "running"
    return Work(
        state=state,
        waiting=_count(work.get("waiting")),
        # Said only of a job under way.
        kind=_text(work.get("kind")) if running else None,
        done=_count(work.get("done")) if running else None,
        total=_count(work.get("total")) if running else None,
        title=_text(work.get("title")) if running else None,
    )


def _failures(value: Any) -> tuple[Failure, ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(
        Failure(
            kind=_text(item.get("kind")),
            code=_text(item.get("code")),
            at=_time(item.get("at")),
            title=_text(item.get("title")),
        )
        for item in value[:_MAX_LIST]
        if isinstance(item, dict)
    )


def _warnings(value: Any) -> tuple[Warning_, ...] | None:
    if not isinstance(value, list):
        return None
    warnings = []
    for item in value[:_MAX_LIST]:
        if not isinstance(item, dict):
            continue
        # A warning with no readable kind is still a warning.
        warnings.append(
            Warning_(
                kind=_text(item.get("kind")) or "unknown",
                medium=_text(item.get("medium")),
            )
        )
    return tuple(warnings)


def _backups(value: Any) -> Backups | None:
    if (backups := _object(value)) is None:
        return None
    return Backups(
        set_up=_bool(backups.get("set_up")),
        last_snapshot=_time(backups.get("last_snapshot")),
        warnings=_warnings(backups.get("warnings")),
    )


def _cover(value: Any) -> Cover | None:
    if (cover := _object(value)) is None:
        return None
    # The id goes back to the hub on the next ask: nothing else may pass for one.
    identifier = cover.get("id")
    if not isinstance(identifier, str) or not _COVER_ID.fullmatch(identifier):
        return None
    if "data" not in cover:
        return Cover(identifier, None)
    data = cover["data"]
    if cover.get("type") != "image/jpeg" or not isinstance(data, str):
        return None
    try:
        picture = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(picture) > _MAX_COVER or not picture.startswith(b"\xff\xd8\xff"):
        return None
    return Cover(identifier, picture)


def _current(value: Any) -> Current | None:
    if (current := _object(value)) is None:
        return None
    percent = _number(current.get("percent"))
    return Current(
        percent=None if percent is None else min(percent, 100),
        last_read=_time(current.get("last_read")),
        title=_text(current.get("title")),
        cover=_cover(current.get("cover")),
    )


def _goal(value: Any) -> Goal | None:
    if (goal := _object(value)) is None:
        return None
    return Goal(
        kind=_text(goal.get("kind")),
        target=_number(goal.get("target")),
        done=_number(goal.get("done")),
    )


def _reading(value: Any) -> Reading | None:
    if (reading := _object(value)) is None:
        return None
    if (available := _bool(reading.get("available"))) is None:
        return None
    if not available:
        return Reading(available=False)
    return Reading(
        available=True,
        date=_day(reading.get("date")),
        current=_current(reading.get("current")),
        books_being_read=_count(reading.get("books_being_read")),
        today_seconds=_count(reading.get("today_seconds")),
        year_seconds=_count(reading.get("year_seconds")),
        streak_days=_count(reading.get("streak_days")),
        longest_streak_days=_count(reading.get("longest_streak_days")),
        finished_this_year=_count(reading.get("finished_this_year")),
        goal=_goal(reading.get("goal")),
    )


def parse(line: bytes) -> Report:
    """Read the hub's answer. Raises BadAnswer, Refused or NewerReport."""
    try:
        answer = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        # The cause would carry the answer along.
        raise BadAnswer("the answer is not one line of JSON") from None
    if not isinstance(answer, dict):
        raise BadAnswer("the answer is not a JSON object")
    version = answer.get("report")
    if type(version) is not int or version < 1:
        raise BadAnswer("the answer has no report version")
    # A refusal is read whatever its version.
    if "error" in answer:
        error = _object(answer["error"])
        code = _text(error.get("code")) if error else None
        if error is None or code is None or not re.fullmatch(r"[a-z-]{1,40}", code):
            raise BadAnswer("the answer is a refusal without a code")
        raise Refused(code, _count(error.get("retry_after")))
    if version > VERSION:
        raise NewerReport(version)
    hub = _object(answer.get("hub"))
    daemon = _text(hub.get("daemon")) if hub else None
    if hub is None or daemon is None:
        raise BadAnswer("the report doesn't say how the hub stands")
    return Report(
        version=version,
        generated=_time(answer.get("generated")),
        daemon=daemon,
        hub_version=_text(hub.get("version")),
        work=_work(answer.get("work")),
        failures=_failures(answer.get("failures")),
        backups=_backups(answer.get("backups")),
        reading=_reading(answer.get("reading")),
    )
