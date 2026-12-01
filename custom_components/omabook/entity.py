"""What every entity of a hub shares."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import OmabookCoordinator
from .report import Reading, Report


def reading_of(report: Report) -> Reading | None:
    """The reading, when the hub told it."""
    reading = report.reading
    return reading if reading is not None and reading.available else None


class OmabookEntity(CoordinatorEntity[OmabookCoordinator]):
    """An entity of one hub."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: OmabookCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        report = coordinator.data
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Omabook hub",
            manufacturer="Omabook",
            entry_type=DeviceEntryType.SERVICE,
        )
        # Left out while unknown, so that the version known before stays.
        if report is not None and report.hub_version is not None:
            self._attr_device_info["sw_version"] = report.hub_version
