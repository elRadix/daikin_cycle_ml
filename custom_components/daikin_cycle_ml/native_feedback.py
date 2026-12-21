"""Receive independently attested feedback through a commissioned HA sensor."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .engine.native_control_contracts import MonotonicStamp, Unit
from .engine.native_heat_plan import Frame
from .engine.native_trim_preferences import TrimSelection
from .native_execution import Feedback, Request, ReturnPermit, Selection
from .native_journal import Record
from .native_migration import Commission
from .native_planning import Delivery


@dataclass(frozen=True)
class SensorCommission:
    """Bind the attestation to a specific HA observation, never to the service result.

    Only a trusted backend can establish independence and correlate a packet
    with a command. HA state, timestamps and context alone cannot do this.
    """

    hass: HomeAssistant
    authority: Commission
    sensor: str
    registry_id: str
    device_id: str
    config_entry_id: str
    attest: Callable[[State], Feedback | None]
    dispatching: Callable[[str], None] | None = None

    def _live(self) -> State | None:
        row = er.async_get(self.hass).async_get(self.sensor)
        state = self.hass.states.get(self.sensor)
        if (not row or row.disabled_by or not self.device_id or not self.config_entry_id
                or (row.id, row.device_id, row.config_entry_id) != (self.registry_id, self.device_id, self.config_entry_id)
                or not state or state.domain != "sensor" or state.state in ("unknown", "unavailable")):
            return None
        return state

    def reading(self) -> Feedback | None:
        state = self._live()
        if state is None:
            return None
        packet = self.attest(state)
        if packet is None or packet != self.authority.reading():
            return None
        expected = {Unit.CELSIUS: "°C", Unit.KELVIN_DELTA: "K"}.get(packet.value.unit)
        try:
            observed = float(state.state)
        except ValueError:
            return None
        reported = state.attributes.get("unit_of_measurement")
        if expected == "K" and reported == "°C":
            from .native_p1p2 import celsius_delta

            if celsius_delta(self.hass, self.authority.selection().target, self.sensor):
                reported = "K"
        if not expected or reported != expected or observed != packet.value.magnitude:
            return None
        return packet

    def authorized(self, row: Record) -> bool:
        return self._live() is not None and self.authority.authorized(row)

    def now(self) -> MonotonicStamp:
        return self.authority.now()

    def select(self) -> Selection | None:
        return self.authority.select()

    def release(self) -> ReturnPermit | None:
        return self.authority.release()

    def request(self) -> Request | None:
        return self.authority.request()

    def selection(self) -> TrimSelection:
        return self.authority.selection()

    def rollback(self) -> bool:
        return self.authority.rollback()

    def delivery(self, frame: Frame, now: float) -> Delivery | None:
        return self.authority.delivery(frame, now)
