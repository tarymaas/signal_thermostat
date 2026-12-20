"""Hardware-control enablement and valve-actuation configuration."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENABLED, CONF_REDUCE_VALVE_ACTUATION, DOMAIN
from .entity import ThermostatEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ControlEnabledSwitch(controller, "control_enabled", "Hardware control"),
        ReduceValveActuationSwitch(
            controller, CONF_REDUCE_VALVE_ACTUATION, "Reduce valve actuation"
        ),
    ])


class ControlEnabledSwitch(ThermostatEntity, SwitchEntity):
    _attr_icon = "mdi:radiator"

    @property
    def is_on(self) -> bool:
        return self.controller.settings.enabled

    async def async_turn_on(self, **kwargs) -> None:
        await self.controller.async_set_option(CONF_ENABLED, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.controller.async_set_option(CONF_ENABLED, False)


class ReduceValveActuationSwitch(ThermostatEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:valve"

    @property
    def is_on(self) -> bool:
        return self.controller.settings.reduce_valve_actuation

    async def async_turn_on(self, **kwargs) -> None:
        await self.controller.async_set_option(CONF_REDUCE_VALVE_ACTUATION, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.controller.async_set_option(CONF_REDUCE_VALVE_ACTUATION, False)
