# Signal Thermostat

A lightweight, local Home Assistant integration with one native setup form for
the demand entity, TRV number, furnace switch, four named temperature presets,
scaling, threshold, and minimum furnace on/off times. Requires Home Assistant
2026.12 or newer (uses its built-in `probatio` configuration schema API).

## Installation and setup

1. Keep this directory under `custom_components/signal_thermostat`.
2. Restart Home Assistant to discover the integration. If it is not listed,
   refresh the browser.
3. Open **Settings > Devices & services > Integrations > Add integration** and
   select **Signal Thermostat**. Add another instance for another controller.
4. Select real entities. The demand entity must provide 0-1 with scaling enabled,
   or 0-100 without scaling. The TRV must be a `number` supporting all of 0-100.
5. Review the presets: Home 21.8, Eco 18, Away 21, Sleep 21 by default in Celsius
   (converted for Fahrenheit installations).
6. Leave **Enable hardware control** off until the external demand calculation
   is wired up and any previous automation or other controller of this furnace
   is disabled or removed.
   Enabling it will operate the selected TRV and furnace.

No YAML package, pre-created helper, dummy heater, or climate entity is needed.
This integration replaces the former signal thermostat blueprint and preset
package. Deleting their files does not remove automation instances or configured
package copies previously created in Home Assistant.

## Entities and configuration

One device exposes:

- **Preset** (`select`): select any of the four configured names.
- **Active preset** (`sensor`): selected name.
- **Target temperature** (`sensor`): selected preset's temperature.
- Four temperature **number** entities: edit each preset's temperature.
- **Hardware control** (`switch`): explicitly enable/disable physical control.
- **Moving average sample count** (`number`, configuration): edit the filter
  window from 1 (no filtering) to 100 samples.
- **Sample time** (`number`, configuration): sampling interval in seconds,
  from 1 to 3600, default 60. Existing entries also default to 60 seconds.
- **Reduce valve actuation** (`switch`, configuration): skip valve commands at
  or below the threshold. These controls appear under **Configuration** on the
  device page and edit the same settings as the integration's **Configure**
  dialog.
- **Control status** (`sensor`, diagnostic): `disabled`, `waiting`, `ready`, or
  `error`, with error details, a waiting reason when applicable, and the last
  computed demand percentage.
- **Input demand** (`sensor`, diagnostic): the raw numeric demand signal before
  optional scaling.
- **Calculated valve demand** (`sensor`, diagnostic): the demand after scaling
  and the moving average, as a percentage.
- **Valve position threshold** (`sensor`, diagnostic): the configured furnace
  threshold as a percentage of calculated valve demand.
- **Desired furnace state** (`sensor`, diagnostic): `on` when calculated demand
  is above the threshold, otherwise `off`.
- **Observed valve opening** and **Observed furnace state** (`sensor`,
  diagnostic): the current states reported by the selected hardware entities.

These diagnostics remain available while hardware control is disabled. Invalid
or unavailable inputs produce an unknown diagnostic value rather than a
substitute demand. Calculated outputs describe intent, not confirmed hardware
actions: the observed states can differ during lockouts, while control is
disabled, or if an action fails.

Entity IDs are assigned by Home Assistant; find the actual IDs on the device
page. `select.select_option` and `number.set_value` allow external automation
control. Preset labels and all configuration are editable through **Configure**.
Active selection is stored by stable preset ID, so renaming a selected preset
does not change its identity. Settings, selection, temperatures and enablement
persist in Home Assistant config-entry storage across restarts.

Feed **Target temperature** into your external demand calculation. Feed the
calculation's output into **Demand signal**. Presets never calculate demand,
gate heating, or override the external signal.

## Hardware behavior and safety

- Scaling defaults on; threshold defaults to 10%. The furnace is on strictly
  above the threshold and off at or below it.
- **Moving average sample count** defaults to 1 (no filtering), and accepts
  1-100 samples. It averages the available scaled samples while filling. Demand
  is sampled once at startup and then once per **Sample time** (default 60
  seconds). State changes do not add samples or trigger control evaluations,
  even with sample count 1. Input demand and calculated outputs retain their
  sampled values between ticks; hardware observations remain live. Invalid
  demand clears the history on the next sampling tick. Changing the input,
  scaling, or sample count, or restarting the integration, starts a new history.
  Three zero samples replace an old full three-sample window within three
  intervals (up to 180 seconds with the default interval).
- Control-setting changes take effect on the next sample. Changing **Sample
  time** restarts the timer without sampling immediately. Disabling hardware
  control takes effect immediately and leaves physical outputs unchanged.
- **Input demand** uses numeric measurement metadata for history graphs. Home
  Assistant stores entity states as strings internally; this does not make the
  controller's demand arithmetic string-based. Old categorical history may
  remain visible after upgrading.
- **Reduce valve actuation** defaults off. When enabled, valve commands are
  skipped at or below the threshold, leaving the last valve position unchanged;
  commands above the threshold remain independent of furnace lockouts. Skipped
  valve operations do not require a valid valve state and clear previous valve
  operation errors that are no longer relevant. This option does not force the
  valve closed when heating stops.
- Minimum on and off times both default to 10 minutes and apply only to the
  furnace. Valid demand at or below the threshold can switch the furnace off
  after its minimum on-time even when the valve is unavailable, fails, or has
  a pending service call. Furnace-on control still requires successful valve
  control. Failures of required valve operations remain visible in Control status.
- Each sampling tick retries blocked transitions even without another signal
  change. Failed required device requests are still errors; increasing sample
  time reduces request frequency but cannot repair an unresponsive device.
- Timing uses the furnace switch's `last_changed`, including manual changes.
  Restarts or recovery from unavailability may restart the minimum-time window.
  The sample interval may add up to one interval to a blocked transition
  (60 seconds by default), excluding hardware response delays.
- Invalid/missing/unavailable entities, nonfinite/out-of-range demand, and service
  failures log an error and appear in **Control status** with the affected
  operation or entity when known. Invalid demand leaves the furnace unchanged.
  A failed furnace switch is retried but may remain on; check the observed
  switch state. There is no independent emergency shutdown. Corrected input
  retries.
- Disabling control or unloading the integration leaves physical outputs
  unchanged. It does not force the furnace off or reset its timers. Re-enabling
  resumes evaluation using current switch state and demand.
- Only one controller may own each TRV and furnace. The integration rejects
  conflicting entries, but cannot detect unrelated automations. Multiple-room
  furnace-demand aggregation is not supported.
- A TRV can close while the furnace remains on for its minimum time. The heating
  system must provide independent interlocks, circulation and flow protection.

## Local tests

From the repository root:

```powershell
python -m unittest discover -s tests -p test_signal_thermostat.py -v
```

Tests exercise the actual settings/decision code and controller with simulated
Home Assistant services. They do not replace loading the integration in Home
Assistant and checking its native configuration and entity UI.
