# Planner — native card

A native card of **Daikin Cycle ML**: `type: custom:daikin-planner-card`.
**Today on one time axis**: what electricity costs each hour, when your
panels give power, the outdoor and hot-water tank temperature, when the
heat pump ran, and the plan for the rest of the day: hot water heated in a
cheaper hour, the house pre-heated while power is cheap and left to coast
through the dear hours. Every planned action says why, what it saves and
what it does to the room. Tabs adapt to available data: **Today**, **Plan**,
**Hot water**, **Savings**, **Advice log** and **Settings**. Advice only: the integration does not switch
anything (the *Advice only* badge in the header). The integration
serves the card itself: nothing to install, no YAML to paste.

**[Installation](#installation)** · **[Options](#options)** · **[Reading the timeline](#reading-the-timeline)** · **[The tabs](#the-tabs)** · **[Where the numbers come from](#where-the-numbers-come-from)** · **[Troubleshooting](#troubleshooting)**

The sensor behind the card: [`plan`](../../../docs/ENTITIES.md#plan).

[CHANGELOG](CHANGELOG.md) · [All cards](../../README.md)

![Tab tour](tabs.gif)

| Today (phone) | Today on a wide card (dark, Dutch) | Plan |
|---|---|---|
| [<img src="preview.png" width="200" alt="Today tab">](preview.png) | [<img src="screenshot-dark.png" width="200" alt="Today, wide, dark">](screenshot-dark.png) | [<img src="screenshot-plan.png" width="200" alt="Plan tab">](screenshot-plan.png) |

---

## Why

A heat pump bill depends as much on *when* it runs as on how well. With a
dynamic tariff or solar panels, the same heat costs very different amounts
at different hours. The card shows the whole day at a glance so you see the
cheap and dear hours, what the heat pump did, and what the plan would move.

## Installation

1. Update Daikin Cycle ML (Settings → Marketplace) and restart Home Assistant.
2. Refresh the browser once.
3. **Edit dashboard → + Add card**, search **Daikin Cycle ML · Planner**.

Or in YAML:

    type: custom:daikin-planner-card

The plan is made within 15 minutes of the start and then every 15 minutes.

## Options

| Option | Default | Meaning |
|---|---|---|
| `default_tab` | `today` | `today`, `plan`, `water` (Hot water), `savings`, `advice` or `settings`; `actions` from 1.x opens Plan |
| `title` | Planner | Card title |
| `device_id` | first heat pump | The heat pump device, when you have several |
| `language` | Home Assistant | `en`, `nl`, `fr` or `it` |

## Reading the timeline

All lanes share one time axis, midnight to midnight (23 or 25 hours on the
day the clocks change). The dashed **now** line splits the day: before it
everything is **measured** (solid lines, faded bars); after it the
**forecast and the plan** (dashed lines, full colour). Lanes without data
are left out.

| Lane | Shows |
|---|---|
| Price | The import price per hour; green = the cheapest third of today's range, red = the dearest third, grey = in between. No colours when the day's prices hardly differ (a fixed tariff). |
| Solar | The solar forecast of the Energy dashboard (kW per hour); inside it, in green, the spare solar the house and the battery do not need ([#641](https://github.com/elRadix/daikin_cycle_ml/issues/641)) |
| Outside | Measured outdoor temperature, then the weather forecast (aligned to your own outdoor sensor) |
| Tank | Measured hot-water tank temperature, then the planned curve: standing loss until the planned reheat, then its usual top temperature |
| Heat pump | The heat planner's power per hour for the house |
| Runs | Today's compressor runs: orange heating, purple hot water, a light-blue top edge for a defrost |
| Plan | Hot water (purple), pre-heat (orange-red), coast (indigo) and the solar boost window (green, #641) |

**Tap any hour** for its values: price and level, sun, outdoor temperature
(measured or forecast), tank, planned heat pump power, planned room
temperature, runs and plan. Tap again or × to close.

## The tabs

- **Today**: the **next recommendation** first (time, what to do, why, the
  modelled saving and what it does to the room), four tiles (the room with
  its target and the plan's band, today's modelled saving, the price now
  and its level, solar now with today's peak), a compact **price chart**
  with the now line and the cheapest and dearest windows still ahead
  (negative prices below the zero line), the **upcoming actions** (four,
  then *+n more* opens Plan), the **detailed timeline** (folded on a phone,
  open on a wide card), what the heat pump's electricity cost on the last
  finished day against the same kWh at its usual hours, and what the house
  plan costs against keeping the room flat. The header warns when the plan
  is more than an hour old.
- **Plan**: one card per action in time order: kind and time, *modelled*
  or *past*, the reason, the saving (red when it costs money), the effect
  on the room and, folded out, the price, outside temperature, sun, the
  usual time and the basis. Above it the cheap, dear, sunny (1 kW and more)
  and mild hours (above your turnover point: the heat pump will cycle more).
- **Hot water** (when a tank reports, #651): the beta [comfort preview](../../../docs/design/hot-water-comfort-beta.md)
  shows the estimated tank reserve, the next reheat and a timeline with observed
  draws and planned events. Today's draws and standing loss sit below it. The
  temperature chart is in Details with the usual schedule and weekly pattern.
  See [Preview extra hot water](#preview-extra-hot-water) for the one-tap button.
  The preview is Advice only. The detailed view keeps the tank reading and its setpoint
  (from ESPAltherma, the Onecta water heater or the highest temperature a
  reheat reached), hot water drawn today in kWh and litres at 40 °C, the
  standing loss, and the temperature your largest draw of the week needs.
  The advice says whether the setpoint can go lower (with the kWh a week
  and the euros a month) or must go up, and names a scheduled reheat that
  comes long after a big draw. The next **boost** of the Smart hot water
  blueprint (#642) shows its outdoor temperature and COP against the usual
  reheat, or why none is planned, and the next reheat with the temperature
  it heats the tank to. Then the **hot-water schedule** as Daikin Onecta
  has it (one bar per weekday: Comfort, Eco, Off; today outlined) with a
  blue marker where a blueprint changed the hot water in the last 7 days,
  and the list of those **changes by blueprints** (what, old -> new, why,
  "still held"). Below: today's tank curve with the draws
  (blue marks) and the modelled tank after now (dashed), today's draws, the
  **weekly pattern** (each row a weekday, each cell half an hour, darker =
  hot water more often; kWh a day on the right; from the first week on), and
  a read-only **Safety** section with the disinfection check (when the tank
  was last at 60 °C or more). The card never changes a setpoint.
- **Savings**: a week / month / year switch over the **measured** cost of
  the heat pump's electricity (cost, kWh, the price paid) against the same
  kWh at its usual hours, with the difference and how many days were
  compared; today's **modelled** chances (pre-heat and coast, hot water
  moves), kept apart from the measured cost; and what each blueprint saved
  or cost per week, month, season and in total, from the control ledger.
  The separate **Potential, not measured** line can appear when the solar
  sensor reports exported solar that a boost could have used. It is not
  added to the ledger or converted to a cost saving.
- **Advice log**: the latest 30 recommendations from the selected heat
  pump (up to 35 days). It shows whether a recommendation was followed,
  dismissed, replaced, or expired; expected figures, when supplied, are
  estimates. The outcome shows whether readings supported the advice,
  not how much was saved. No recommendations means no tab. Apply and
  Dismiss remain in the Efficiency card's Control tab.
- **Settings**: the planner's own settings, grouped: comfort or savings,
  electricity price (sensors and the price formula), solar and battery,
  grid peak, hot water and sensors, with the same labels, help and ranges
  as Configure → Energy. A **comfort profile** sets how far the plan may
  pre-heat above and coast below the room target:

  | Profile | Pre-heat | Coast |
  |---|---|---|
  | Maximum comfort | 0.5 K | 0 K |
  | Balanced (default) | 1 K | 0.5 K |
  | Maximum savings | 2 K | 1 K |
  | Custom | your values | your values |

  Pre-heat and coast are sliders; the room band now and after saving is
  shown while you move them. Every other field is checked as you leave it
  (number, range, step; an entity of the right kind that exists), and a
  wrong value is named under its field: Save then sends nothing. Changes
  stay a draft until **Save**; **Cancel** drops them; **Reset to defaults**
  only fills the form. After Save the form is held until the reloaded
  integration reports the saved values (*Saved* or, after about 15 s, a
  note to check again later). Only an administrator can save; other users
  see the values in use. The capacity
  limit is information only, and the hot-water setpoint and the legionella
  cycle stay with the heat pump.
- **⚙ Checks and diagnostics** (the button at the bottom; the other native
  cards call it Setup): the data the card uses, the rules it judges by and
  links to the documentation and the diagnostics. The energy inputs come
  first: the import price, the feed-in price, the solar forecast and the
  hot-water tank, each with where it was found (the Energy dashboard, a
  price integration such as Nord Pool, the model code or your own setting
  in Configure → Energy). Its settings section opens the **Settings** tab
  (one place to change them), or open the Energy dashboard settings and
  Configure → Energy from the two links.
  **Re-scan** (an administrator) searches the energy inputs again, for
  example after you added a price to the Energy dashboard.
- **Badges** next to the gear: who controls the heat pump, and the
  measured saving against your own baseline (*📉 −8 % energy this month*,
  only at medium or high confidence; #639).
  The third, *☀ 42 % green this month*, is the share of the heat pump's
  electricity from your own solar (#641).

## Preview extra hot water

In **Planner → Hot water → Extra hot water**, tap **Find the best time**.
There is no time picker. The Planner checks whether extra heat is useful
before the next expected need and compares trustworthy spare solar with
expected heat-pump efficiency. It gives you a proposed start, an estimated
ready-by time, a suggested tank target and the reason it chose the slot.
If the tank already has enough reserve, the usual reheat is sufficient,
or the data cannot support a suggestion, it explains why instead.

[<img src="screenshot-extra-hot-water-preview.png" width="370" alt="Extra Hot Water panel after tapping Find the best time: suggested start 13:00, ready by 14:00, target 49.5 °C, and no reheat queued">](screenshot-extra-hot-water-preview.png)

*Example from the beta preview using synthetic data. Spare solar after
household and battery needs is the reason for the suggested slot.*

**Preview only:** The button is for Home Assistant administrators. Tapping
does not queue or start a boost, change the normal schedule or tank setting,
or alter disinfection. The time shown is a suggestion, not a scheduled
start. Scheduling and cancellation are tracked separately in [#894](https://github.com/elRadix/daikin_cycle_ml/issues/894).


## Where the numbers come from

- **Hot water**: each usual reheat (from your Onecta schedule or learned
  from your hot-water runs) may move to the cheapest of the 6 hours before
  it, never later. Cost = heat / COP at the outdoor temperature x price;
  heating earlier adds the tank's measured standing loss; an hour where the
  sun covers the heat pump counts at your export price.
- **Pre-heat and coast**: the heat planner (ported from EMHASS, see
  [ML](../../../docs/ML.md)) on your measured heat loss and the heat storage
  learned from night cooling finds the cheapest way through the day with
  the room within the band of the Settings tab (default 0.5 °C below
  and 1 °C above your setpoint; `plan_preheat_k` / `plan_coast_k`), against
  holding it flat. Shown when it saves at least 2 %.
- **Cost of the last finished day**: the heat pump meter's hourly
  statistics x each hour's price (with your price formula). *Usual hours*
  = the hourly shape of the 28 days before; the saving is shown only when
  the price changes during the day. From `heat_cost_total` (`tariff`).
- Every saving is **modelled**: worked out from your own measurements and
  today's prices, not yet measured afterwards. The Savings tab shows what
  blueprints really saved.

## Troubleshooting

| You see | Do this |
|---|---|
| "The plan sensor was not found" | Update the integration and restart Home Assistant. |
| No colours in the price lane | Add your tariff or price sensor in Settings → Dashboards → Energy (electricity grid). A fixed tariff has no cheap or dear hours. |
| No sun lane | Add a solar forecast (Forecast.Solar, Solcast) in the Energy dashboard. |
| Only the hot-water action, no pre-heat | The house plan needs the measured heat loss (14 steady days) and the heat storage learned from 3 nights (a room sensor). |
| No outdoor forecast | Set a weather entity in Configure → Home profile. |
