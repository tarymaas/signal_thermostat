"""Editable preset temperatures and demand filtering."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_AVERAGE_SAMPLES, CONF_SAMPLE_SECONDS, DOMAIN, MAX_SAMPLE_SECONDS, PRESET_IDS
from .controller import ThermostatController
from .entity import ThermostatEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        *[PresetTemperature(controller, preset_id) for preset_id in PRESET_IDS],
        AverageSamplesNumber(controller, CONF_AVERAGE_SAMPLES, "Moving average sample count"),
        SampleSecondsNumber(controller, CONF_SAMPLE_SECONDS, "Sample time"),
    ])


class AverageSamplesNumber(ThermostatEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:chart-bell-curve"

    @property
    def native_value(self) -> int:
        return self.controller.settings.average_samples

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.async_set_option(CONF_AVERAGE_SAMPLES, value)


class SampleSecondsNumber(ThermostatEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 1
    _attr_native_max_value = MAX_SAMPLE_SECONDS
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "s"
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:timer-outline"

    @property
    def native_value(self) -> int:
        return self.controller.settings.sample_seconds

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.async_set_option(CONF_SAMPLE_SECONDS, value)


class PresetTemperature(ThermostatEntity, NumberEntity):
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:thermometer"

    def __init__(self, controller: ThermostatController, preset_id: str) -> None:
        super().__init__(controller, f"{preset_id}_temperature", f"{preset_id} temperature")
        self.preset_id = preset_id

    @property
    def name(self) -> str:
        preset = next(preset for preset in self.controller.settings.presets if preset.id == self.preset_id)
        return f"{preset.name} temperature"

    @property
    def native_value(self) -> float:
        return next(
            preset.temperature for preset in self.controller.settings.presets
            if preset.id == self.preset_id
        )

    @property
    def native_unit_of_measurement(self) -> str:
        return self.controller.settings.unit

    @property
    def native_min_value(self) -> float:
        return 5 if self.controller.settings.unit == "\u00b0C" else 41

    @property
    def native_max_value(self) -> float:
        return 35 if self.controller.settings.unit == "\u00b0C" else 95

    async def async_set_native_value(self, value: float) -> None:
        await self.controller.async_set_option(f"{self.preset_id}_temperature", value)
