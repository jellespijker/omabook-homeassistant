"""The entities, polling and diagnostics, inside Home Assistant."""

from __future__ import annotations

import json
import logging
from datetime import timedelta

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.omabook import coordinator as coordinator_module
from custom_components.omabook.const import DOMAIN
from custom_components.omabook.diagnostics import async_get_config_entry_diagnostics

from .common import PRIVATE, PUBLIC, set_up
from .fake_hub import COVER_ID, TITLES, FakeHub, report

pytestmark = pytest.mark.usefixtures("ha")


@pytest.fixture
def no_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ask again at once."""
    monkeypatch.setattr(coordinator_module, "MIN_ASK_GAP", 0.0)


def state(hass: HomeAssistant, name: str, domain: str = "sensor") -> str:
    found = hass.states.get(f"{domain}.omabook_hub_{name}")
    assert found is not None, name
    return found.state


def attributes(hass: HomeAssistant, name: str, domain: str = "sensor") -> dict:
    return hass.states.get(f"{domain}.omabook_hub_{name}").attributes


async def refresh(hass: HomeAssistant, entry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_the_entities(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    entry = await set_up(hass, fake_hub)
    for name, expected in {
        "hub_status": "running",
        "hub_version": "0.10.0",
        "report_time": "2026-11-30T19:00:00+00:00",
        "background_work": "running",
        "work_progress": "28.6",
        "books_waiting": "3",
        "recent_failures": "1",
        "last_snapshot": "2026-11-30T02:00:00+00:00",
        "current_book": "Middlemarch",
        "reading_progress": "42.5",
        "last_read": "2026-11-30T18:41:00+00:00",
        "books_being_read": "2",
        "reading_time_today": "25.0",
        "reading_time_this_year": "24.0",
        "reading_streak": "3",
        "longest_reading_streak": "12",
        "books_finished_this_year": "14",
        "reading_goal_progress": "58.3",
    }.items():
        assert state(hass, name) == expected, name
    assert state(hass, "backup_problem", "binary_sensor") == "on"
    assert state(hass, "backups_set_up", "binary_sensor") == "on"
    assert attributes(hass, "backup_problem", "binary_sensor")["warnings"] == [
        {"kind": "disk-absent", "medium": "disk"}
    ]
    assert attributes(hass, "background_work")["title"] == "Dune"
    assert attributes(hass, "recent_failures")["failures"][0]["code"] == "AiTimedOut"
    assert attributes(hass, "reading_goal_progress")["target"] == 24
    assert attributes(hass, "reading_time_today")["date"] == "2026-11-30"
    image = await async_get_image(hass, "image.omabook_hub_current_cover")
    assert image.content_type == "image/jpeg"
    assert image.content.startswith(b"\xff\xd8\xff")
    registry = er.async_get(hass)
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == 21
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device.sw_version == "0.10.0"
    for found in hass.states.async_all():
        shown = json.dumps(dict(found.attributes), default=str) + found.state
        assert "PRIVATE KEY" not in shown and PUBLIC.split()[1] not in shown


async def test_polls_every_five_minutes(
    hass: HomeAssistant, fake_hub: FakeHub, freezer: FrozenDateTimeFactory, no_gap
) -> None:
    await set_up(hass, fake_hub)
    assert len(fake_hub.asked) == 1
    fake_hub.report["reading"]["streak_days"] = 4
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(fake_hub.asked) == 1
    freezer.tick(timedelta(minutes=1, seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(fake_hub.asked) == 2
    assert state(hass, "reading_streak") == "4"


async def test_asks_no_more_often_than_the_hub_wants(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    entry = await set_up(hass, fake_hub)
    for _ in range(15):
        await refresh(hass, entry)
    assert len(fake_hub.asked) == 1
    assert state(hass, "hub_status") == "running"


async def test_a_failure_is_not_retried_at_once(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    fake_hub.mode = "busy"
    entry = await set_up(hass, fake_hub)
    await refresh(hass, entry)
    assert len(fake_hub.asked) == 1
    assert state(hass, "hub_status") == "unavailable"


async def test_the_cover_is_sent_once(
    hass: HomeAssistant, fake_hub: FakeHub, no_gap
) -> None:
    entry = await set_up(hass, fake_hub)
    shown = state(hass, "current_cover", "image")
    assert shown not in ("unknown", "unavailable")
    await refresh(hass, entry)
    assert [said for _, said in fake_hub.asked] == [b"\n", f"{COVER_ID}\n".encode()]
    assert state(hass, "current_cover", "image") == shown
    assert await async_get_image(hass, "image.omabook_hub_current_cover")

    # While the daemon is down the cover is kept, though not shown.
    full = fake_hub.report
    fake_hub.report = {"report": 1, "hub": {"version": "0.10.0", "daemon": "down"}}
    await refresh(hass, entry)
    assert state(hass, "current_cover", "image") == "unavailable"
    fake_hub.report = full
    await refresh(hass, entry)
    assert fake_hub.asked[-1][1] == f"{COVER_ID}\n".encode()

    # Titles opted out: no title, no cover.
    del full["reading"]["current"]["title"], full["reading"]["current"]["cover"]
    await refresh(hass, entry)
    assert state(hass, "current_cover", "image") == "unknown"
    assert state(hass, "current_book") == "unknown"
    assert state(hass, "reading_progress") == "42.5"
    assert entry.runtime_data.cover is None
    await refresh(hass, entry)
    assert fake_hub.asked[-1][1] == b"\n"


async def test_a_daemon_that_is_down(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    fake_hub.report = {
        "report": 1,
        "generated": "2026-11-30T19:00:00Z",
        "hub": {"version": "0.10.0", "daemon": "not-answering"},
    }
    await set_up(hass, fake_hub)
    assert state(hass, "hub_status") == "not-answering"
    assert state(hass, "hub_version") == "0.10.0"
    for name in ("background_work", "recent_failures", "current_book", "last_snapshot"):
        assert state(hass, name) == "unavailable", name
    assert state(hass, "backup_problem", "binary_sensor") == "unavailable"


async def test_nulls_and_later_values(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    answer = report()
    answer["hub"]["daemon"] = "sleeping"
    answer["work"] = {"state": "paused", "waiting": 0}
    answer["backups"] = {"set_up": False, "last_snapshot": None, "warnings": []}
    answer["reading"]["current"] = None
    answer["reading"]["goal"] = None
    fake_hub.report = answer
    await set_up(hass, fake_hub)
    assert state(hass, "hub_status") == "other"
    assert state(hass, "background_work") == "other"
    assert attributes(hass, "background_work")["hub_state"] == "paused"
    for name in (
        "work_progress",
        "last_snapshot",
        "current_book",
        "reading_progress",
        "last_read",
        "reading_goal_progress",
    ):
        assert state(hass, name) == "unknown", name
    assert state(hass, "backup_problem", "binary_sensor") == "off"
    assert state(hass, "backups_set_up", "binary_sensor") == "off"


async def test_a_library_that_is_gone(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    fake_hub.report["reading"] = {"available": False}
    await set_up(hass, fake_hub)
    assert state(hass, "current_book") == "unavailable"
    assert state(hass, "reading_streak") == "unavailable"
    assert state(hass, "current_cover", "image") == "unavailable"
    assert state(hass, "books_waiting") == "3"


async def test_unreachable_and_back(
    hass: HomeAssistant, fake_hub: FakeHub, no_gap
) -> None:
    port = fake_hub.port
    await fake_hub.stop()
    entry = await set_up(hass, fake_hub)
    assert state(hass, "hub_status") == "unavailable"
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    await fake_hub.start(port)
    await refresh(hass, entry)
    assert state(hass, "current_book") == "Middlemarch"
    await fake_hub.stop()
    await refresh(hass, entry)
    for found in hass.states.async_all():
        assert found.state == "unavailable", found.entity_id
    assert entry.runtime_data.problem == "cannot_connect"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_nothing_is_asked_once_trust_is_lost(
    hass: HomeAssistant, fake_hub: FakeHub, no_gap
) -> None:
    entry = await set_up(hass, fake_hub)
    fake_hub.observers = set()
    await refresh(hass, entry)
    assert state(hass, "hub_status") == "unavailable"
    assert len(hass.config_entries.flow.async_progress_by_handler(DOMAIN)) == 1
    offered = len(fake_hub.offered)
    fake_hub.observers = None
    await refresh(hass, entry)
    assert len(fake_hub.offered) == offered and len(fake_hub.asked) == 1


async def test_a_newer_report(
    hass: HomeAssistant, fake_hub: FakeHub, no_gap
) -> None:
    fake_hub.report["report"] = 2
    entry = await set_up(hass, fake_hub)
    assert state(hass, "hub_status") == "unavailable"
    issues = ir.async_get(hass)
    issue_id = f"newer_report_{entry.entry_id}"
    assert issues.async_get_issue(DOMAIN, issue_id)
    fake_hub.report["report"] = 1
    await refresh(hass, entry)
    assert not issues.async_get_issue(DOMAIN, issue_id)
    assert state(hass, "hub_status") == "running"


async def test_diagnostics(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    # What a newer hub might add must not come along.
    fake_hub.report["reading"]["current"]["authors"] = "George Eliot"
    fake_hub.report["work"]["kind"] = "Persuasion"
    fake_hub.report["failures"][0]["code"] = "Could not read Persuasion"
    fake_hub.report["backups"]["warnings"][0]["kind"] = "/home/someone"
    entry = await set_up(hass, fake_hub)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    shown = json.dumps(diagnostics)
    for secret in (
        *TITLES,
        "Persuasion",
        "George Eliot",
        "/home/someone",
        "PRIVATE KEY",
        PRIVATE.splitlines()[2],
        PUBLIC.split()[1],
        fake_hub.fingerprint(),
        "127.0.0.1",
        COVER_ID,
        "/9j/",
        "omabook hub",
    ):
        assert secret not in shown, secret
    assert diagnostics["report"]["reading"]["current"]["has_title"] is True
    assert diagnostics["report"]["reading"]["streak_days"] == 3
    assert diagnostics["report"]["failures"][0]["code"] == "other"


@pytest.mark.parametrize("fault", ["none", "wrong_key", "refused", "malformed"])
async def test_the_log_holds_no_key_and_no_title(
    hass: HomeAssistant,
    fake_hub: FakeHub,
    caplog: pytest.LogCaptureFixture,
    no_gap,
    fault: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    changes = {}
    if fault == "wrong_key":
        changes["host_key"] = "SHA256:" + "A" * 43
    elif fault == "refused":
        fake_hub.observers = set()
    entry = await set_up(hass, fake_hub, **changes)
    if fault == "malformed":
        fake_hub.raw = json.dumps(fake_hub.report).encode()[:-3] + b"\n"
    await refresh(hass, entry)
    # What Home Assistant itself logs of a state change is its own; this is
    # what the integration and its ssh library say.
    said = "\n".join(
        f"{record.getMessage()} {record.exc_text or ''}"
        for record in caplog.records
        if record.name.startswith(("custom_components.omabook", "asyncssh"))
    )
    assert said
    for secret in (*TITLES, "PRIVATE KEY", PRIVATE.splitlines()[2]):
        assert secret not in said, secret
    assert PRIVATE.splitlines()[2] not in caplog.text


async def test_a_goal_next_to_nothing(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    fake_hub.report["reading"]["goal"] = {"kind": "books", "target": 5e-324, "done": 1}
    await set_up(hass, fake_hub)
    assert state(hass, "reading_goal_progress") == "unknown"


async def test_the_version_is_kept_while_the_hub_is_away(
    hass: HomeAssistant, fake_hub: FakeHub, no_gap
) -> None:
    port = fake_hub.port
    entry = await set_up(hass, fake_hub)
    await fake_hub.stop()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device.sw_version == "0.10.0"
    assert state(hass, "hub_status") == "unavailable"
    await fake_hub.start(port)
    await refresh(hass, entry)
    assert state(hass, "hub_status") == "running"
