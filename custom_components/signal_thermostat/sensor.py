"""Active preset, target temperature and control diagnostics."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ThermostatEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ActivePresetSensor(controller, "active_preset_sensor", "Active preset"),
        TargetTemperatureSensor(controller, "target_temperature", "Target temperature"),
        ControlStatusSensor(controller, "control_status", "Control status"),
    ])


class ActivePresetSensor(ThermostatEntity, SensorEntity):
    @property
    def native_value(self) -> str:
        return self.controller.settings.active.name


class TargetTemperatureSensor(ThermostatEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TEMPERATURE

    @property
    def native_value(self) -> float:
        return self.controller.settings.active.temperature

    @property
    def native_unit_of_measurement(self) -> str:
        return self.controller.settings.unit


class ControlStatusSensor(ThermostatEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str:
        return self.controller.status

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "error": self.controller.error,
            "demand_percent": self.controller.demand_percent,
            "furnace_entity": self.controller.settings.furnace,
        }
