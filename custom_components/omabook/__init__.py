"""Omabook: an Omabook hub's health and its owner's reading, read-only."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .coordinator import OmabookConfigEntry, OmabookCoordinator, newer_report_issue

PLATFORMS = [Platform.BINARY_SENSOR, Platform.IMAGE, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: OmabookConfigEntry) -> bool:
    """Set up one hub."""
    coordinator = OmabookCoordinator(hass, entry)
    # Set up also when the hub doesn't answer: its entities are then
    # unavailable and it is asked again after the interval, where Home
    # Assistant's setup retries would ask more often than the hub wants.
    await coordinator.async_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OmabookConfigEntry) -> bool:
    """Unload one hub."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        ir.async_delete_issue(hass, DOMAIN, newer_report_issue(entry.entry_id))
    return unloaded
