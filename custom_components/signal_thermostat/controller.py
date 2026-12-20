"""Demand-driven hardware control and shared entity state."""

import asyncio
from collections import deque
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)

from .const import DOMAIN
from .models import (
    ControlError, Settings, SettingsError, control_plan_for_demand, demand_percentage,
    finite_number,
)

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import Event, HomeAssistant

_LOGGER = logging.getLogger(__name__)


class ThermostatController:
    """One independently configured thermostat; no physical actions while disabled."""

    def __init__(self, hass: "HomeAssistant", entry: "ConfigEntry", settings: Settings) -> None:
        self.hass = hass
        self.entry = entry
        self.settings = settings
        self.update_signal = f"{DOMAIN}_{entry.entry_id}_updated"
        self.error: str | None = None
        self.status = "disabled" if not settings.enabled else "waiting"
        self.demand_percent: float | None = None
        self._lock = asyncio.Lock()
        self._evaluation_task: asyncio.Task[None] | None = None
        self._pending = False
        self._unsubscribers: list[Callable[[], None]] = []
        self._state_unsubscribe: Callable[[], None] | None = None
        self._stopped = True
        self._demand_samples: deque[float] = deque(maxlen=settings.average_samples)
        self._sampled_signal: str | None = None
        self._sample_revision = 0
        self._reset_demand_samples()

    def async_start(self) -> None:
        self._stopped = False
        self._subscribe_states()
        self._reset_demand_samples()
        self._unsubscribers.append(
            async_track_time_interval(self.hass, self._async_tick, timedelta(seconds=10))
        )
        if self.hass.is_running:
            self._schedule_evaluation()
        else:
            self._unsubscribers.append(
                self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, self._async_tick)
            )

    def _subscribe_states(self) -> None:
        if self._state_unsubscribe is not None:
            self._state_unsubscribe()
        self._state_unsubscribe = async_track_state_change_event(
            self.hass,
            [self.settings.signal, self.settings.trv, self.settings.furnace],
            self._async_state_changed,
        )

    @callback
    def _async_state_changed(self, event: "Event") -> None:
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if old is None or new is None or old.state != new.state:
            if event.data.get("entity_id") == self.settings.signal:
                self._record_demand(new.state if new is not None else None)
            self._schedule_evaluation()

    def _record_demand(self, signal: str | None) -> None:
        self._sample_revision += 1
        self._sampled_signal = signal
        try:
            demand = demand_percentage(signal, self.settings.scale)
        except ControlError:
            self._demand_samples.clear()
        else:
            self._demand_samples.append(demand)

    def _reset_demand_samples(self) -> None:
        self._demand_samples = deque(maxlen=self.settings.average_samples)
        signal = self.hass.states.get(self.settings.signal)
        self._record_demand(signal.state if signal is not None else None)

    def _current_demand(self) -> float:
        signal = self.hass.states.get(self.settings.signal)
        raw = signal.state if signal is not None else None
        demand = demand_percentage(raw, self.settings.scale)
        if self.settings.average_samples == 1:
            return demand
        if raw != self._sampled_signal or not self._demand_samples:
            raise ControlError("Demand signal is awaiting a filter update")
        return sum(self._demand_samples) / len(self._demand_samples)

    @property
    def filtered_demand(self) -> float | None:
        try:
            return self._current_demand()
        except ControlError:
            return None

    @callback
    def _async_tick(self, _event: Any) -> None:
        self._schedule_evaluation()

    @callback
    def _schedule_evaluation(self) -> None:
        if self._stopped or not self.hass.is_running:
            return
        self._pending = True
        if self._evaluation_task is None or self._evaluation_task.done():
            self._evaluation_task = self.hass.async_create_task(self._async_run_pending())

    async def _async_run_pending(self) -> None:
        while self._pending and not self._stopped:
            self._pending = False
            await self.async_evaluate()

    @callback
    def async_apply_settings(self, settings: Settings) -> None:
        old = self.settings
        self.settings = settings
        if (old.signal, old.scale, old.average_samples) != (
            settings.signal, settings.scale, settings.average_samples
        ):
            self._reset_demand_samples()
        if (old.signal, old.trv, old.furnace) != (settings.signal, settings.trv, settings.furnace):
            if not self._stopped:
                self._subscribe_states()
        async_dispatcher_send(self.hass, self.update_signal)
        if any(getattr(old, field) != getattr(settings, field) for field in (
            "signal", "trv", "furnace", "scale", "threshold", "average_samples",
            "reduce_valve_actuation",
            "minimum_on_minutes", "minimum_off_minutes", "enabled",
        )):
            self._schedule_evaluation()

    async def async_set_option(self, key: str, value: Any) -> None:
        options = {**self.entry.options, key: value}
        try:
            settings = Settings.from_mapping({**self.entry.data, **options})
        except SettingsError as err:
            raise HomeAssistantError(str(err)) from err
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self.async_apply_settings(settings)

    def _clear_error(self) -> None:
        if self.error is not None:
            _LOGGER.info("%s control recovered", self.settings.name)
        self.error = None

    async def async_evaluate(self) -> None:
        async with self._lock:
            if self._stopped or not self.hass.is_running:
                return
            settings = self.settings
            if not settings.enabled:
                self._clear_error()
                self.status = "disabled"
                self.demand_percent = None
                async_dispatcher_send(self.hass, self.update_signal)
                return
            try:
                signal = self.hass.states.get(settings.signal)
                trv = self.hass.states.get(settings.trv)
                furnace = self.hass.states.get(settings.furnace)
                if signal is None or trv is None or furnace is None:
                    raise ControlError("A configured control entity is missing")
                elapsed = (datetime.now(timezone.utc) - furnace.last_changed).total_seconds()
                demand = self._current_demand()
                revision = self._sample_revision
                plan = control_plan_for_demand(settings, demand, furnace.state, elapsed)
                trv_value = finite_number(trv.state, "TRV valve opening")
                trv_min = finite_number(trv.attributes.get("min"), "TRV minimum")
                trv_max = finite_number(trv.attributes.get("max"), "TRV maximum")
                if not trv_min <= plan.demand_percent <= trv_max:
                    raise ControlError("Demand is outside the TRV's supported range")
                self.demand_percent = plan.demand_percent
                if (
                    trv_value != plan.demand_percent
                    and (not settings.reduce_valve_actuation or demand > settings.threshold)
                ):
                    await self.hass.services.async_call(
                        "number", "set_value",
                        {"entity_id": settings.trv, "value": plan.demand_percent},
                        blocking=True,
                    )
                # Never switch the furnace using demand or settings changed during a valve call.
                latest_signal = self.hass.states.get(settings.signal)
                if (
                    self._stopped or self.settings != settings
                    or latest_signal is None or latest_signal.state != signal.state
                    or self._sample_revision != revision
                ):
                    self._clear_error()
                    self.status = "waiting"
                    return
                furnace = self.hass.states.get(settings.furnace)
                if furnace is None:
                    raise ControlError("Furnace switch is missing")
                elapsed = (datetime.now(timezone.utc) - furnace.last_changed).total_seconds()
                plan = control_plan_for_demand(settings, demand, furnace.state, elapsed)
                if plan.furnace_on is not None:
                    await self.hass.services.async_call(
                        "switch", "turn_on" if plan.furnace_on else "turn_off",
                        {"entity_id": settings.furnace}, blocking=True,
                    )
                waiting = (
                    plan.furnace_on is None
                    and (plan.demand_percent > settings.threshold) != (furnace.state == "on")
                )
                self._clear_error()
                self.status = "waiting" if waiting else "ready"
            except (ControlError, HomeAssistantError) as err:
                message = str(err)
                if message != self.error:
                    _LOGGER.error("%s: %s", settings.name, message)
                self.error = message
                self.status = "error"
            finally:
                async_dispatcher_send(self.hass, self.update_signal)

    async def async_stop(self) -> None:
        self._stopped = True
        if self._state_unsubscribe is not None:
            self._state_unsubscribe()
            self._state_unsubscribe = None
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()
        self._pending = False
        task = self._evaluation_task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # Event-triggered evaluations also finish before unload returns.
        async with self._lock:
            pass
