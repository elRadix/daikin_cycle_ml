"""Backend fixtures for offline tests only. Never infer a control from telemetry."""
import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from custom_components.daikin_cycle_ml.engine.native_control_shapes import Quantity, QuantityLimits, Role, Unit
from custom_components.daikin_cycle_ml.engine.native_trim_advice import TrimSample
from tests.native_trim_replay import NOW
from tests.test_1086_nc1_trim_preferences import SELECTED, source
from tests.test_1087_native_mock_gateway_integration import BINDING

V1 = "espaltherma_v1"
V2 = "espaltherma_v2"
P12 = "p1p2"
TARGET = {V2: "number.espaltherma_e2e_lwt_target", P12: "climate.bridge0_lwt_deviation_heating"}
FILES = {V1: "states/espaltherma_v1_standby.json", V2: "states/espaltherma_v2_etvx12s23.json",
         P12: "p1p2/epra12eav3_bridge0.json"}


def capture(backend):
    return json.loads((Path("tests/fixtures") / FILES[backend]).read_text())


def channel(backend, mode):
    """Supply synthetic corroboration, clock and grid. The P1/P2 climate was offline."""
    if backend == V1:
        return None
    data = capture(backend)
    target = TARGET[backend]
    inputs = dict(backend=backend, run_mode=mode, house_settings=False,
                  follow_room_setpoint=False, follow_advice=False, pause_while_learning=True)
    if backend == V2:
        attrs = data["attributes"]
        outdoor = attrs["R1T-Outdoor air temp."]
        water = attrs["LW setpoint (main)"]
        # The captured setpoint is not a writable selector. Supply a separate
        # hypothetical RAM-only target at the configured curve temperature.
        value = 28.4
        unit, role, budget = Unit.CELSIUS, Role.LWT_ABSOLUTE, None
        limits = QuantityLimits(unit, 20, 55, .1)
        inputs.update(esp_target_entity=target, esp_working_memory=True)
    else:
        states = data["states"]
        assert states[target]["state"] == "unavailable"
        value = float(states["sensor.bridge0_lwt_deviation_heating"]["state"])
        water = float(states["sensor.bridge0_lwt_lwt_setpoint"]["state"])
        budget = int(states["number.bridge0_bridge_write_budget"]["state"])
        outdoor = None
        unit, role = Unit.KELVIN_DELTA, Role.LWT_OFFSET
        limits = QuantityLimits(unit, -10, 10, 1)
        inputs.update(offset_entity=target)
    endpoint = replace(BINDING.endpoint, backend=backend, role=role, channel=target,
                       registry_id=backend+"-row", device_id=backend+"-device")
    resource = replace(BINDING.resource, installation_id=backend+"-home", component_id="pump", mutex_group="lwt")
    binding = replace(BINDING, endpoint=endpoint, resource=resource,
                      capability_fingerprint=sha256(repr((endpoint, limits)).encode()).hexdigest())
    selection = replace(SELECTED, binding=binding, target=target, entry_id=backend+"-entry")
    sample = TrimSample(binding, replace(NOW, seconds=20000), replace(NOW, seconds=1),
                        limits, Quantity(value, unit), 20, water, True, False, False, False, False,
                        outdoor_c=outdoor, bridge_budget=budget, ram_only=backend == V2)
    return source(inputs), selection, sample
