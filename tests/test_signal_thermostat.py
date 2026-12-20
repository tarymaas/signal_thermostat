"""Focused domain/controller tests; Home Assistant IO is simulated, not loaded."""

import asyncio
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "signal_thermostat"
PACKAGE = "_signal_thermostat_tests"
package = ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package


def load_module(name):
    full_name = f"{PACKAGE}.{name}"
    spec = importlib.util.spec_from_file_location(full_name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


const = load_module("const")
models = load_module("models")


class SimulatedHomeAssistantError(Exception):
    pass


def track(hass, *_args):
    subscription = SimpleNamespace(active=True)
    hass.subscriptions.append(subscription)

    def unsubscribe():
        subscription.active = False

    return unsubscribe


def dispatch(hass, _signal):
    hass.notifications += 1


def module(name, **attributes):
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


class FakeEntity:
    pass


class FakeFlow:
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()


# These shims isolate production code from the unavailable HA installation.
# Tests below do not claim to validate HA's selectors, discovery, or native UI.
framework = {
    "homeassistant": module("homeassistant"),
    "homeassistant.const": module(
        "homeassistant.const", EVENT_HOMEASSISTANT_STARTED="started", PERCENTAGE="%"
    ),
    "homeassistant.core": module(
        "homeassistant.core", callback=lambda function: function, HomeAssistant=object
    ),
    "homeassistant.exceptions": module(
        "homeassistant.exceptions", HomeAssistantError=SimulatedHomeAssistantError
    ),
    "homeassistant.helpers": module("homeassistant.helpers", selector=SimpleNamespace()),
    "homeassistant.helpers.dispatcher": module(
        "homeassistant.helpers.dispatcher",
        async_dispatcher_send=dispatch,
        async_dispatcher_connect=track,
    ),
    "homeassistant.helpers.event": module(
        "homeassistant.helpers.event",
        async_track_state_change_event=track,
        async_track_time_interval=track,
    ),
    "homeassistant.helpers.entity": module(
        "homeassistant.helpers.entity", Entity=FakeEntity, DeviceInfo=dict,
        EntityCategory=SimpleNamespace(DIAGNOSTIC="diagnostic", CONFIG="config"),
    ),
    "homeassistant.helpers.entity_platform": module(
        "homeassistant.helpers.entity_platform", AddEntitiesCallback=object
    ),
    "homeassistant.config_entries": module(
        "homeassistant.config_entries", ConfigEntry=object, ConfigFlow=FakeFlow,
        ConfigFlowResult=dict, OptionsFlow=FakeFlow,
    ),
    "homeassistant.util": module("homeassistant.util"),
    "homeassistant.util.unit_conversion": module(
        "homeassistant.util.unit_conversion",
        TemperatureConverter=SimpleNamespace(
            convert=lambda value, _source, target: value if target == "\u00b0C" else value * 1.8 + 32
        ),
    ),
    "homeassistant.components": module("homeassistant.components"),
    "homeassistant.components.number": module(
        "homeassistant.components.number",
        NumberEntity=type("NumberEntity", (FakeEntity,), {}),
        NumberMode=SimpleNamespace(BOX="box"),
    ),
    "homeassistant.components.select": module(
        "homeassistant.components.select",
        SelectEntity=type("SelectEntity", (FakeEntity,), {}),
    ),
    "homeassistant.components.sensor": module(
        "homeassistant.components.sensor",
        SensorEntity=type("SensorEntity", (FakeEntity,), {}),
        SensorDeviceClass=SimpleNamespace(TEMPERATURE="temperature"),
    ),
    "homeassistant.components.switch": module(
        "homeassistant.components.switch",
        SwitchEntity=type("SwitchEntity", (FakeEntity,), {}),
    ),
    "probatio": module("probatio", Schema=object),
}
with patch.dict(sys.modules, framework):
    controller_module = load_module("controller")
    flow_module = load_module("config_flow")
    load_module("entity")
    select_module = load_module("select")
    number_module = load_module("number")
    sensor_module = load_module("sensor")
    switch_module = load_module("switch")


def settings_data(**overrides):
    data = {
        "name": "Test thermostat",
        const.CONF_SIGNAL: "sensor.demand",
        const.CONF_TRV: "number.valve",
        const.CONF_FURNACE: "switch.furnace",
        const.CONF_SCALE: True,
        const.CONF_THRESHOLD: 10,
        const.CONF_MIN_ON: 10,
        const.CONF_MIN_OFF: 10,
        const.CONF_ENABLED: True,
        const.CONF_ACTIVE: "preset_1",
        const.CONF_UNIT: "\u00b0C",
    }
    for preset_id, (name, temperature) in zip(const.PRESET_IDS, const.DEFAULT_PRESETS):
        data[f"{preset_id}_name"] = name
        data[f"{preset_id}_temperature"] = temperature
    return {**data, **overrides}


def state(value, elapsed=600, **attributes):
    return SimpleNamespace(
        state=str(value), attributes=attributes,
        last_changed=datetime.now(timezone.utc) - timedelta(seconds=elapsed),
    )


class FakeHass:
    def __init__(self, signal="0.2", furnace="off", elapsed=600):
        self.values = {
            "sensor.demand": state(signal),
            "number.valve": state(0, min=0, max=100),
            "switch.furnace": state(furnace, elapsed),
        }
        self.states = SimpleNamespace(get=self.values.get)
        self.subscriptions = []
        self.notifications = 0
        self.created_tasks = 0
        self.is_running = True
        self.calls = []
        self.failure = None
        self.valve_hook = None
        self.entries = []
        self.services = SimpleNamespace(async_call=self.async_call)
        self.config_entries = SimpleNamespace(
            async_update_entry=self.update_entry, async_entries=lambda _domain: self.entries
        )
        self.bus = SimpleNamespace(async_listen_once=lambda *args: track(self, *args))

    def async_create_task(self, coroutine):
        self.created_tasks += 1
        return asyncio.create_task(coroutine)

    def update_entry(self, entry, *, options):
        entry.options = options

    async def async_call(self, domain, service, data, *, blocking):
        assert blocking
        self.calls.append((domain, service, data))
        if self.failure:
            raise SimulatedHomeAssistantError(self.failure)
        if domain == "number":
            if self.valve_hook:
                await self.valve_hook()
            self.values[data["entity_id"]] = state(data["value"], min=0, max=100)
        else:
            self.values[data["entity_id"]] = state(
                "on" if service == "turn_on" else "off", elapsed=0
            )


class ModelTests(unittest.TestCase):
    def test_scaling_threshold_equality_and_minimum_boundaries(self):
        settings = models.Settings.from_mapping(settings_data())
        for furnace, signal, transition in [
            ("off", "0.10001", True), ("on", "0.1", False),
            ("on", "0.09999", False), ("off", "0.1", None),
            ("on", "0", False), ("off", "1", True),
        ]:
            for elapsed in [0, 599.999, 600, 601]:
                with self.subTest(furnace=furnace, signal=signal, elapsed=elapsed):
                    plan = models.control_plan(settings, signal, furnace, elapsed)
                    self.assertAlmostEqual(plan.demand_percent, float(signal) * 100)
                    self.assertEqual(plan.furnace_on, transition if elapsed >= 600 else None)
        unscaled = models.Settings.from_mapping(settings_data(scale_signal=False))
        self.assertEqual(models.control_plan(unscaled, 15, "off", 600).demand_percent, 15)

    def test_independent_minimum_times_and_zero(self):
        settings = models.Settings.from_mapping(settings_data(
            minimum_on_minutes=20, minimum_off_minutes=2
        ))
        self.assertTrue(models.control_plan(settings, 0.2, "off", 120).furnace_on)
        self.assertIsNone(models.control_plan(settings, 0.05, "on", 120).furnace_on)
        immediate = models.Settings.from_mapping(settings_data(
            minimum_on_minutes=0, minimum_off_minutes=0
        ))
        self.assertTrue(models.control_plan(immediate, 0.2, "off", 0).furnace_on)
        self.assertFalse(models.control_plan(immediate, 0.05, "on", 0).furnace_on)

    def test_invalid_signal_and_configuration_are_explicit_errors(self):
        settings = models.Settings.from_mapping(settings_data())
        for signal in [None, {}, True, "unknown", "unavailable", "nan", "inf", -0.1, 1.01]:
            with self.subTest(signal=signal), self.assertRaises(models.ControlError):
                models.control_plan(settings, signal, "off", 600)
        for overrides in [
            {"preset_2_name": " Home "}, {"preset_1_name": " "},
            {"preset_1_temperature": float("nan")}, {"minimum_on_minutes": -1},
            {"enabled": "false"}, {"active_preset": "missing"},
            {"trv_entity": "climate.valve"}, {"signal_entity": "sensor.invalid/id"},
            {"average_samples": 0}, {"average_samples": 101},
            {"average_samples": 1.5}, {"average_samples": True},
            {"reduce_valve_actuation": "false"},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(models.SettingsError):
                models.Settings.from_mapping(settings_data(**overrides))

    def test_form_validation_rejects_missing_controls_ranges_and_shared_owners(self):
        hass = FakeHass()
        self.assertEqual(flow_module._validate(hass, settings_data())["preset_1_name"], "Home")
        hass.values["number.valve"].attributes["max"] = 99
        with self.assertRaises(models.SettingsError) as error:
            flow_module._validate(hass, settings_data())
        self.assertEqual(error.exception.code, "invalid_trv_range")
        hass.values["number.valve"].attributes["max"] = 100
        hass.entries = [SimpleNamespace(entry_id="other", data=settings_data(), options={})]
        with self.assertRaises(models.SettingsError) as error:
            flow_module._validate(hass, settings_data())
        self.assertEqual(error.exception.code, "entity_in_use")
        flow_module._validate(hass, settings_data(), entry_id="other")
        del hass.values["sensor.demand"]
        with self.assertRaises(models.SettingsError) as error:
            flow_module._validate(hass, settings_data(), entry_id="other")
        self.assertEqual(error.exception.code, "entity_not_found")

    def test_existing_entries_default_to_unfiltered_unrestricted_control(self):
        settings = models.Settings.from_mapping(settings_data())
        self.assertEqual(settings.average_samples, 1)
        self.assertFalse(settings.reduce_valve_actuation)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    def make_controller(self, hass=None, **overrides):
        hass = hass or FakeHass()
        entry = SimpleNamespace(entry_id="test", data=settings_data(**overrides), options={})
        controller = controller_module.ThermostatController(
            hass, entry, models.Settings.from_mapping(entry.data)
        )
        controller._stopped = False
        return controller

    async def test_existing_entry_options_form_includes_new_defaults(self):
        flow = flow_module.SignalThermostatOptionsFlow()
        flow.config_entry = SimpleNamespace(data=settings_data(), options={})
        flow.async_show_form = lambda **kwargs: kwargs
        selectors = SimpleNamespace(
            TextSelector=lambda: "text",
            EntitySelector=lambda config: config,
            BooleanSelector=lambda: "boolean",
            NumberSelector=lambda config: config,
            SelectSelector=lambda config: config,
        )
        schema = SimpleNamespace(
            Required=lambda key, default=None: (key, default),
            Schema=lambda fields: fields,
        )
        with patch.object(flow_module, "selector", selectors), patch.object(
            flow_module, "probatio", schema
        ):
            result = await flow.async_step_init()
        fields = result["data_schema"]
        self.assertIn(("average_samples", 1), fields)
        self.assertIn(("reduce_valve_actuation", False), fields)
        self.assertEqual(fields[("average_samples", 1)]["min"], 1)
        self.assertEqual(fields[("average_samples", 1)]["max"], 100)

    async def test_configuration_controls_are_registered_per_entry(self):
        hass = FakeHass()
        first = self.make_controller(hass, enabled=False)
        second_entry = SimpleNamespace(
            entry_id="second", data=settings_data(enabled=False), options={}
        )
        second = controller_module.ThermostatController(
            hass, second_entry, models.Settings.from_mapping(second_entry.data)
        )
        hass.data = {const.DOMAIN: {"test": first, "second": second}}
        ids = []
        for controller in (first, second):
            entities = []
            await number_module.async_setup_entry(hass, controller.entry, entities.extend)
            await switch_module.async_setup_entry(hass, controller.entry, entities.extend)
            config = [
                entity for entity in entities
                if getattr(entity, "_attr_entity_category", None) == "config"
            ]
            self.assertEqual(len(config), 2)
            self.assertEqual({entity._attr_unique_id for entity in config}, {
                f"{controller.entry.entry_id}_average_samples",
                f"{controller.entry.entry_id}_reduce_valve_actuation",
            })
            ids.append({entity._attr_unique_id for entity in entities})
        self.assertTrue(ids[0].isdisjoint(ids[1]))

    async def test_configuration_controls_persist_validate_and_follow_options(self):
        controller = self.make_controller(enabled=False)
        samples = number_module.AverageSamplesNumber(
            controller, const.CONF_AVERAGE_SAMPLES, "Moving average sample count"
        )
        reduce = switch_module.ReduceValveActuationSwitch(
            controller, const.CONF_REDUCE_VALVE_ACTUATION, "Reduce valve actuation"
        )
        self.assertEqual(samples.native_value, 1)
        self.assertFalse(reduce.is_on)
        await samples.async_set_native_value(3)
        await reduce.async_turn_on()
        await controller._evaluation_task
        self.assertEqual(samples.native_value, 3)
        self.assertTrue(reduce.is_on)
        restored = models.Settings.from_mapping({
            **controller.entry.data, **controller.entry.options
        })
        self.assertEqual(restored.average_samples, 3)
        self.assertTrue(restored.reduce_valve_actuation)
        for value in (0, 101, 1.5, float("nan")):
            with self.subTest(value=value), self.assertRaises(SimulatedHomeAssistantError):
                await samples.async_set_native_value(value)
        self.assertEqual(samples.native_value, 3)
        controller.async_apply_settings(models.Settings.from_mapping(
            settings_data(enabled=False, average_samples=5, reduce_valve_actuation=False)
        ))
        self.assertEqual(samples.native_value, 5)
        self.assertFalse(reduce.is_on)
        await reduce.async_turn_off()
        await controller._evaluation_task
        self.assertFalse(controller.entry.options[const.CONF_REDUCE_VALVE_ACTUATION])
        self.assertEqual(controller.hass.calls, [])

    async def test_disabled_controller_and_startup_do_not_touch_hardware(self):
        controller = self.make_controller(enabled=False)
        await controller.async_evaluate()
        self.assertEqual(controller.hass.calls, [])
        self.assertEqual(controller.status, "disabled")
        controller = self.make_controller()
        controller.hass.is_running = False
        await controller.async_evaluate()
        self.assertEqual(controller.hass.calls, [])
        controller.hass.is_running = True
        await controller.async_evaluate()
        self.assertEqual([call[:2] for call in controller.hass.calls], [
            ("number", "set_value"), ("switch", "turn_on")
        ])

    async def test_trv_updates_during_lockout_and_periodic_retry(self):
        for furnace, signal, service in [("off", "0.2", "turn_on"), ("on", "0.05", "turn_off")]:
            with self.subTest(furnace=furnace):
                controller = self.make_controller(FakeHass(signal, furnace, elapsed=590))
                await controller.async_evaluate()
                self.assertEqual(controller.status, "waiting")
                self.assertEqual([call[0] for call in controller.hass.calls], ["number"])
                controller.hass.values["switch.furnace"].last_changed -= timedelta(seconds=10)
                await controller.async_evaluate()
                self.assertEqual(controller.hass.calls[-1][:2], ("switch", service))

    async def test_latest_signal_cancels_pending_transition_and_manual_change_locks_out(self):
        controller = self.make_controller(FakeHass(elapsed=590))
        await controller.async_evaluate()
        controller.hass.values["sensor.demand"] = state("0.05")
        controller.hass.values["switch.furnace"].last_changed -= timedelta(seconds=10)
        await controller.async_evaluate()
        self.assertTrue(all(call[0] == "number" for call in controller.hass.calls))
        controller.hass.values["sensor.demand"] = state("0.2")
        controller.hass.values["switch.furnace"] = state("off", elapsed=0)
        await controller.async_evaluate()
        self.assertEqual(controller.status, "waiting")

    async def test_invalid_demand_logs_once_and_recovers_without_fallback(self):
        controller = self.make_controller(FakeHass(signal="unavailable"))
        with self.assertLogs(controller_module._LOGGER, level="ERROR") as logs:
            await controller.async_evaluate()
            await controller.async_evaluate()
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(controller.hass.calls, [])
        self.assertEqual(controller.status, "error")
        controller.hass.values["sensor.demand"] = state("0.2")
        with self.assertLogs(controller_module._LOGGER, level="INFO"):
            await controller.async_evaluate()
        self.assertIsNone(controller.error)
        self.assertEqual(controller.status, "ready")

    async def test_service_failure_is_visible_and_retried(self):
        controller = self.make_controller()
        controller.hass.failure = "valve service failed"
        with self.assertLogs(controller_module._LOGGER, level="ERROR"):
            await controller.async_evaluate()
        self.assertEqual(controller.status, "error")
        self.assertEqual(controller.error, "valve service failed")
        self.assertEqual(len(controller.hass.calls), 1)
        controller.hass.failure = None
        await controller.async_evaluate()
        self.assertEqual(controller.hass.calls[-1][:2], ("switch", "turn_on"))

    async def test_diagnostics_show_live_input_commands_and_observations_when_disabled(self):
        controller = self.make_controller(enabled=False)
        input_sensor = sensor_module.InputDemandSensor(controller, "input", "Input")
        valve = sensor_module.CalculatedValveSensor(controller, "calculated", "Calculated")
        desired = sensor_module.DesiredFurnaceSensor(controller, "desired", "Desired")
        observed_valve = sensor_module.ObservedValveSensor(controller, "valve", "Valve")
        observed_furnace = sensor_module.ObservedFurnaceSensor(controller, "furnace", "Furnace")

        await controller.async_evaluate()
        self.assertEqual(input_sensor.native_value, 0.2)
        self.assertEqual(valve.native_value, 20)
        self.assertEqual(desired.native_value, "on")
        self.assertEqual(observed_valve.native_value, 0)
        self.assertEqual(observed_furnace.native_value, "off")
        self.assertEqual(controller.hass.calls, [])

        controller.hass.values["sensor.demand"] = state("0.1")
        controller.hass.values["number.valve"] = state("15", min=0, max=100)
        controller.hass.values["switch.furnace"] = state("on")
        self.assertEqual(valve.native_value, 10)
        self.assertEqual(desired.native_value, "off")
        self.assertEqual(observed_valve.native_value, 15)
        self.assertEqual(observed_furnace.native_value, "on")

        controller.settings = models.Settings.from_mapping(
            settings_data(enabled=False, scale_signal=False)
        )
        controller.hass.values["sensor.demand"] = state("25")
        self.assertEqual(input_sensor.native_value, 25)
        self.assertEqual(valve.native_value, 25)
        self.assertEqual(desired.native_value, "on")

    async def test_diagnostics_do_not_report_stale_or_assumed_values(self):
        controller = self.make_controller(FakeHass(elapsed=0))
        valve = sensor_module.CalculatedValveSensor(controller, "calculated", "Calculated")
        desired = sensor_module.DesiredFurnaceSensor(controller, "desired", "Desired")
        observed = sensor_module.ObservedFurnaceSensor(controller, "furnace", "Furnace")
        await controller.async_evaluate()
        self.assertEqual(controller.status, "waiting")
        self.assertEqual(desired.native_value, "on")
        self.assertEqual(observed.native_value, "off")

        input_sensor = sensor_module.InputDemandSensor(controller, "input", "Input")
        observed_valve = sensor_module.ObservedValveSensor(controller, "valve", "Valve")
        for value in ("unavailable", "unknown", "nan"):
            controller.hass.values["sensor.demand"] = state(value)
            self.assertIsNone(input_sensor.native_value)
            self.assertIsNone(valve.native_value)
            self.assertIsNone(desired.native_value)
        controller.hass.values["sensor.demand"] = state("1.1")
        self.assertEqual(input_sensor.native_value, 1.1)
        self.assertIsNone(valve.native_value)
        self.assertIsNone(desired.native_value)
        controller.hass.values["sensor.demand"] = state("0.5")
        self.assertEqual(valve.native_value, 50)
        controller.hass.values["number.valve"] = state("unavailable")
        controller.hass.values["switch.furnace"] = state("unavailable")
        self.assertIsNone(observed_valve.native_value)
        self.assertIsNone(observed.native_value)
        del controller.hass.values["sensor.demand"]
        self.assertIsNone(input_sensor.native_value)
        self.assertIsNone(valve.native_value)

    async def test_diagnostics_refresh_without_control_and_do_not_assume_failed_actions(self):
        controller = self.make_controller(enabled=False)
        input_sensor = sensor_module.InputDemandSensor(controller, "input", "Input")
        controller.hass.values["sensor.demand"] = state("0.3")
        controller._async_state_changed(SimpleNamespace(data={
            "old_state": state("0.2"), "new_state": state("0.3")
        }))
        await controller._evaluation_task
        self.assertEqual(input_sensor.native_value, 0.3)
        self.assertGreater(controller.hass.notifications, 0)
        self.assertEqual(controller.hass.calls, [])

        failing = self.make_controller()
        failing.hass.failure = "valve service failed"
        desired = sensor_module.CalculatedValveSensor(failing, "calculated", "Calculated")
        observed = sensor_module.ObservedValveSensor(failing, "observed", "Observed")
        with self.assertLogs(controller_module._LOGGER, level="ERROR"):
            await failing.async_evaluate()
        self.assertEqual(desired.native_value, 20)
        self.assertEqual(observed.native_value, 0)
        self.assertEqual(failing.status, "error")

    async def test_threshold_sensor_reflects_settings_with_unavailable_input(self):
        controller = self.make_controller(FakeHass(signal="unavailable"), enabled=False)
        threshold = sensor_module.ValveThresholdSensor(controller, "valve_threshold", "Threshold")
        self.assertEqual(threshold.native_value, 10)
        self.assertEqual(threshold._attr_native_unit_of_measurement, "%")

        for value in (0, 100):
            with self.subTest(value=value):
                settings = models.Settings.from_mapping(
                    settings_data(enabled=False, threshold=value)
                )
                previous_notifications = controller.hass.notifications
                controller.async_apply_settings(settings)
                self.assertEqual(threshold.native_value, value)
                self.assertGreater(controller.hass.notifications, previous_notifications)
                await controller._evaluation_task
                self.assertEqual(controller.hass.calls, [])

    async def test_moving_average_tracks_changes_and_resets_on_invalid_input(self):
        controller = self.make_controller(
            FakeHass(signal="0.1"), enabled=False, average_samples=3
        )
        valve = sensor_module.CalculatedValveSensor(controller, "calculated", "Calculated")
        desired = sensor_module.DesiredFurnaceSensor(controller, "desired", "Desired")

        async def change_signal(value):
            old = controller.hass.values["sensor.demand"]
            new = state(value)
            controller.hass.values["sensor.demand"] = new
            controller._async_state_changed(SimpleNamespace(data={
                "entity_id": "sensor.demand", "old_state": old, "new_state": new,
            }))
            await controller._evaluation_task

        self.assertEqual(valve.native_value, 10)
        self.assertEqual(desired.native_value, "off")
        await change_signal("0.3")
        self.assertEqual(valve.native_value, 20)
        self.assertEqual(desired.native_value, "on")
        await change_signal("0.5")
        self.assertEqual(valve.native_value, 30)
        await controller.async_evaluate()
        await controller.async_evaluate()
        self.assertEqual(valve.native_value, 30)
        await change_signal("0.7")
        self.assertEqual(valve.native_value, 50)
        await change_signal("unavailable")
        self.assertIsNone(valve.native_value)
        self.assertIsNone(desired.native_value)
        await change_signal("0.2")
        self.assertEqual(valve.native_value, 20)
        self.assertEqual(controller.hass.calls, [])

        controller.async_apply_settings(models.Settings.from_mapping(
            settings_data(enabled=False, average_samples=2, scale_signal=False)
        ))
        await controller._evaluation_task
        self.assertEqual(valve.native_value, 0.2)

    async def test_filtered_demand_drives_valve_and_furnace(self):
        controller = self.make_controller(
            FakeHass(signal="0"), average_samples=2,
            minimum_on_minutes=0, minimum_off_minutes=0,
        )
        await controller.async_evaluate()
        old = controller.hass.values["sensor.demand"]
        new = state("0.4")
        controller.hass.values["sensor.demand"] = new
        controller._async_state_changed(SimpleNamespace(data={
            "entity_id": "sensor.demand", "old_state": old, "new_state": new,
        }))
        await controller._evaluation_task
        self.assertEqual(controller.demand_percent, 20)
        self.assertEqual(controller.hass.calls[-2][2]["value"], 20)
        self.assertEqual(controller.hass.calls[-1][:2], ("switch", "turn_on"))

    async def test_reduce_actuation_skips_valve_at_or_below_threshold(self):
        controller = self.make_controller(
            FakeHass(signal="0.1", furnace="on"),
            reduce_valve_actuation=True, minimum_on_minutes=0, minimum_off_minutes=0,
        )
        controller.hass.values["number.valve"] = state(40, min=0, max=100)
        await controller.async_evaluate()
        self.assertEqual([call[:2] for call in controller.hass.calls], [("switch", "turn_off")])
        controller.hass.values["sensor.demand"] = state("0.2")
        await controller.async_evaluate()
        self.assertEqual([call[:2] for call in controller.hass.calls[-2:]], [
            ("number", "set_value"), ("switch", "turn_on"),
        ])
        self.assertEqual(controller.hass.calls[-2][2]["value"], 20)

        controller.hass.values["sensor.demand"] = state("0.05")
        await controller.async_evaluate()
        self.assertEqual(controller.hass.calls[-1][:2], ("switch", "turn_off"))
        self.assertEqual(len([call for call in controller.hass.calls if call[0] == "number"]), 1)

    async def test_reduce_actuation_uses_demand_even_during_furnace_lockout(self):
        controller = self.make_controller(
            FakeHass(signal="0.2", elapsed=0), reduce_valve_actuation=True
        )
        await controller.async_evaluate()
        self.assertEqual([call[:2] for call in controller.hass.calls], [("number", "set_value")])
        self.assertEqual(controller.status, "waiting")

        locked_on = self.make_controller(
            FakeHass(signal="0.05", furnace="on", elapsed=0),
            reduce_valve_actuation=True,
        )
        locked_on.hass.values["number.valve"] = state(40, min=0, max=100)
        await locked_on.async_evaluate()
        self.assertEqual(locked_on.hass.calls, [])
        self.assertEqual(locked_on.status, "waiting")

    async def test_filter_change_during_valve_call_does_not_use_stale_demand(self):
        controller = self.make_controller(
            FakeHass(signal="0.2"), average_samples=3, minimum_off_minutes=0
        )
        entered, release = asyncio.Event(), asyncio.Event()

        async def hold_first_valve():
            controller.hass.valve_hook = None
            entered.set()
            await release.wait()

        controller.hass.valve_hook = hold_first_valve
        controller._schedule_evaluation()
        await entered.wait()
        for value in ("0.05", "0.2"):
            old = controller.hass.values["sensor.demand"]
            new = state(value)
            controller.hass.values["sensor.demand"] = new
            controller._async_state_changed(SimpleNamespace(data={
                "entity_id": "sensor.demand", "old_state": old, "new_state": new,
            }))
        release.set()
        await controller._evaluation_task
        self.assertEqual([call[:2] for call in controller.hass.calls], [
            ("number", "set_value"), ("number", "set_value"), ("switch", "turn_on"),
        ])
        self.assertEqual(controller.hass.calls[1][2]["value"], 15)

    async def test_diagnostic_entities_are_registered_per_entry(self):
        hass = FakeHass()
        first = self.make_controller(hass, enabled=False)
        second_entry = SimpleNamespace(entry_id="second", data=settings_data(enabled=False), options={})
        second = controller_module.ThermostatController(
            hass, second_entry, models.Settings.from_mapping(second_entry.data)
        )
        hass.data = {const.DOMAIN: {"test": first, "second": second}}
        entities = []
        await sensor_module.async_setup_entry(hass, first.entry, entities.extend)
        first_ids = {entity._attr_unique_id for entity in entities}
        diagnostics = [entity for entity in entities if isinstance(entity, sensor_module.DiagnosticSensor)]
        self.assertEqual(len(diagnostics), 6)
        self.assertTrue(all(entity._attr_entity_category == "diagnostic" for entity in diagnostics))
        self.assertEqual(len(first_ids), len(entities))
        other_entities = []
        await sensor_module.async_setup_entry(hass, second_entry, other_entities.extend)
        self.assertTrue(first_ids.isdisjoint(entity._attr_unique_id for entity in other_entities))
        self.assertIn("test_control_status", first_ids)
        self.assertIn("test_target_temperature", first_ids)
        self.assertIn("test_valve_threshold", first_ids)

    async def test_rapid_demand_updates_coalesce_and_never_switch_on_stale_demand(self):
        controller = self.make_controller()
        entered, release = asyncio.Event(), asyncio.Event()

        async def hold_valve():
            entered.set()
            await release.wait()

        controller.hass.valve_hook = hold_valve
        controller._schedule_evaluation()
        await entered.wait()
        for _ in range(50):
            controller.hass.values["sensor.demand"] = state("0.05")
            controller._async_state_changed(SimpleNamespace(data={
                "old_state": state("0.2"), "new_state": state("0.05")
            }))
        self.assertEqual(controller.hass.created_tasks, 1)
        release.set()
        await controller._evaluation_task
        self.assertEqual(
            [call[2]["value"] for call in controller.hass.calls if call[0] == "number"],
            [20, 5],
        )
        self.assertTrue(all(call[0] != "switch" for call in controller.hass.calls))

    async def test_disabling_during_valve_call_prevents_furnace_command(self):
        controller = self.make_controller()

        async def disable_control():
            await controller.async_set_option(const.CONF_ENABLED, False)

        controller.hass.valve_hook = disable_control
        controller._schedule_evaluation()
        await controller._evaluation_task
        self.assertEqual(controller.status, "disabled")
        self.assertEqual(len(controller.hass.calls), 1)
        self.assertFalse(controller.entry.options[const.CONF_ENABLED])

    async def test_preset_controls_and_sensors_persist_across_restart_and_rename(self):
        controller = self.make_controller(enabled=False)
        preset_select = select_module.PresetSelect(controller, "select", "Preset")
        target = sensor_module.TargetTemperatureSensor(controller, "target", "Target temperature")
        active = sensor_module.ActivePresetSensor(controller, "active", "Active preset")
        temperature = number_module.PresetTemperature(controller, "preset_4")
        await preset_select.async_select_option("Sleep")
        await temperature.async_set_native_value(20.2)
        await controller.async_set_option("preset_4_name", "Night")
        self.assertEqual(preset_select.current_option, "Night")
        self.assertEqual(active.native_value, "Night")
        self.assertEqual(target.native_value, 20.2)
        self.assertEqual(temperature.name, "Night temperature")
        restored = controller_module.ThermostatController(
            controller.hass, controller.entry,
            models.Settings.from_mapping({**controller.entry.data, **controller.entry.options}),
        )
        self.assertEqual(restored.settings.active.name, "Night")
        self.assertEqual(restored.settings.active.temperature, 20.2)
        self.assertEqual(controller.hass.calls, [])
        with self.assertRaises(SimulatedHomeAssistantError):
            await preset_select.async_select_option("Missing")
        with self.assertRaises(SimulatedHomeAssistantError):
            await temperature.async_set_native_value(float("nan"))

    async def test_unload_cancels_owned_work_and_removes_subscriptions(self):
        controller = self.make_controller()
        entered = asyncio.Event()

        async def hold_valve():
            entered.set()
            await asyncio.Event().wait()

        controller.hass.valve_hook = hold_valve
        controller.async_start()
        await entered.wait()
        await controller.async_stop()
        self.assertTrue(all(not subscription.active for subscription in controller.hass.subscriptions))
        self.assertTrue(controller._evaluation_task.cancelled())
        count = len(controller.hass.calls)
        await controller.async_evaluate()
        self.assertEqual(len(controller.hass.calls), count)


if __name__ == "__main__":
    unittest.main()
