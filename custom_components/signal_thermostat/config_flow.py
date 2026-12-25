"""Native configuration and options forms."""

from typing import Any

import probatio

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_ACTIVE,
    CONF_AVERAGE_SAMPLES,
    CONF_ENABLED,
    CONF_FURNACE,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_REDUCE_VALVE_ACTUATION,
    CONF_SCALE,
    CONF_SAMPLE_SECONDS,
    CONF_SIGNAL,
    CONF_THRESHOLD,
    CONF_TRV,
    CONF_UNIT,
    DEFAULT_PRESETS,
    DEFAULT_SAMPLE_SECONDS,
    MAX_SAMPLE_SECONDS,
    DOMAIN,
    PRESET_IDS,
)
from .models import ControlError, Settings, SettingsError, finite_number


def _defaults(unit: str) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name": "Signal thermostat",
        CONF_SCALE: True,
        CONF_THRESHOLD: 10,
        CONF_AVERAGE_SAMPLES: 1,
        CONF_SAMPLE_SECONDS: DEFAULT_SAMPLE_SECONDS,
        CONF_REDUCE_VALVE_ACTUATION: False,
        CONF_MIN_ON: 10,
        CONF_MIN_OFF: 10,
        CONF_ENABLED: False,
        CONF_ACTIVE: PRESET_IDS[0],
        CONF_UNIT: unit,
    }
    for preset_id, (name, temperature) in zip(PRESET_IDS, DEFAULT_PRESETS, strict=True):
        values[f"{preset_id}_name"] = name
        values[f"{preset_id}_temperature"] = round(
            TemperatureConverter.convert(temperature, "\u00b0C", unit), 1
        )
    return values


def _schema(values: dict[str, Any], unit: str, *, include_name: bool) -> probatio.Schema:
    fields: dict[Any, Any] = {}

    def field(key: str, control: Any) -> None:
        required = (
            probatio.Required(key, default=values[key])
            if key in values else probatio.Required(key)
        )
        fields[required] = control

    if include_name:
        field("name", selector.TextSelector())
    for key, domains in (
        (CONF_SIGNAL, ["sensor", "input_number", "number"]),
        (CONF_TRV, ["number"]),
        (CONF_FURNACE, ["switch"]),
    ):
        field(key, selector.EntitySelector({"domain": domains}))
    field(CONF_SCALE, selector.BooleanSelector())
    field(
        CONF_THRESHOLD,
        selector.NumberSelector({"min": 0, "max": 100, "step": 1, "mode": "box", "unit_of_measurement": "%"}),
    )
    field(CONF_AVERAGE_SAMPLES, selector.NumberSelector(
        {"min": 1, "max": 100, "step": 1, "mode": "box"}
    ))
    field(CONF_SAMPLE_SECONDS, selector.NumberSelector(
        {"min": 1, "max": MAX_SAMPLE_SECONDS, "step": 1, "mode": "box", "unit_of_measurement": "s"}
    ))
    field(CONF_REDUCE_VALVE_ACTUATION, selector.BooleanSelector())
    for key in (CONF_MIN_ON, CONF_MIN_OFF):
        field(key, selector.NumberSelector(
            {"min": 0, "max": 1440, "step": 1, "mode": "box", "unit_of_measurement": "min"}
        ))
    for preset_id in PRESET_IDS:
        field(f"{preset_id}_name", selector.TextSelector())
        field(f"{preset_id}_temperature", selector.NumberSelector({
            "min": 5 if unit == "\u00b0C" else 41,
            "max": 35 if unit == "\u00b0C" else 95,
            "step": 0.1, "mode": "box", "unit_of_measurement": unit,
        }))
    field(CONF_ACTIVE, selector.SelectSelector({
        "options": [
            {"value": preset_id, "label": f"Preset {index}: {values[f'{preset_id}_name']}"}
            for index, preset_id in enumerate(PRESET_IDS, start=1)
        ],
        "mode": "dropdown",
    }))
    field(CONF_ENABLED, selector.BooleanSelector())
    return probatio.Schema(fields)


def _validate(
    hass: HomeAssistant, values: dict[str, Any], entry_id: str | None = None
) -> dict[str, Any]:
    settings = Settings.from_mapping(values)
    for key in (CONF_SIGNAL, CONF_TRV, CONF_FURNACE):
        if hass.states.get(values[key]) is None:
            raise SettingsError(key, "entity_not_found")
    trv = hass.states.get(settings.trv)
    if trv is None:
        raise SettingsError(CONF_TRV, "entity_not_found")
    try:
        minimum = finite_number(trv.attributes.get("min"), "TRV minimum")
        maximum = finite_number(trv.attributes.get("max"), "TRV maximum")
    except ControlError as err:
        raise SettingsError(CONF_TRV, "invalid_trv_range") from err
    if minimum > 0 or maximum < 100:
        raise SettingsError(CONF_TRV, "invalid_trv_range")
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id == entry_id:
            continue
        other = {**entry.data, **entry.options}
        for key in (CONF_TRV, CONF_FURNACE):
            if other.get(key) == values[key]:
                raise SettingsError(key, "entity_in_use")
    normalized = {**values, "name": settings.name}
    for preset in settings.presets:
        normalized[f"{preset.id}_name"] = preset.name
        normalized[f"{preset.id}_temperature"] = preset.temperature
    return normalized


class SignalThermostatConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        unit = self.hass.config.units.temperature_unit
        values = _defaults(unit)
        errors = {}
        if user_input is not None:
            values.update(user_input)
            try:
                values = _validate(self.hass, values)
            except SettingsError as err:
                errors[err.field] = err.code
            else:
                return self.async_create_entry(title=values["name"], data=values)
        return self.async_show_form(
            step_id="user", data_schema=_schema(values, unit, include_name=True), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> "SignalThermostatOptionsFlow":
        return SignalThermostatOptionsFlow()


class SignalThermostatOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        values = {**self.config_entry.data, **self.config_entry.options}
        values = {**_defaults(values[CONF_UNIT]), **values}
        errors = {}
        if user_input is not None:
            values.update(user_input)
            try:
                values = _validate(self.hass, values, self.config_entry.entry_id)
            except SettingsError as err:
                errors[err.field] = err.code
            else:
                return self.async_create_entry(title="", data=values)
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(values, values[CONF_UNIT], include_name=False),
            errors=errors,
        )
