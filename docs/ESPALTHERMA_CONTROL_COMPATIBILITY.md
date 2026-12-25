# ESPAltherma v2 control compatibility

The [performance datasheets](../custom_components/daikin_cycle_ml/data/datasheets.json)
do not certify control support. For split units, join the outdoor model to the
actual indoor unit using Daikin's pairing information, then check the hydro
board software in ESPAltherma. The
[board catalogue](https://github.com/raomin/ESPAltherma/blob/d3ac89fe3a645a58c79ea2fb9980742c1d5e1ecc/data/as_numbers.json)
and [firmware control table](https://github.com/raomin/ESPAltherma/blob/d3ac89fe3a645a58c79ea2fb9980742c1d5e1ecc/include/control.h#L113-L402)
below are pinned to the released ESPAltherma 2.0.0 (#1647). Mapped does not mean tested
on every unit. Upstream has not written to a 66F2 or 9652 unit yet.

| Hydro software | Main-zone leaving water and DHW targets | Power-cap writes | Active cap readback |
| --- | --- | --- | --- |
| 18002904, 17014002, 20002203, 22009C02 | Mapped | Upstream reports a write on hardware | Mapped |
| 17014006, 17019A04, 20007903, 20007904, 20017701, 20017702, 20017704, 20017705, 76F2 | Mapped | Mapped; do not assume field-tested | Mapped |
| 20002202, 20007902, 9051 (also displayed as 5190) | Mapped | Mapped | Not mapped |
| 17014004, 66F2, 9652 | Mapped | Not mapped | Not mapped |
| 19016505, 23015103 | Not mapped; meter/counters only | Not mapped | Not mapped |

Cooling target is mapped for 20002203 and 20017704; additional-zone heating
target is mapped for 20002203. Temperature target support still depends on the
zone's weather-dependent mode. See the [firmware control guide](https://github.com/raomin/ESPAltherma/blob/d3ac89fe3a645a58c79ea2fb9980742c1d5e1ecc/doc/control.md).

Examples:

- EBLA09DA3W1 is an exact monobloc match for 20002203 in the board catalogue.
- Daikin [pairs ETVX12S23EJ6V with EPRA12EAV3](https://www.daikin.be/nl_be/producten/product.table.html/ETVX12E6V---EPRA08-12EV.html);
  the indoor model is listed for board 1708873, suffix 33, revision F,
  software 20007904. The outdoor model alone does not identify a board.
- ETBH16EF9W7 with EPRA14DAW17 is a published pairing; the catalogue maps
  that indoor variant to 20017705.

## Power limit in Daikin Cycle ML

Enable **Power limit from Home Assistant and this page** in ESPAltherma's
Experimental settings. MQTT discovery publishes the number when firmware
identification succeeds. Daikin Cycle ML checks the live number, published
unit and range, and installed MQTT device against the selected telemetry
source. It does not infer a live capability from the static table. If the
telemetry and number cannot be linked to one device, the guard does not start
a power-limit hold.

The Planner can report that the cap may be blocking heat. The warning uses
the firmware's boolean status and does not change or release any cap.
ESPAltherma requires the indoor thermostat and compressor-frequency readings
for that status. An absent status is not proof that the cap is safe.

The Mild-weather turnover guard requires opt-in, valid settings in the
firmware's **kW or A** unit, and no existing installer or user cap when making
a new hold. Its existing normal-value release sets another cap; it is not the
same as switching the cap off. The temperature-target timeout does not
apply to the power cap. The firmware's **Power limit on** switch is what
restores the original installer settings when switched off. Start in advice
mode and verify actual equipment behavior separately.
