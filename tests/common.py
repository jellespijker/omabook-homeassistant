"""A hub set up in a test Home Assistant."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.omabook import hub
from custom_components.omabook.const import DOMAIN

from .fake_hub import FakeHub

PRIVATE, PUBLIC = hub.new_key()


def data(fake: FakeHub) -> dict:
    return {
        "host": "127.0.0.1",
        "port": fake.port,
        "username": "omabook",
        "private_key": PRIVATE,
        "public_key": PUBLIC,
        "host_key": fake.fingerprint(),
        "host_key_type": "ed25519",
    }


async def set_up(
    hass: HomeAssistant, fake: FakeHub, options: dict | None = None, **changes
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Omabook hub (127.0.0.1)",
        unique_id=fake.fingerprint(),
        data=data(fake) | changes,
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
