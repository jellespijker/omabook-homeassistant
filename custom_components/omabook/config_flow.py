"""Setting up a hub, trusting it again, moving it, and how often it is asked."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from . import hub
from .const import (
    CONF_FINGERPRINT,
    CONF_HOST_KEY,
    CONF_HOST_KEY_TYPE,
    CONF_PRIVATE_KEY,
    CONF_PUBLIC_KEY,
    CONF_SCAN_INTERVAL,
    CONF_USERNAME,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_USERNAME,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .report import BadAnswer, NewerReport, Refused

# The hub's refusal codes that have words of their own.
_REFUSALS = {
    "bad-input": "bad_input",
    "busy": "busy",
    "not-an-observer": "not_an_observer",
    "only-report": "only_report",
    "too-often": "too_often",
    "unavailable": "unavailable",
}

_FINGERPRINT_FIELD = TextSelector(TextSelectorConfig(multiline=True))
_PORT = vol.All(
    NumberSelector(
        NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)
    ),
    vol.Coerce(int),
)


def _address_schema(defaults: Mapping[str, Any]) -> dict[vol.Marker, Any]:
    return {
        vol.Required(
            CONF_HOST, description={"suggested_value": defaults.get(CONF_HOST)}
        ): str,
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _PORT,
        vol.Required(
            CONF_USERNAME, default=defaults.get(CONF_USERNAME, DEFAULT_USERNAME)
        ): str,
    }


def _address(user_input: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The address as typed, tidied, and what is wrong with it."""
    host = user_input[CONF_HOST].strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    username = user_input[CONF_USERNAME].strip()
    errors: dict[str, str] = {}
    if not host or any(c.isspace() or c in "/@[]" for c in host):
        errors[CONF_HOST] = "invalid_host"
    if not username or any(c.isspace() for c in username):
        errors[CONF_USERNAME] = "invalid_username"
    return (
        {CONF_HOST: host, CONF_PORT: user_input[CONF_PORT], CONF_USERNAME: username},
        errors,
    )


async def _try(
    data: Mapping[str, Any], pasted: str
) -> tuple[hub.Answer | None, dict[str, str]]:
    """Ask the hub once: with the pasted fingerprints, else the pinned one."""
    address = hub.Address(data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME])
    expected: set[str] = set()
    if pasted:
        expected = hub.fingerprints_in(pasted)
        if not expected:
            return None, {CONF_FINGERPRINT: "invalid_fingerprint"}
        # `observer add` also prints the observer's own, which is no host's.
        expected.discard(hub.fingerprint(data[CONF_PUBLIC_KEY]))
        if not expected:
            return None, {CONF_FINGERPRINT: "own_fingerprint"}
    try:
        if expected:
            answer = await hub.pin_and_ask(address, data[CONF_PRIVATE_KEY], expected)
        else:
            answer = await hub.ask(
                address,
                data[CONF_PRIVATE_KEY],
                data[CONF_HOST_KEY],
                data[CONF_HOST_KEY_TYPE],
            )
    except hub.HostKeyMismatch:
        return None, {"base": "host_key_mismatch"}
    except hub.KeyRefused:
        return None, {"base": "key_refused"}
    except hub.HubError:
        return None, {"base": "cannot_connect"}
    except Refused as err:
        return None, {"base": _REFUSALS.get(err.code, "refused")}
    except NewerReport:
        return None, {"base": "newer_report"}
    except BadAnswer:
        return None, {"base": "bad_answer"}
    return answer, {}


def _pin(answer: hub.Answer) -> dict[str, str]:
    return {CONF_HOST_KEY: answer.host_key, CONF_HOST_KEY_TYPE: answer.host_key_type}


class OmabookConfigFlow(ConfigFlow, domain=DOMAIN):
    """The hub's address, then this side's key and the hub's."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._reason: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OmabookOptionsFlow:
        return OmabookOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            address, errors = _address(user_input)
            if not errors:
                self._async_abort_entries_match(
                    {
                        CONF_HOST: address[CONF_HOST],
                        CONF_PORT: address[CONF_PORT],
                    }
                )
                # Found out now: a wrong address found after the key was added
                # to the hub would cost that key.
                try:
                    await hub.check_server(address[CONF_HOST], address[CONF_PORT])
                except hub.CannotConnect:
                    errors["base"] = "cannot_connect"
                else:
                    private, public = hub.new_key()
                    self._data = {
                        **address,
                        CONF_PRIVATE_KEY: private,
                        CONF_PUBLIC_KEY: public,
                    }
                    return await self.async_step_key()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(_address_schema(user_input or {})),
            errors=errors,
        )

    async def async_step_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            pasted = user_input.get(CONF_FINGERPRINT, "").strip()
            if not pasted:
                errors[CONF_FINGERPRINT] = "invalid_fingerprint"
            else:
                answer, errors = await _try(self._data, pasted)
                if answer is not None:
                    # One reader for each hub, by whatever address.
                    await self.async_set_unique_id(answer.host_key)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"Omabook hub ({self._data[CONF_HOST]})",
                        data={**self._data, **_pin(answer)},
                    )
        return self.async_show_form(
            step_id="key",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_FINGERPRINT): _FINGERPRINT_FIELD}),
                user_input,
            ),
            description_placeholders={"public_key": self._data[CONF_PUBLIC_KEY]},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        self._reason = entry_data.get("reason")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is None:
            # Why trust was lost, where the one asking said.
            if self._reason == "host_key":
                errors["base"] = "host_key_changed"
            elif self._reason in ("key_refused", "not_an_observer"):
                errors["base"] = self._reason
        else:
            pasted = user_input.get(CONF_FINGERPRINT, "").strip()
            answer, errors = await _try(entry.data, pasted)
            if answer is not None:
                return await self._update(entry, _pin(answer))
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_FINGERPRINT): _FINGERPRINT_FIELD}),
                user_input,
            ),
            description_placeholders={
                "public_key": entry.data[CONF_PUBLIC_KEY],
                "host": entry.data[CONF_HOST],
                "host_key": entry.data[CONF_HOST_KEY],
            },
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            address, errors = _address(user_input)
            if not errors:
                pasted = user_input.get(CONF_FINGERPRINT, "").strip()
                answer, errors = await _try({**entry.data, **address}, pasted)
                if answer is not None:
                    return await self._update(entry, {**address, **_pin(answer)})
        schema = _address_schema(entry.data)
        schema[vol.Optional(CONF_FINGERPRINT)] = _FINGERPRINT_FIELD
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), user_input or entry.data
            ),
            description_placeholders={
                "public_key": entry.data[CONF_PUBLIC_KEY],
                "host_key": entry.data[CONF_HOST_KEY],
            },
            errors=errors,
        )

    async def _update(
        self, entry: ConfigEntry, updates: dict[str, Any]
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(updates[CONF_HOST_KEY])
        if any(
            other.entry_id != entry.entry_id and other.unique_id == self.unique_id
            for other in self._async_current_entries()
        ):
            return self.async_abort(reason="already_configured")
        title = entry.title
        if CONF_HOST in updates and title == f"Omabook hub ({entry.data[CONF_HOST]})":
            title = f"Omabook hub ({updates[CONF_HOST]})"
        return self.async_update_reload_and_abort(
            entry, unique_id=self.unique_id, title=title, data_updates=updates
        )


class OmabookOptionsFlow(OptionsFlowWithReload):
    """How often the hub is asked."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        NumberSelector(
                            NumberSelectorConfig(
                                min=MIN_SCAN_INTERVAL,
                                max=MAX_SCAN_INTERVAL,
                                step=1,
                                unit_of_measurement="min",
                                mode=NumberSelectorMode.BOX,
                            )
                        ),
                        vol.Coerce(int),
                    )
                }
            ),
        )
