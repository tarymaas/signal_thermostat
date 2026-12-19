"""Explicit hardware-control enablement."""

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ENABLED, DOMAIN
from .entity import ThermostatEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([
        ControlEnabledSwitch(hass.data[DOMAIN][entry.entry_id], "control_enabled", "Hardware control")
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
