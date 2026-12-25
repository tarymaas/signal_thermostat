# Signal Thermostat

<img src="custom_components/signal_thermostat/brand/icon.png" width="64" height="64" />

A local Home Assistant custom integration that controls a TRV valve and furnace
from an external demand signal. Four configurable temperature presets provide
a target temperature for your own demand calculation.

**Requires Home Assistant Core 2026.12 or newer.**

## Features

- Four named temperature presets with editable temperatures.
- Demand input in either 0-1 or 0-100 format.
- Configurable moving average for valve demand.
- Optional reduction of valve actuation below the heating threshold.
- Independent minimum furnace on/off times.
- Read-only diagnostics for demand, threshold, and observed hardware states.
- Hardware control disabled by default.
- Multiple independently configured instances, each with its own TRV and furnace.

This integration does not calculate heating demand from room temperature.
It does not create a climate entity or require YAML packages or pre-created
helpers.

## Installation

### Marketplace

1. In Marketplace, add `https://github.com/tarymaas/signal_thermostat` as a custom
   repository with the **Integration** category.
2. Download Signal Thermostat.
3. Restart Home Assistant.

### Manual

1. Copy the entire `custom_components/signal_thermostat` directory into your
   Home Assistant configuration's `custom_components` directory.
2. Include the `translations` and `brand` subdirectories.
3. Restart Home Assistant.

Then open **Settings > Devices & services > Add integration** and select
**Signal Thermostat**.

## Setup

Choose:

- **Demand signal:** a numeric `sensor`, `input_number`, or `number`.
- **TRV valve-opening number:** a `number` entity supporting the full 0-100 range.
- **Furnace switch:** a `switch` entity.

Configure the presets and control settings. Keep **Hardware control** disabled
until your external demand calculation is connected and any other automation
controlling the same hardware is disabled.

The signal path is:

```text
Selected preset -> Target temperature -> Your external demand calculation
                                               |
                                               v
Demand signal -> Scaling -> Moving average -> Valve demand / furnace decision
```

## Configuration

| Setting | Default | Behavior |
| --- | --- | --- |
| Multiply demand by 100 | On | Converts a 0-1 signal to percent; when off, expects 0-100. |
| Furnace threshold | 10% | Heating is requested strictly above this value, not at equality. |
| Moving average sample count | 1 | Averages 1-100 recent demand samples; 1 disables filtering. |
| Sample time | 60 seconds | Samples demand and calculates control outputs every 1-3600 seconds. |
| Reduce valve actuation | Off | Skips valve commands at or below the threshold. |
| Minimum furnace on time | 10 minutes | Delays an off transition until the minimum on time has elapsed. |
| Minimum furnace off time | 10 minutes | Delays an on transition until the minimum off time has elapsed. |
| Hardware control | Off | Enables physical TRV and furnace commands. |

The default Celsius presets are:
* **Home: 21.8 °C**
* **Eco: 18 °C**
* **Away: 21 °C**
* **Sleep: 21 °C**
Fahrenheit installations receive converted defaults.

All settings are available through the integration's **Configure** dialog.
**Moving average sample count**, **Sample time**, and **Reduce valve actuation** also appear in
the device page's **Configuration** section. Preset selection, preset
temperatures, and hardware enablement are exposed as controls.

Settings and control selections persist across Home Assistant restarts.

### Moving average

Demand is sampled once at startup, then once per configured **Sample time**
(60 seconds by default). Input demand, calculated valve demand, and desired
furnace state retain their sampled values between ticks. Signal changes and
hardware feedback do not trigger sampling or extra control evaluations, even
with a sample count of 1. Hardware observations remain live.

The filter averages the available scaled samples while filling. Invalid demand
is detected on a sampling tick and clears the history; the next valid sample
starts a new window. Control-setting changes take effect on the next tick;
disabling hardware control takes effect immediately without switching hardware.
Changing sample time restarts the timer without taking an extra sample.

For a window of 3 and samples of 10%, 30%, and 50%, the calculated demand is
30%. A subsequent 70% sample replaces the oldest sample, producing 50%. Three
consecutive periodic zero samples replace an old full window within three
sample intervals (up to 180 seconds with the default interval); the furnace may
react earlier if the average reaches the threshold.

Invalid demand clears the history. Changing the demand entity, scaling, or
sample count, or restarting the integration, also resets the history. The
filtered value drives both valve demand and furnace decisions; filtering can
delay their response.

### Reduce valve actuation

When enabled, the valve is commanded only when filtered demand is strictly
above the threshold. At or below it, the valve stays at its last position;
it is **not** automatically closed.

Above-threshold valve commands remain independent of furnace minimum-time
lockouts. A valve can therefore move before a blocked furnace-on transition
is permitted.

## Sensors and diagnostics

The device exposes **Active preset** and **Target temperature**, plus:

| Diagnostic | Meaning |
| --- | --- |
| Control status | `disabled`, `waiting`, `ready`, or `error`, with error details and a waiting reason when applicable. |
| Input demand | Raw numeric signal before scaling or filtering. |
| Calculated valve demand | Scaled and filtered demand in percent. |
| Valve position threshold | Configured furnace threshold in percent. |
| Desired furnace state | Requested `on` or `off` state, before timing lockouts. |
| Observed valve opening | Current opening reported by the TRV number. |
| Observed furnace state | Current state reported by the furnace switch. |

Diagnostics remain available while hardware control is disabled. Missing or
invalid inputs produce unknown values rather than substitute demand.
Calculated values describe intent, not confirmation that hardware acted.
Input demand is a numeric measurement sensor; Home Assistant still stores entity
states as strings internally. Measurement metadata enables numeric history
graphs. Existing categorical history may remain visible after upgrading.

Home Assistant assigns entity IDs. Use the IDs shown on the device page in
automations, including `select.select_option`, `number.set_value`, and switch
actions.

## Safety and limitations

- Use independent hardware interlocks, circulation, and flow protection.
- Only one controller may own each TRV and furnace. The integration rejects
  conflicting Signal Thermostat instances, but cannot detect unrelated
  automations.
- Multiple-room furnace-demand aggregation is not supported.
- Minimum times apply to the furnace only and use its switch's `last_changed`.
  Retries occur on the sampling interval, which can add up to one interval to a
  blocked transition (60 seconds by default), excluding hardware response delays.
- When valid filtered demand calls for heat to stop, furnace-off control remains
  independent of valve failures and pending valve requests, but still respects
  the minimum on-time. Failed required valve operations remain errors. When
  reduced valve actuation skips the valve, its availability is not required and
  a previous valve-operation error is no longer an active control error.
- Disabling control or unloading the integration leaves hardware unchanged;
  it does not force the furnace off or reset timers.
- Invalid inputs and service failures are logged and shown in **Control status**.
  Invalid demand leaves the furnace unchanged. A failed furnace switch is
  retried but may remain on; check the observed switch state. There is no
  independent emergency shutdown.
- Remove or disable instances of any former thermostat blueprint/package
  before enabling this integration. Deleting their source files alone does
  not remove configured automation instances.

## Troubleshooting

- **Integration or new controls missing:** install the updated integration files, restart Home Assistant, and refresh the browser.
- **Hardware does not respond:** check hardware enablement, input validity, threshold, furnace minimum times, and **Control status**.
- **Frequent control errors:** inspect the sensor's `error` attribute for the
  affected entity and operation. Failed required device requests remain errors;
  a slower sample time reduces request frequency but cannot repair an unresponsive
  device. With reduced valve actuation, low demand does not require valve access.
- **Furnace remains on:** compare input and calculated demand with the threshold,
  inspect the Control status error and waiting reason, and check the observed
  furnace state. A steady input may take a full filter window to replace older
  samples. Switch off the furnace using its normal controls or emergency shutoff
  if needed; contact a qualified HVAC technician if it cannot be switched off safely.
- **Valve remains open after heating stops:** this is expected when
  **Reduce valve actuation** is enabled.

See the [detailed integration documentation](custom_components/signal_thermostat/README.md)
for additional behavior and safety notes.

## Development

Run the tests from the repository root:

```powershell
python -m unittest discover -s tests -p test_signal_thermostat.py -v
```

Tests exercise settings, control decisions, configuration, and entities with
simulated Home Assistant services. They do not replace validation in a running
Home Assistant installation.
