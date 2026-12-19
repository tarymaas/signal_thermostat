"""Active preset selection."""

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_ACTIVE, DOMAIN
from .entity import ThermostatEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PresetSelect(hass.data[DOMAIN][entry.entry_id], "active_preset", "Preset")])


class PresetSelect(ThermostatEntity, SelectEntity):
    _attr_icon = "mdi:thermostat"

    @property
    def options(self) -> list[str]:
        return [preset.name for preset in self.controller.settings.presets]

    @property
    def current_option(self) -> str:
        return self.controller.settings.active.name

    async def async_select_option(self, option: str) -> None:
        preset = next(
            (preset for preset in self.controller.settings.presets if preset.name == option),
            None,
        )
        if preset is None:
            raise HomeAssistantError(f"Unknown preset: {option}")
        await self.controller.async_set_option(CONF_ACTIVE, preset.id)
