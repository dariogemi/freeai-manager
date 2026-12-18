"""DataUpdateCoordinator for FreeAI Manager."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import FreeAIManagerClient, FreeAIManagerError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class FreeAIManagerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls /api/ha/bootstrap from the FreeAI Manager add-on."""

    def __init__(self, hass: HomeAssistant, client: FreeAIManagerClient, scan_interval_sec: int) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=max(15, scan_interval_sec)),
        )
        self.client = client

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.client.async_bootstrap()
        except FreeAIManagerError as err:
            raise UpdateFailed(str(err)) from err
