"""Signal Thermostat: UI-configured presets and independent demand control."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError

from .const import DOMAIN
from .controller import ThermostatController
from .models import Settings, SettingsError

PLATFORMS = [Platform.NUMBER, Platform.SELECT, Platform.SENSOR, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        settings = Settings.from_mapping({**entry.data, **entry.options})
    except SettingsError as err:
        raise ConfigEntryError(f"Invalid Signal Thermostat settings: {err}") from err
    controller = ThermostatController(hass, entry, settings)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_options))
    controller.async_start()
    return True


async def _async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    try:
        settings = Settings.from_mapping({**entry.data, **entry.options})
    except SettingsError as err:
        raise ConfigEntryError(f"Invalid Signal Thermostat settings: {err}") from err
    hass.data[DOMAIN][entry.entry_id].async_apply_settings(settings)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    controller = hass.data[DOMAIN].pop(entry.entry_id)
    await controller.async_stop()
    return True
