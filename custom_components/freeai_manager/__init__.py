"""The FreeAI Manager Home Assistant integration."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import FreeAIManagerClient, FreeAIManagerError
from .const import CONF_API_KEY, CONF_BASE_URL, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN, PLATFORMS
from .coordinator import FreeAIManagerCoordinator

SERVICE_ANALYZE_CAMERA = "analyze_camera"
ANALYZE_CAMERA_SCHEMA = vol.Schema(
    {
        vol.Required("camera_entity"): str,
        vol.Optional("source_type", default="ha_camera"): vol.In(["ha_camera", "frigate"]),
        vol.Optional("prompt", default=""): str,
        vol.Optional("pool_slug", default="auto:vision"): str,
        vol.Optional("min_severity", default="medium"): vol.In(["low", "medium", "high"]),
        vol.Optional("alert_channel_ids", default=[]): [int],
        vol.Optional("force_alert", default=False): bool,
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up FreeAI Manager from a config entry."""
    session = async_get_clientsession(hass)
    client = FreeAIManagerClient(
        session=session,
        base_url=entry.data[CONF_BASE_URL],
        api_key=entry.data.get(CONF_API_KEY, ""),
    )
    scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    coordinator = FreeAIManagerCoordinator(hass, client, scan_interval)
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    if not hass.services.has_service(DOMAIN, SERVICE_ANALYZE_CAMERA):
        async def _handle_analyze_camera(call: ServiceCall) -> ServiceResponse:
            coords = list((hass.data.get(DOMAIN) or {}).values())
            if not coords:
                raise HomeAssistantError("FreeAI Manager is not configured")
            coord: FreeAIManagerCoordinator = coords[0]
            try:
                return await coord.client.async_analyze_camera(
                    {
                        "source_type": call.data["source_type"],
                        "camera_ref": call.data["camera_entity"],
                        "prompt": call.data["prompt"],
                        "pool_slug": call.data["pool_slug"],
                        "min_severity": call.data["min_severity"],
                        "alert_channel_ids": call.data["alert_channel_ids"],
                        "force_alert": call.data["force_alert"],
                    }
                )
            except FreeAIManagerError as err:
                raise HomeAssistantError(str(err)) from err

        hass.services.async_register(
            DOMAIN,
            SERVICE_ANALYZE_CAMERA,
            _handle_analyze_camera,
            schema=ANALYZE_CAMERA_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and DOMAIN in hass.data:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN] and hass.services.has_service(DOMAIN, SERVICE_ANALYZE_CAMERA):
            hass.services.async_remove(DOMAIN, SERVICE_ANALYZE_CAMERA)
    return unloaded
