"""Constants for the signal thermostat."""

DOMAIN = "signal_thermostat"
CONF_SIGNAL = "signal_entity"
CONF_TRV = "trv_entity"
CONF_FURNACE = "furnace_entity"
CONF_SCALE = "scale_signal"
CONF_THRESHOLD = "threshold"
CONF_AVERAGE_SAMPLES = "average_samples"
CONF_SAMPLE_SECONDS = "sample_seconds"
DEFAULT_SAMPLE_SECONDS = 60
MAX_SAMPLE_SECONDS = 3600
CONF_REDUCE_VALVE_ACTUATION = "reduce_valve_actuation"
CONF_MIN_ON = "minimum_on_minutes"
CONF_MIN_OFF = "minimum_off_minutes"
CONF_ENABLED = "enabled"
CONF_ACTIVE = "active_preset"
CONF_UNIT = "temperature_unit"
PRESET_IDS = ("preset_1", "preset_2", "preset_3", "preset_4")
DEFAULT_PRESETS = (("Home", 21.8), ("Eco", 18.0), ("Away", 21.0), ("Sleep", 21.0))
