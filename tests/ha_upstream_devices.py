"""Host-side device doubles. Execute the pinned upstream code, with no external I/O."""

import ctypes
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import custom_components
from homeassistant.helpers.template import Template

PINS = {
    "P1P2MQTT": "56fa520da628e480125ab091a955b59ac53c95c3",
    "ESPAltherma": "8370a461fb41dc92ab72918554c180c334b0de25",
    "daikin_onecta": "dc31c53823226a28fa588366d0af4187f7c32e50",
}


def source(name):
    root = Path(os.environ["NCO_UPSTREAM"]) / name
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        == PINS[name]
    )
    return root


def compile_host(tmp, root, code):
    lib = tmp / "device.so"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-shared",
            "-fPIC",
            "-I",
            str(root / "include"),
            "-x",
            "c++",
            "-",
            "-o",
            str(lib),
        ],
        input=code,
        text=True,
        check=True,
    )
    return ctypes.CDLL(str(lib))


class Bus:
    """The simulated hydro unit receives a signed tenths command and reports sign/magnitude."""

    limits = (-10, 10, 1)
    baseline = -2

    def __init__(self, tmp):
        root = source("P1P2MQTT") / "examples/P1P2MQTT-bridge"
        assert '#define HA_SW "0.9.58rc34"' in (root / "P1P2_Config.h").read_text()
        text = (root / "P1P2_ParameterConversion.h").read_text()
        assert 'HADEVICE_CLIMATE_TEMPERATURE("S/0/Deviation_Heating", -10, 10, 1)' in text
        assert re.search(r'case +8 : .*"Deviation_Heating".*VALUE_s4abs1c;', text)
        self.command = re.search(
            r'HADEVICE_CLIMATE_TEMPERATURE_COMMAND\("([^"]*E360008[^"]*)"', text
        )[1]
        decoder = re.search(r"int8_t FN_s4abs1c\(.*", text)[0]
        self.lib = compile_host(
            tmp,
            root,
            "#include <stdint.h>\n"
            + decoder
            + '\nextern "C" int read_bus(uint8_t b) {return FN_s4abs1c(&b);}',
        )
        self.manual(self.baseline)

    def manual(self, value):
        assert -10 <= value <= 10 and int(value) == value
        self.payload = abs(int(value)) | (16 if value < 0 else 0)

    async def write(self, hass, value):
        frame = Template(self.command, hass).async_render({"value": value}, parse_result=False)
        assert frame.startswith("E360008") and len(frame) == 11
        self.manual(int.from_bytes(bytes.fromhex(frame[7:]), "big", signed=True) / 10)

    async def read(self):
        return self.lib.read_bus(self.payload)


class Ram:
    """Execute the actual RAM-only controller against the upstream FakeUnit."""

    baseline = 29

    def __init__(self, tmp):
        root = source("ESPAltherma")
        fixture = (root / "test/test_control/test_control.cpp").read_text().split("void setUp()")[0]
        self.lib = compile_host(
            tmp,
            root,
            fixture.replace("#include <unity.h>", "#include <math.h>")
            + """
static CurveControl ctl = fresh(CONTROL_LWT);
static unsigned long now = 1000;
extern "C" int init_unit() {
    unit.reset();
    ctl.ramOnly = true;
    return ctl.identify(now) ? ctl.minTarget * 100 + ctl.maxTarget : 0;
}
extern "C" void manual(int v) {
    unit.setWord(0x18BA, v << 8);
    unit.setWord(0x187C, v << 8);
}
extern "C" int adjust(int v) {
    ctl.request(v);
    ctl.tick(now += 1000);
    ctl.tick(now += CONTROL_SAVE_DELAY_MS + CONTROL_SAVE_INTERVAL_MS);
    return unit.memoryWrites + unit.badWrites;
}
extern "C" int poll_ram() {
    return unit.word(0x18BA) == unit.word(0x187C) ? unit.word(0x187C) >> 8 : -1;
}
""",
        )
        self.limits = (*divmod(self.lib.init_unit(), 100), 1)
        assert self.limits == (29, 55, 1), self.limits
        self.manual(self.baseline)

    def manual(self, value):
        self.lib.manual(int(value))

    async def write(self, hass, value):
        assert int(value) == value and self.lib.adjust(int(value)) == 0

    async def read(self):
        return self.lib.poll_ram()


class Cloud:
    """Use the Onecta number and client with a separate in-memory HTTP resource."""

    baseline = -2

    def __init__(self, tmp):
        root = source("daikin_onecta")
        custom_components.__path__.append(str(root / "custom_components"))
        from daikin_onecta.client import OnectaClient

        from custom_components.daikin_onecta import number

        self.number = number
        self.data = json.loads((root / "tests/fixtures/altherma.json").read_text())
        self.device = self.data[0]
        self.point = next(p for p in self.device["managementPoints"] if "temperatureControl" in p)
        self.point["operationMode"]["value"] = "heating"
        self.path = "/operationModes/heating/setpoints/leavingWaterOffset"
        self.url = (
            f"/v1/gateway-devices/{self.device['_id']}/management-points/"
            f"{self.point['embeddedId']}/characteristics/temperatureControl"
        )
        self.client = OnectaClient(None, None)
        self.client._request = self.request
        self.manual(self.baseline)

    def manual(self, value):
        self.point["temperatureControl"]["value"]["operationModes"]["heating"]["setpoints"][
            "leavingWaterOffset"
        ]["value"] = value

    async def request(self, method, url, **kw):
        if method == "GET":
            assert url == "/v1/gateway-devices"
            return json.loads(json.dumps(self.data))
        assert method == "PATCH" and url == self.url and kw["json_data"]["path"] == self.path
        self.manual(kw["json_data"]["value"])
        return None

    async def execute(self, command):
        await command(self.client)
        return True

    async def write(self, hass, value):
        await self.entity.async_set_native_value(value)

    async def read(self):
        gateway = (await self.client.get_gateway_devices())[0]
        coordinator = SimpleNamespace(
            data={gateway.id: gateway},
            async_execute_command=self.execute,
            async_update_listeners=lambda: None,
        )
        n = self.number
        self.entity = n.DaikinSetpointNumber(
            gateway,
            coordinator,
            self.point["embeddedId"],
            n.LEAVING_WATER_OFFSET,
            n.LEAVING_WATER_OFFSET_DESCRIPTION,
        )
        self.limits = (
            self.entity.native_min_value,
            self.entity.native_max_value,
            self.entity.native_step,
        )
        assert (
            self.entity.device_class == "temperature_delta"
            and self.entity.native_unit_of_measurement == "°C"
        )
        return self.entity.native_value


class CloudTank(Cloud):
    """Keep the upstream Onecta entity and typed client, with a separate polled resource."""

    def __init__(self, tmp):
        super().__init__(tmp)
        self.tank = next(p for p in self.device["managementPoints"] if "powerfulMode" in p and
                         p["embeddedId"] == "domesticHotWaterTank")
        self.boost_url = (
            f"/v1/gateway-devices/{self.device['_id']}/management-points/"
            f"{self.tank['embeddedId']}/characteristics/powerfulMode"
        )

    async def request(self, method, url, **kw):
        if method == "GET":
            return await super().request(method, url, **kw)
        assert method == "PATCH" and url == self.boost_url
        assert kw["json_data"]["value"] in ("off", "on")
        self.tank["powerfulMode"]["value"] = kw["json_data"]["value"]

    async def poll(self):
        from custom_components.daikin_onecta.water_heater import DaikinWaterTank

        gateway = (await self.client.get_gateway_devices())[0]
        coordinator = SimpleNamespace(
            data={gateway.id: gateway},
            async_execute_command=self.execute,
            async_update_listeners=lambda: None,
        )
        self.entity = DaikinWaterTank(gateway, coordinator, self.tank["embeddedId"])
        assert {"heat_pump", "performance"} <= set(self.entity.operation_list)
        assert self.tank["onOffMode"]["value"] == "on"
        return self.entity.current_operation

    async def apply(self, call):
        assert call.domain == "water_heater" and call.service == "set_operation_mode"
        await self.entity.async_set_operation_mode(call.data["operation_mode"])
        return await self.poll()


class BusTank:
    """Check both upstream discovery payloads and simulate a separate bus mode report."""

    def __init__(self, tmp):
        root = source("P1P2MQTT") / "examples/P1P2MQTT-bridge"
        text = (root / "P1P2_ParameterConversion.h").read_text()
        block = text.split('KEY("DHW_Boost");', 1)[1].split("VALUE_flag8;", 1)[0]
        assert "HADEVICE_SWITCH;" in block and "Control_Function" in block
        self.commands = re.search(r'HADEVICE_SWITCH_PAYLOADS\("([^"]+)", "([^"]+)"\)', block).groups()
        self.status = 0

    async def poll(self):
        return "on" if self.status & 2 else "off"

    async def apply(self, call):
        assert call.domain == "switch" and call.service in ("turn_off", "turn_on")
        on = call.service == "turn_on"
        assert self.commands[int(on)] == ("E35004801 35004601" if on else "E35004800 35004600")
        self.status = 2 if on else 0
        return await self.poll()
