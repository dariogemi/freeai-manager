"""Config and options flow for FreeAI Manager."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import FreeAIManagerClient, FreeAIManagerError
from .const import (
    CONF_API_KEY,
    CONF_BASE_URL,
    CONF_LLM_HASS_API,
    CONF_SCAN_INTERVAL,
    DEFAULT_CANDIDATE_URLS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)


class FreeAIManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for FreeAI Manager."""

    VERSION = 1

    async def _async_discover_default_url(self) -> str:
        session = async_get_clientsession(self.hass)
        for url in DEFAULT_CANDIDATE_URLS:
            client = FreeAIManagerClient(session, url)
            try:
                res = await client.async_health(timeout=1.5)
                if res.get("status") == "ok":
                    return url
            except FreeAIManagerError:
                continue
        return DEFAULT_CANDIDATE_URLS[0]

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        errors: dict[str, str] = {}
        default_url = DEFAULT_CANDIDATE_URLS[0]

        if user_input is None:
            default_url = await self._async_discover_default_url()
        else:
            base_url = str(user_input[CONF_BASE_URL]).strip().rstrip("/")
            api_key = str(user_input.get(CONF_API_KEY, "")).strip()
            session = async_get_clientsession(self.hass)
            client = FreeAIManagerClient(session, base_url, api_key)
            try:
                boot = await client.async_bootstrap()
                if boot.get("status") != "ok":
                    errors["base"] = "cannot_connect"
            except FreeAIManagerError:
                errors["base"] = "cannot_connect"

            if not errors:
                await self.async_set_unique_id(base_url)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="FreeAI Manager",
                    data={CONF_BASE_URL: base_url, CONF_API_KEY: api_key},
                    options={
                        CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                        CONF_LLM_HASS_API: llm.LLM_API_ASSIST,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_BASE_URL, default=default_url): str,
                vol.Optional(CONF_API_KEY, default=""): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return FreeAIManagerOptionsFlow(config_entry)


class FreeAIManagerOptionsFlow(config_entries.OptionsFlow):
    """Options flow for FreeAI Manager."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        apis = {api.id: api.name for api in llm.async_get_apis(self.hass)}
        apis[""] = "None (chat only)"

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=int(self._entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                ): vol.All(vol.Coerce(int), vol.Range(min=15, max=3600)),
                vol.Optional(
                    CONF_LLM_HASS_API,
                    default=self._entry.options.get(CONF_LLM_HASS_API, llm.LLM_API_ASSIST),
                ): vol.In(apis),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
