"""Diagnostic sensors for FreeAI Manager."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FreeAIManagerCoordinator


@dataclass(frozen=True, kw_only=True)
class FreeAISensorDescription(SensorEntityDescription):
    value_fn: Callable[[dict], int | float | None]


SENSORS: tuple[FreeAISensorDescription, ...] = (
    FreeAISensorDescription(
        key="active_keys",
        name="Active Keys",
        icon="mdi:key-chain",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda m: m.get("active_keys", 0),
    ),
    FreeAISensorDescription(
        key="healthy_keys",
        name="Healthy Keys",
        icon="mdi:check-circle-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda m: m.get("healthy_keys", 0),
    ),
    FreeAISensorDescription(
        key="cooldown_keys",
        name="Cooldown Keys",
        icon="mdi:timer-sand",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda m: m.get("cooldown_keys", 0),
    ),
    FreeAISensorDescription(
        key="requests_24h",
        name="Requests (24h)",
        icon="mdi:counter",
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda m: m.get("requests_24h", 0),
    ),
    FreeAISensorDescription(
        key="avg_latency_ms",
        name="Average Latency",
        icon="mdi:speedometer",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda m: m.get("avg_latency_ms", 0.0),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up FreeAI Manager diagnostic sensors."""
    coordinator: FreeAIManagerCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([FreeAIManagerSensor(coordinator, entry, desc) for desc in SENSORS])


class FreeAIManagerSensor(CoordinatorEntity[FreeAIManagerCoordinator], SensorEntity):
    """Sensor reflecting a live metric from FreeAI Manager."""

    entity_description: FreeAISensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FreeAIManagerCoordinator,
        entry: ConfigEntry,
        description: FreeAISensorDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"

    @property
    def native_value(self) -> int | float | None:
        metrics = (self.coordinator.data or {}).get("metrics") or {}
        return self.entity_description.value_fn(metrics)
