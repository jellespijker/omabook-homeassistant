"""Diagnostics: only what is listed here leaves.

Not the keys, the address or the user, and nothing about a book: no title, no
cover. A list of allowed fields rather than of removed ones, so that a field a
newer hub adds stays out.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from homeassistant.const import CONF_PORT
from homeassistant.core import HomeAssistant

from .const import CONF_HOST_KEY_TYPE
from .coordinator import OmabookConfigEntry
from .report import Report

_CODE = re.compile(r"[A-Za-z0-9._-]{1,64}")
_DAEMON = {"running", "down", "not-answering"}
_STATE = {"idle", "running", "unavailable"}
_KIND = {"graph"}
_WARNING = {
    "password-missing",
    "unreadable",
    "disk-absent",
    "snapshot-failed",
    "snapshot-old",
    "no-snapshot",
    "check-failed",
    "check-overdue",
    "data-check-failed",
    "data-check-overdue",
    "disk-nearly-full",
    "no-second-disk",
    "no-copy-away",
}
_MEDIUM = {"own", "disk", "away"}
_GOAL = {"books", "hours"}
# How an ask can fail: the integration's own words and the hub's refusals.
_PROBLEM = {
    "cannot_connect",
    "bad_answer",
    "newer_report",
    "host_key",
    "key_refused",
    "not_an_observer",
    "only-report",
    "busy",
    "bad-input",
    "too-often",
    "unavailable",
}


def _one_of(value: str | None, known: set[str]) -> str | None:
    if value is None:
        return None
    return value if value in known else "other"


def _code(value: str | None) -> str | None:
    if value is None:
        return None
    return value if _CODE.fullmatch(value) else "other"


def _when(value: date | datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _report(report: Report) -> dict[str, Any]:
    shown: dict[str, Any] = {
        "report": report.version,
        "generated": _when(report.generated),
        "hub": {
            "version": _code(report.hub_version),
            "daemon": _one_of(report.daemon, _DAEMON),
        },
        "work": None,
        "failures": None,
        "backups": None,
        "reading": None,
    }
    if (work := report.work) is not None:
        shown["work"] = {
            "state": _one_of(work.state, _STATE),
            "kind": _one_of(work.kind, _KIND),
            "waiting": work.waiting,
            "done": work.done,
            "total": work.total,
            "has_title": work.title is not None,
        }
    if report.failures is not None:
        shown["failures"] = [
            {
                "kind": _one_of(failure.kind, _KIND),
                "code": _code(failure.code),
                "at": _when(failure.at),
                "has_title": failure.title is not None,
            }
            for failure in report.failures
        ]
    if (backups := report.backups) is not None:
        shown["backups"] = {
            "set_up": backups.set_up,
            "last_snapshot": _when(backups.last_snapshot),
            "warnings": None
            if backups.warnings is None
            else [
                {
                    "kind": _one_of(warning.kind, _WARNING),
                    "medium": _one_of(warning.medium, _MEDIUM),
                }
                for warning in backups.warnings
            ],
        }
    if (reading := report.reading) is not None:
        current, goal = reading.current, reading.goal
        shown["reading"] = {
            "available": reading.available,
            "date": _when(reading.date),
            "current": None
            if current is None
            else {
                "percent": current.percent,
                "last_read": _when(current.last_read),
                "has_title": current.title is not None,
                "has_cover": current.cover is not None,
            },
            "books_being_read": reading.books_being_read,
            "today_seconds": reading.today_seconds,
            "year_seconds": reading.year_seconds,
            "streak_days": reading.streak_days,
            "longest_streak_days": reading.longest_streak_days,
            "finished_this_year": reading.finished_this_year,
            "goal": None
            if goal is None
            else {
                "kind": _one_of(goal.kind, _GOAL),
                "target": goal.target,
                "done": goal.done,
            },
        }
    return shown


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: OmabookConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": {
            "port": entry.data[CONF_PORT],
            "host_key_type": entry.data[CONF_HOST_KEY_TYPE],
            "options": dict(entry.options),
        },
        "last_ask_succeeded": coordinator.last_update_success,
        "problem": _one_of(coordinator.problem, _PROBLEM),
        "has_cover": coordinator.cover is not None,
        # The last report that was read, which may be from before a failure.
        "report": None if coordinator.data is None else _report(coordinator.data),
    }
