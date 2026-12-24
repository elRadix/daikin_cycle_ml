# Recipes

Ready-to-paste automations. Entity ids assume the default device name
(`Daikin Cycle ML`) and an English Home Assistant; on a Dutch or French
install the ids follow the translated names
(`sensor.daikin_cycle_ml_cyclus_status`, ...). Search the entity list by
the end of the id (for example `heating_curve_advice`) when an example
does not match.

More examples:
the [Configuration cookbook](CONFIGURATION.md#6-cookbook).

## Contents

- [Heating-curve advice to your phone](#heating-curve-advice-to-your-phone)
- [Every cycle in the logbook](#every-cycle-in-the-logbook)
- [Daily summary to your phone](#daily-summary-to-your-phone)
- [Monthly report to your phone](#monthly-report-to-your-phone)
- [Alert when ESPAltherma stops updating](#alert-when-espaltherma-stops-updating)
- [Fan coils and zone valves](#fan-coils-and-zone-valves)
- [Energy dashboard](#energy-dashboard)

## Heating-curve advice to your phone

```yaml
alias: "Daikin: heating-curve advice to phone"
mode: single
triggers:
  - trigger: state
    entity_id: sensor.daikin_cycle_ml_heating_curve_advice
    to: ["lower_lwt", "raise_lwt"]
conditions:
  - condition: template
    value_template: >-
      {{ state_attr('sensor.daikin_cycle_ml_heating_curve_advice', 'betrouwbaarheid') | float(0) >= 0.6 }}
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "Heat pump advice"
      message: >-
        {{ state_attr('sensor.daikin_cycle_ml_heating_curve_advice', 'state_label') }}
        · setpoint {{ state_attr('sensor.daikin_cycle_ml_heating_curve_advice', 'huidige_setpoint') }}
        → {{ state_attr('sensor.daikin_cycle_ml_heating_curve_advice', 'doel_setpoint') }} °C
```

`betrouwbaarheid` is the confidence of the advice (0-1).

## Every cycle in the logbook

```yaml
alias: "Daikin: log cycles"
mode: queued
max_exceeded: silent
triggers:
  - trigger: state
    entity_id: sensor.daikin_cycle_ml_last_cycle
actions:
  - action: logbook.log
    data:
      name: "Heat pump cycle"
      message: >-
        {{ state_attr('sensor.daikin_cycle_ml_last_cycle', 'duration_min') }} min
        · quality {{ states('sensor.daikin_cycle_ml_last_cycle') }}
        · ΔT {{ state_attr('sensor.daikin_cycle_ml_last_cycle', 'dt_avg_k') }} K
        · {{ state_attr('sensor.daikin_cycle_ml_last_cycle', 'mode') }}
```

## Daily summary to your phone

The integration can send its own periodic status update (Configure →
Notifications). For a custom message:

```yaml
alias: "Daikin: daily summary"
mode: single
triggers:
  - trigger: time
    at: "22:00:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "Heat pump today"
      message: >-
        {{ states('sensor.daikin_cycle_ml_cycles_today') }} cycles
        · COP {{ states('sensor.daikin_cycle_ml_cop_today') }}
        · heating {{ states('sensor.daikin_cycle_ml_electrical_energy_heating_today') }} kWh
```

## Monthly report to your phone

The sensor `last_month_report` changes once a month, after the night the
month is closed ([Reports](REPORTS.md)):

```yaml
alias: "Daikin: monthly report"
mode: single
triggers:
  - trigger: state
    entity_id: sensor.daikin_cycle_ml_last_month_report
    attribute: period
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "Heat pump {{ state_attr('sensor.daikin_cycle_ml_last_month_report', 'period') }}"
      message: >-
        COP {{ states('sensor.daikin_cycle_ml_last_month_report') }}
        ({{ state_attr('sensor.daikin_cycle_ml_last_month_report', 'cop_vs_last_year_pct') }} % vs last year)
        · {{ state_attr('sensor.daikin_cycle_ml_last_month_report', 'el_kwh') }} kWh
        · {{ state_attr('sensor.daikin_cycle_ml_last_month_report', 'verdict_vs_previous') }}
```

## Alert when ESPAltherma stops updating

```yaml
alias: "Daikin: source stale"
mode: single
triggers:
  - trigger: state
    entity_id: binary_sensor.daikin_cycle_ml_source_stale
    to: "on"
    for: "00:02:00"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "ESPAltherma not updating"
      message: "No new values from the heat pump: check the ESP board."
```

## Fan coils and zone valves

An inverter heat pump cannot make less heat than its minimum. With too few
fans or valves open the water runs too warm, the COP drops and the unit often
stops. DCM does not drive fans or valves; it tells your automation when they
have to do more. This one raises the fan coils until the water is back near
its target:

```yaml
alias: "Fan coils: take up the heat"
mode: restart
triggers:
  - trigger: state
    entity_id: binary_sensor.daikin_cycle_ml_rooms_take_too_little_heat
    to: "on"
actions:
  - repeat:
      while:
        - condition: state
          entity_id: binary_sensor.daikin_cycle_ml_rooms_take_too_little_heat
          state: "on"
      sequence:
        - action: fan.increase_speed
          target:
            entity_id: [fan.living_room, fan.bedroom]
          data:
            percentage_step: 10
        - delay: "00:03:00"
```

For a 0-10 V dimmer use `light.turn_on` with `brightness_step_pct: 10`.

Three more tips for your own fan automation:

- Keep the fans on low while the compressor heats, also in a room that is warm
  enough. Turn them off when `binary_sensor.daikin_cycle_ml_heating_active`
  goes off, not on the room temperature alone.
- With *Room start/stop* on, DCM learns at which room temperature it stops the
  heating. A fan that turns off below it keeps the heat pump running with warm
  water and nowhere to go. Read the temperature with
  `{{ state_attr('sensor.daikin_cycle_ml_control', 'native_control').native_advice.room_stop.stop_c }}`.
- Turn the fans off or low while `defrost_active` or `dhw_active` is on.

## Energy dashboard

The electrical and thermal energy sensors (`..._electrical_energy_heating_today`,
`..._dhw_today`, `..._cooling_today`, `..._total_today`, `..._thermal_energy_*`)
are `total_increasing` and reset at midnight, so the Energy dashboard reads
them directly: **Settings → Dashboards → Energy → Add consumption**. Use a
real power meter as the main source when you have one; these sensors split
it per mode.
