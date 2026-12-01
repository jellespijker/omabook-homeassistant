"""Polls the hub and keeps its latest report and cover."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import hub
from .const import (
    CONF_HOST_KEY,
    CONF_HOST_KEY_TYPE,
    CONF_PRIVATE_KEY,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_ASK_GAP,
)
from .report import VERSION, BadAnswer, NewerReport, Refused, Report

_LOGGER = logging.getLogger(__name__)

type OmabookConfigEntry = ConfigEntry[OmabookCoordinator]


def newer_report_issue(entry_id: str) -> str:
    """The id of the repair issue for a report too new to read."""
    return f"newer_report_{entry_id}"


class OmabookCoordinator(DataUpdateCoordinator[Report]):
    """One hub's reports."""

    config_entry: OmabookConfigEntry

    def __init__(self, hass: HomeAssistant, entry: OmabookConfigEntry) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )
        # The current book's cover: its id and the picture.
        self.cover: tuple[str, bytes] | None = None
        # What kind of failure the last ask ended in, for diagnostics.
        self.problem: str | None = None
        self._not_before = 0.0
        self._failure: str | None = None
        # Set once the hub or this side is not to be trusted any more: nothing
        # is asked again until the entry is set up anew.
        self._blocked: str | None = None

    async def _async_update_data(self) -> Report:
        if self._blocked is not None:
            raise ConfigEntryAuthFailed(self._blocked)
        now = self.hass.loop.time()
        if now < self._not_before:
            # Asked a moment ago, as by a refresh by hand: the same outcome.
            if self._failure is not None:
                raise UpdateFailed(self._failure)
            if self.data is not None:
                return self.data
        self._not_before = now + MIN_ASK_GAP
        try:
            report = await self._ask()
        except hub.HostKeyMismatch as err:
            raise self._distrust("host_key", err) from err
        except hub.KeyRefused as err:
            raise self._distrust("key_refused", err) from err
        except Refused as err:
            if err.code == "not-an-observer":
                raise self._distrust("not_an_observer", err) from err
            if err.retry_after:
                self._not_before = now + max(MIN_ASK_GAP, min(err.retry_after, 3600))
            raise self._failed(err.code, str(err)) from err
        except NewerReport as err:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                newer_report_issue(self.config_entry.entry_id),
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="newer_report",
                translation_placeholders={
                    "version": str(err.version),
                    "known": str(VERSION),
                },
            )
            raise self._failed("newer_report", str(err)) from err
        except BadAnswer as err:
            raise self._failed("bad_answer", str(err)) from err
        except hub.HubError as err:
            raise self._failed("cannot_connect", str(err)) from err
        ir.async_delete_issue(
            self.hass, DOMAIN, newer_report_issue(self.config_entry.entry_id)
        )
        self.problem = self._failure = None
        self._keep_cover(report)
        self._keep_version(report)
        return report

    async def _ask(self) -> Report:
        data = self.config_entry.data
        answer = await hub.ask(
            hub.Address(data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME]),
            data[CONF_PRIVATE_KEY],
            data[CONF_HOST_KEY],
            data[CONF_HOST_KEY_TYPE],
            self.cover[0] if self.cover else "",
        )
        return answer.report

    def _failed(self, problem: str, message: str) -> UpdateFailed:
        self.problem = problem
        self._failure = message
        return UpdateFailed(message)

    def _distrust(self, reason: str, err: Exception) -> ConfigEntryAuthFailed:
        self.problem = reason
        self._blocked = str(err)
        # Started here to say why; Home Assistant starts no second one.
        self.config_entry.async_start_reauth(self.hass, data={"reason": reason})
        return ConfigEntryAuthFailed(self._blocked)

    def _keep_cover(self, report: Report) -> None:
        reading = report.reading
        if reading is None:
            # Not said, as while the hub's daemon is down: what is had stays.
            return
        cover = reading.current.cover if reading.current else None
        if cover is None:
            self.cover = None
        elif cover.data is not None:
            self.cover = (cover.id, cover.data)
        elif self.cover is None or self.cover[0] != cover.id:
            # Left out though it isn't had: ask for it again next time.
            self.cover = None

    def _keep_version(self, report: Report) -> None:
        if report.hub_version is None:
            return
        registry = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        device = registry.async_get_device_by_identifier((DOMAIN, entry_id), entry_id)
        if device is not None and device.sw_version != report.hub_version:
            registry.async_update_device(device.id, sw_version=report.hub_version)
