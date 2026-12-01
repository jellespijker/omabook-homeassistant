"""The report's figures."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OmabookConfigEntry, OmabookCoordinator
from .entity import OmabookEntity, reading_of
from .report import Report

PARALLEL_UPDATES = 0

# The hub may add values without a new report version: those read as "other".
DAEMON_STATES = ["running", "down", "not-answering", "other"]
WORK_STATES = ["idle", "running", "unavailable", "other"]


@dataclass(frozen=True, kw_only=True)
class OmabookSensorDescription(SensorEntityDescription):
    value: Callable[[Report], Any]
    # Whether the report holds this sensor's part at all.
    present: Callable[[Report], bool]
    attributes: Callable[[Report], dict[str, Any]] | None = None


def _always(report: Report) -> bool:
    return True


def _has_work(report: Report) -> bool:
    return report.work is not None


def _has_reading(report: Report) -> bool:
    return reading_of(report) is not None


def _known(value: str | None, options: list[str]) -> str | None:
    if value is None:
        return None
    return value if value in options else "other"


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _work_attributes(report: Report) -> dict[str, Any]:
    work = report.work
    assert work is not None
    attributes: dict[str, Any] = {"hub_state": work.state}
    if work.state == "running":
        attributes |= {"kind": work.kind, "done": work.done, "total": work.total}
        if work.title is not None:
            attributes["title"] = work.title
    return attributes


def _work_progress(report: Report) -> float | None:
    work = report.work
    if work is None or work.done is None or not work.total:
        return None
    return round(min(work.done / work.total, 1) * 100, 1)


def _failure_attributes(report: Report) -> dict[str, Any]:
    failures = []
    for failure in report.failures or ():
        item = {"kind": failure.kind, "code": failure.code, "at": _time(failure.at)}
        if failure.title is not None:
            item["title"] = failure.title
        failures.append(item)
    return {"failures": failures}


def _current(field: str) -> Callable[[Report], Any]:
    def value(report: Report) -> Any:
        reading = reading_of(report)
        if reading is None or reading.current is None:
            return None
        return getattr(reading.current, field)

    return value


def _reading(field: str) -> Callable[[Report], Any]:
    def value(report: Report) -> Any:
        reading = reading_of(report)
        return None if reading is None else getattr(reading, field)

    return value


def _today_attributes(report: Report) -> dict[str, Any]:
    reading = reading_of(report)
    day = reading.date if reading else None
    return {"date": None if day is None else day.isoformat()}


def _goal_progress(report: Report) -> float | None:
    reading = reading_of(report)
    goal = reading.goal if reading else None
    if goal is None or goal.done is None or not goal.target:
        return None
    progress = goal.done / goal.target * 100
    # A target next to nothing would make a figure Home Assistant won't take.
    return round(progress, 1) if math.isfinite(progress) else None


def _goal_attributes(report: Report) -> dict[str, Any]:
    reading = reading_of(report)
    goal = reading.goal if reading else None
    if goal is None:
        return {}
    return {"kind": goal.kind, "target": goal.target, "done": goal.done}


def _count(key: str, value: Callable[[Report], Any]) -> OmabookSensorDescription:
    return OmabookSensorDescription(
        key=key,
        state_class=SensorStateClass.MEASUREMENT,
        value=value,
        present=_has_reading,
    )


SENSORS: tuple[OmabookSensorDescription, ...] = (
    OmabookSensorDescription(
        key="hub_status",
        device_class=SensorDeviceClass.ENUM,
        options=DAEMON_STATES,
        value=lambda report: _known(report.daemon, DAEMON_STATES),
        present=_always,
    ),
    OmabookSensorDescription(
        key="hub_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda report: report.hub_version,
        present=_always,
    ),
    OmabookSensorDescription(
        key="report_time",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda report: report.generated,
        present=_always,
    ),
    OmabookSensorDescription(
        key="work_state",
        device_class=SensorDeviceClass.ENUM,
        options=WORK_STATES,
        value=lambda report: _known(report.work.state, WORK_STATES),
        present=_has_work,
        attributes=_work_attributes,
    ),
    OmabookSensorDescription(
        key="work_progress",
        native_unit_of_measurement=PERCENTAGE,
        value=_work_progress,
        present=_has_work,
    ),
    OmabookSensorDescription(
        key="books_waiting",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda report: report.work.waiting,
        present=_has_work,
    ),
    OmabookSensorDescription(
        key="recent_failures",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda report: len(report.failures),
        present=lambda report: report.failures is not None,
        attributes=_failure_attributes,
    ),
    OmabookSensorDescription(
        key="last_snapshot",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda report: report.backups.last_snapshot,
        present=lambda report: report.backups is not None,
    ),
    OmabookSensorDescription(
        key="current_book",
        value=_current("title"),
        present=_has_reading,
    ),
    OmabookSensorDescription(
        key="reading_progress",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        value=_current("percent"),
        present=_has_reading,
    ),
    OmabookSensorDescription(
        key="last_read",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_current("last_read"),
        present=_has_reading,
    ),
    _count("books_being_read", _reading("books_being_read")),
    OmabookSensorDescription(
        key="reading_time_today",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("today_seconds"),
        present=_has_reading,
        attributes=_today_attributes,
    ),
    OmabookSensorDescription(
        key="reading_time_year",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("year_seconds"),
        present=_has_reading,
    ),
    OmabookSensorDescription(
        key="reading_streak",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("streak_days"),
        present=_has_reading,
    ),
    OmabookSensorDescription(
        key="longest_reading_streak",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value=_reading("longest_streak_days"),
        present=_has_reading,
    ),
    _count("books_finished_year", _reading("finished_this_year")),
    OmabookSensorDescription(
        key="reading_goal",
        native_unit_of_measurement=PERCENTAGE,
        value=_goal_progress,
        present=_has_reading,
        attributes=_goal_attributes,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OmabookConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(OmabookSensor(coordinator, each) for each in SENSORS)


class OmabookSensor(OmabookEntity, SensorEntity):
    """One figure of the report."""

    entity_description: OmabookSensorDescription

    def __init__(
        self, coordinator: OmabookCoordinator, description: OmabookSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data is not None
            and self.entity_description.present(self.coordinator.data)
        )

    @property
    def native_value(self) -> Any:
        if not self.available:
            return None
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attributes is None or not self.available:
            return None
        return self.entity_description.attributes(self.coordinator.data)
