"""Active preset, target temperature and control diagnostics."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ThermostatEntity
from .models import ControlError, finite_number


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        ActivePresetSensor(controller, "active_preset_sensor", "Active preset"),
        TargetTemperatureSensor(controller, "target_temperature", "Target temperature"),
        ControlStatusSensor(controller, "control_status", "Control status"),
        InputDemandSensor(controller, "input_demand", "Input demand"),
        CalculatedValveSensor(controller, "calculated_valve", "Calculated valve demand"),
        ValveThresholdSensor(controller, "valve_threshold", "Valve position threshold"),
        DesiredFurnaceSensor(controller, "desired_furnace", "Desired furnace state"),
        ObservedValveSensor(controller, "observed_valve", "Observed valve opening"),
        ObservedFurnaceSensor(controller, "observed_furnace", "Observed furnace state"),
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
            "waiting_reason": self.controller.waiting_reason,
            "demand_percent": self.controller.demand_percent,
            "furnace_entity": self.controller.settings.furnace,
        }


class DiagnosticSensor(ThermostatEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def _state(self, entity_id: str) -> str | None:
        state = self.controller.hass.states.get(entity_id)
        return state.state if state is not None else None

    def _number(self, entity_id: str) -> float | None:
        try:
            return finite_number(self._state(entity_id), "Entity state")
        except ControlError:
            return None

    def _demand(self) -> float | None:
        return self.controller.filtered_demand


class InputDemandSensor(DiagnosticSensor):
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float | None:
        return self.controller.input_demand


class CalculatedValveSensor(DiagnosticSensor):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float | None:
        return self._demand()


class ValveThresholdSensor(DiagnosticSensor):
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def native_value(self) -> float:
        return self.controller.settings.threshold


class DesiredFurnaceSensor(DiagnosticSensor):
    @property
    def native_value(self) -> str | None:
        desired = self.controller.desired_furnace_on
        if desired is None:
            return None
        return "on" if desired else "off"


class ObservedValveSensor(DiagnosticSensor):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float | None:
        return self._number(self.controller.settings.trv)


class ObservedFurnaceSensor(DiagnosticSensor):
    @property
    def native_value(self) -> str | None:
        value = self._state(self.controller.settings.furnace)
        return value if value in ("on", "off") else None
