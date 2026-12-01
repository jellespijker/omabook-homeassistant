"""The current book's cover, told only to an observer added with titles."""

from __future__ import annotations

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import OmabookConfigEntry, OmabookCoordinator
from .entity import OmabookEntity, reading_of

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OmabookConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([CurrentCover(hass, entry.runtime_data)])


class CurrentCover(OmabookEntity, ImageEntity):
    """Unknown while there is no cover to show."""

    _attr_content_type = "image/jpeg"

    def __init__(self, hass: HomeAssistant, coordinator: OmabookCoordinator) -> None:
        OmabookEntity.__init__(self, coordinator, "current_cover")
        ImageEntity.__init__(self, hass)
        self._shown: str | None = None
        self._follow()

    def _follow(self) -> None:
        cover = self.coordinator.cover
        shown = cover[0] if cover else None
        if shown != self._shown:
            self._shown = shown
            # The state is when the picture last changed.
            self._attr_image_last_updated = dt_util.utcnow() if shown else None

    @callback
    def _handle_coordinator_update(self) -> None:
        self._follow()
        super()._handle_coordinator_update()

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        return super().available and data is not None and reading_of(data) is not None

    async def async_image(self) -> bytes | None:
        if not self.available or self.coordinator.cover is None:
            return None
        return self.coordinator.cover[1]
