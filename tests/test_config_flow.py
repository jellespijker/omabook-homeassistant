"""The setup, trusting again, moving and the options, inside Home Assistant."""

from __future__ import annotations

import probatio
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import config_validation as cv
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.omabook import hub
from custom_components.omabook.const import DOMAIN

from .common import data, set_up
from .fake_hub import FakeHub

pytestmark = pytest.mark.usefixtures("ha")
OTHER = "SHA256:" + "A" * 43


def address(fake: FakeHub, **changes) -> dict:
    return {"host": "127.0.0.1", "port": fake.port, "username": "omabook"} | changes


async def to_key_step(hass: HomeAssistant, fake: FakeHub) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], address(fake)
    )
    assert result["step_id"] == "key" and not result["errors"]
    return result


async def submit(hass: HomeAssistant, result: dict, values: dict) -> dict:
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    await hass.async_block_till_done()
    return result


async def test_setting_up(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    fake_hub.observers = set()
    result = await to_key_step(hass, fake_hub)
    public = result["description_placeholders"]["public_key"]
    assert public.startswith("ssh-ed25519 ")
    # Only the public half is shown.
    assert "PRIVATE" not in str(result)
    # Logged in as no one yet.
    assert fake_hub.logins == []
    pasted = f"  ssh-ed25519 {fake_hub.fingerprint()}"

    # Not added to the hub yet: the same key stays for the next try.
    result = await submit(hass, result, {"fingerprint": pasted})
    assert result["errors"] == {"base": "key_refused"}
    assert result["description_placeholders"]["public_key"] == public

    fake_hub.observers = {public}
    result = await submit(hass, result, {"fingerprint": pasted})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.title == "Omabook hub (127.0.0.1)"
    assert entry.unique_id == fake_hub.fingerprint()
    assert entry.data["host_key"] == fake_hub.fingerprint()
    assert entry.data["host_key_type"] == "ed25519"
    assert entry.data["public_key"] == public
    assert hub.fingerprint(public) != entry.data["host_key"]
    assert hass.states.get("sensor.omabook_hub_current_book").state == "Middlemarch"


@pytest.mark.parametrize(
    ("pasted", "error"),
    [
        ("", {"fingerprint": "invalid_fingerprint"}),
        ("yes", {"fingerprint": "invalid_fingerprint"}),
        (OTHER, {"base": "host_key_mismatch"}),
    ],
)
async def test_a_fingerprint_that_wont_do(
    hass: HomeAssistant, fake_hub: FakeHub, pasted: str, error: dict
) -> None:
    result = await to_key_step(hass, fake_hub)
    result = await submit(hass, result, {"fingerprint": pasted})
    assert result["errors"] == error
    assert fake_hub.offered == [] and not hass.config_entries.async_entries(DOMAIN)


async def test_the_observers_own_fingerprint(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    result = await to_key_step(hass, fake_hub)
    own = hub.fingerprint(result["description_placeholders"]["public_key"])
    result = await submit(hass, result, {"fingerprint": f"Its key: {own}"})
    assert result["errors"] == {"fingerprint": "own_fingerprint"}
    # Along with the host's, as the whole of what the command printed, it is fine.
    printed = f"Its key: {own}\n  ssh-ed25519 {fake_hub.fingerprint()}"
    result = await submit(hass, result, {"fingerprint": printed})
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("code", "error"),
    [
        ("busy", "busy"),
        ("too-often", "too_often"),
        ("not-an-observer", "not_an_observer"),
        ("only-report", "only_report"),
        ("bad-input", "bad_input"),
        ("unavailable", "unavailable"),
        ("later-code", "refused"),
    ],
)
async def test_a_hub_that_refuses(
    hass: HomeAssistant, fake_hub: FakeHub, code: str, error: str
) -> None:
    fake_hub.raw = f'{{"report":1,"error":{{"code":"{code}"}}}}\n'.encode()
    result = await to_key_step(hass, fake_hub)
    result = await submit(hass, result, {"fingerprint": fake_hub.fingerprint()})
    assert result["errors"] == {"base": error}


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        (b"hello\n", "bad_answer"),
        (b'{"report":2,"hub":{"daemon":"running"}}\n', "newer_report"),
    ],
)
async def test_an_answer_that_wont_do(
    hass: HomeAssistant, fake_hub: FakeHub, raw: bytes, error: str
) -> None:
    fake_hub.raw = raw
    result = await to_key_step(hass, fake_hub)
    result = await submit(hass, result, {"fingerprint": fake_hub.fingerprint()})
    assert result["errors"] == {"base": error}


async def test_no_server_and_a_bad_address(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    for host in ("", "user@example.org", "ssh://example.org", "two words"):
        result = await submit(hass, result, address(fake_hub, host=host))
        assert result["errors"] == {"host": "invalid_host"}
    result = await submit(hass, result, address(fake_hub, username=" "))
    assert result["errors"] == {"username": "invalid_username"}
    with pytest.raises(InvalidData):
        await submit(hass, result, address(fake_hub, port=70000))
    await fake_hub.stop()
    result = await submit(hass, result, address(fake_hub))
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_one_reader_for_each_hub(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    await set_up(hass, fake_hub)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await submit(hass, result, address(fake_hub))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_one_reader_by_whatever_address(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    """Set up under another name, the host key still says it is the same hub."""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=fake_hub.fingerprint(),
        data=data(fake_hub) | {"host": "hub.example.org"},
    ).add_to_hass(hass)
    result = await to_key_step(hass, fake_hub)
    result = await submit(hass, result, {"fingerprint": fake_hub.fingerprint()})
    assert result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


def reauth_flows(hass: HomeAssistant) -> list:
    return [
        flow
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flow["context"]["source"] == "reauth"
    ]


async def test_a_changed_host_key(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    entry = await set_up(hass, fake_hub, host_key=OTHER)
    # Fails closed: nothing offered, nothing shown, and a person is asked.
    assert fake_hub.offered == [] and fake_hub.asked == []
    assert hass.states.get("sensor.omabook_hub_hub_status").state == "unavailable"
    [flow] = reauth_flows(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"])
    assert result["errors"] == {"base": "host_key_changed"}
    assert result["description_placeholders"]["host_key"] == OTHER

    # Submitting nothing keeps the pin, which still doesn't match.
    result = await submit(hass, result, {})
    assert result["errors"] == {"base": "host_key_mismatch"}
    assert entry.data["host_key"] == OTHER and fake_hub.offered == []

    result = await submit(hass, result, {"fingerprint": fake_hub.fingerprint()})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data["host_key"] == entry.unique_id == fake_hub.fingerprint()
    assert hass.states.get("sensor.omabook_hub_hub_status").state == "running"


@pytest.mark.parametrize("how", ["key_refused", "not_an_observer"])
async def test_an_observer_that_was_removed(
    hass: HomeAssistant, fake_hub: FakeHub, how: str
) -> None:
    if how == "key_refused":
        fake_hub.observers = set()
    else:
        fake_hub.raw = b'{"report":1,"error":{"code":"not-an-observer"}}\n'
    entry = await set_up(hass, fake_hub)
    [flow] = reauth_flows(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"])
    assert result["errors"] == {"base": how}
    assert result["description_placeholders"]["public_key"] == entry.data["public_key"]
    fake_hub.observers, fake_hub.raw = None, None
    result = await submit(hass, result, {})
    assert result["reason"] == "reauth_successful"
    assert hass.states.get("sensor.omabook_hub_hub_status").state == "running"


async def test_a_moved_hub(hass: HomeAssistant, make_hub) -> None:
    old = await make_hub()
    entry = await set_up(hass, old)
    new = await make_hub()
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    # Another host key at the new address is refused unless confirmed.
    result = await submit(hass, result, address(new))
    assert result["errors"] == {"base": "host_key_mismatch"}
    assert new.offered == [] and entry.data["port"] == old.port
    result = await submit(
        hass, result, address(new) | {"fingerprint": new.fingerprint()}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["port"] == new.port
    assert entry.unique_id == new.fingerprint()
    assert new.asked


async def test_moving_onto_another_entrys_hub(
    hass: HomeAssistant, make_hub
) -> None:
    one, two = await make_hub(), await make_hub()
    entry = await set_up(hass, one)
    await set_up(hass, two)
    result = await entry.start_reconfigure_flow(hass)
    result = await submit(
        hass, result, address(two) | {"fingerprint": two.fingerprint()}
    )
    assert result["reason"] == "already_configured"
    assert entry.data["port"] == one.port


async def test_the_poll_interval(hass: HomeAssistant, fake_hub: FakeHub) -> None:
    entry = await set_up(hass, fake_hub)
    assert entry.runtime_data.update_interval.total_seconds() == 300
    result = await hass.config_entries.options.async_init(entry.entry_id)
    for wrong in (0, 61):
        with pytest.raises(InvalidData):
            await hass.config_entries.options.async_configure(
                result["flow_id"], {"scan_interval": wrong}
            )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": 1}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.runtime_data.update_interval.total_seconds() == 60


async def test_moving_while_asked_to_trust_again(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    fake_hub.observers = set()
    entry = await set_up(hass, fake_hub)
    assert reauth_flows(hass)
    fake_hub.observers = None
    result = await entry.start_reconfigure_flow(hass)
    result = await submit(hass, result, address(fake_hub))
    assert result["reason"] == "reconfigure_successful"
    assert hass.states.get("sensor.omabook_hub_hub_status").state == "running"


async def test_every_form_can_be_shown(
    hass: HomeAssistant, fake_hub: FakeHub
) -> None:
    """As Home Assistant's frontend gets them."""

    def show(result: dict) -> None:
        assert probatio.to_field_list(
            result["data_schema"], custom_serializer=cv.custom_serializer
        )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    show(result)
    show(await submit(hass, result, address(fake_hub)))
    entry = await set_up(hass, fake_hub)
    show(await entry.start_reauth_flow(hass))
    show(await entry.start_reconfigure_flow(hass))
    show(await hass.config_entries.options.async_init(entry.entry_id))
