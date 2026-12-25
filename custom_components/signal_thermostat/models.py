"""Validated settings and demand-control decisions, independent of Home Assistant."""

from collections.abc import Mapping
from dataclasses import dataclass
import math
import re
from typing import Any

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
    PRESET_IDS,
    DEFAULT_SAMPLE_SECONDS,
    MAX_SAMPLE_SECONDS,
)


class SettingsError(ValueError):
    """A configuration field failed validation."""

    def __init__(self, field: str, code: str) -> None:
        self.field = field
        self.code = code
        super().__init__(f"{field}: {code}")


class ControlError(ValueError):
    """The current entity states cannot safely be used for control."""


def finite_number(value: object, label: str) -> float:
    """Reject missing, boolean, nonnumeric and nonfinite values."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ControlError(f"{label} must be a finite number")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as err:
        raise ControlError(f"{label} must be a finite number") from err
    if not math.isfinite(number):
        raise ControlError(f"{label} must be a finite number")
    return number


def _number(data: Mapping[str, Any], key: str, minimum: float, maximum: float) -> float:
    try:
        value = finite_number(data.get(key), key)
    except ControlError as err:
        raise SettingsError(key, "invalid_number") from err
    if not minimum <= value <= maximum:
        raise SettingsError(key, "invalid_number")
    return value


def _name(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 64:
        raise SettingsError(key, "invalid_name")
    return value.strip()


@dataclass(frozen=True)
class Preset:
    """Stable preset identity with a mutable display name and temperature."""

    id: str
    name: str
    temperature: float


@dataclass(frozen=True)
class Settings:
    """A complete, validated configuration."""

    name: str
    signal: str
    trv: str
    furnace: str
    scale: bool
    threshold: float
    minimum_on_minutes: float
    minimum_off_minutes: float
    enabled: bool
    active_preset: str
    unit: str
    presets: tuple[Preset, ...]
    average_samples: int
    reduce_valve_actuation: bool
    sample_seconds: int

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "Settings":
        """Validate both form submissions and persisted configuration."""
        name = _name(data, "name")
        for key, domains in (
            (CONF_SIGNAL, ("sensor", "input_number", "number")),
            (CONF_TRV, ("number",)),
            (CONF_FURNACE, ("switch",)),
        ):
            value = data.get(key)
            if (
                not isinstance(value, str)
                or value.partition(".")[0] not in domains
                or re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", value) is None
            ):
                raise SettingsError(key, "invalid_entity")
        for key in (CONF_SCALE, CONF_ENABLED):
            if not isinstance(data.get(key), bool):
                raise SettingsError(key, "invalid_boolean")
        reduce_actuation = data.get(CONF_REDUCE_VALVE_ACTUATION, False)
        if not isinstance(reduce_actuation, bool):
            raise SettingsError(CONF_REDUCE_VALVE_ACTUATION, "invalid_boolean")
        samples = _number(
            {CONF_AVERAGE_SAMPLES: data.get(CONF_AVERAGE_SAMPLES, 1)},
            CONF_AVERAGE_SAMPLES, 1, 100,
        )
        if not samples.is_integer():
            raise SettingsError(CONF_AVERAGE_SAMPLES, "invalid_number")
        sample_seconds = _number(
            {CONF_SAMPLE_SECONDS: data.get(CONF_SAMPLE_SECONDS, DEFAULT_SAMPLE_SECONDS)},
            CONF_SAMPLE_SECONDS, 1, MAX_SAMPLE_SECONDS,
        )
        if not sample_seconds.is_integer():
            raise SettingsError(CONF_SAMPLE_SECONDS, "invalid_number")
        unit = data.get(CONF_UNIT)
        if unit not in ("\u00b0C", "\u00b0F"):
            raise SettingsError(CONF_UNIT, "invalid_unit")
        minimum, maximum = (5, 35) if unit == "\u00b0C" else (41, 95)
        presets = tuple(
            Preset(
                preset_id,
                _name(data, f"{preset_id}_name"),
                _number(data, f"{preset_id}_temperature", minimum, maximum),
            )
            for preset_id in PRESET_IDS
        )
        if len({preset.name for preset in presets}) != 4:
            raise SettingsError("base", "duplicate_names")
        if data.get(CONF_ACTIVE) not in PRESET_IDS:
            raise SettingsError(CONF_ACTIVE, "invalid_preset")
        return cls(
            name,
            data[CONF_SIGNAL],
            data[CONF_TRV],
            data[CONF_FURNACE],
            data[CONF_SCALE],
            _number(data, CONF_THRESHOLD, 0, 100),
            _number(data, CONF_MIN_ON, 0, 1440),
            _number(data, CONF_MIN_OFF, 0, 1440),
            data[CONF_ENABLED],
            data[CONF_ACTIVE],
            unit,
            presets,
            int(samples),
            reduce_actuation,
            int(sample_seconds),
        )

    @property
    def active(self) -> Preset:
        return next(preset for preset in self.presets if preset.id == self.active_preset)


@dataclass(frozen=True)
class ControlPlan:
    """Current valve demand and an optional permitted furnace transition."""

    demand_percent: float
    furnace_on: bool | None


def demand_percentage(signal: object, scale: bool) -> float:
    """Convert a valid demand signal to a percentage."""
    demand = finite_number(signal, "Demand signal") * (100 if scale else 1)
    if not 0 <= demand <= 100:
        raise ControlError("Demand signal is outside the configured 0-1 or 0-100 range")
    return demand


def control_plan(
    settings: Settings, signal: object, furnace_state: str, elapsed_seconds: float
) -> ControlPlan:
    """Use strict demand threshold and inclusive minimum-time boundaries."""
    demand = demand_percentage(signal, settings.scale)
    return control_plan_for_demand(settings, demand, furnace_state, elapsed_seconds)


def control_plan_for_demand(
    settings: Settings, demand: float, furnace_state: str, elapsed_seconds: float
) -> ControlPlan:
    """Plan a transition using an already validated percentage demand."""
    if furnace_state not in ("on", "off"):
        raise ControlError("Furnace switch is unavailable")
    desired_on = demand > settings.threshold
    current_on = furnace_state == "on"
    minimum = settings.minimum_on_minutes if current_on else settings.minimum_off_minutes
    transition = (
        desired_on
        if desired_on != current_on and elapsed_seconds >= minimum * 60
        else None
    )
    return ControlPlan(demand, transition)
