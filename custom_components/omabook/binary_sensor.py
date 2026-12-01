"""Whether the hub's backups are set up, and whether they have a problem."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import OmabookConfigEntry
from .entity import OmabookEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OmabookConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            BackupProblem(coordinator, "backup_problem"),
            BackupsSetUp(coordinator, "backups_set_up"),
        ]
    )


class _Backups(OmabookEntity, BinarySensorEntity):
    @property
    def available(self) -> bool:
        data = self.coordinator.data
        return super().available and data is not None and data.backups is not None


class BackupProblem(_Backups):
    """On while the hub has a backup warning standing."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        if not self.available or self.coordinator.data.backups.warnings is None:
            return None
        return bool(self.coordinator.data.backups.warnings)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.available:
            return None
        return {
            "warnings": [
                {"kind": warning.kind, "medium": warning.medium}
                for warning in self.coordinator.data.backups.warnings or ()
            ]
        }


class BackupsSetUp(_Backups):
    """On when snapshots are set up on the hub."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        if not self.available:
            return None
        return self.coordinator.data.backups.set_up
