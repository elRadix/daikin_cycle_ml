# Dashboard cards

Two kinds of cards show what Daikin Cycle ML measures.

| | Native cards | YAML cards |
|---|---|---|
| Install | Nothing: served by the integration | Three frontend cards from the Marketplace, then paste the YAML |
| Updates | With every release | Re-paste the YAML after an update |
| Settings | Visual editor | `variables:` in the YAML |
| Languages | English, Dutch, French, Italian, German, Polish | English, Dutch, French, German, Polish |
| Several heat pumps | Choose one in the editor | One heat pump |

**Start with the native cards.** The YAML cards stay available for custom
dashboards and for the few things only they show.

**[Native cards](#native-cards)** · **[YAML cards](#yaml-cards)** · **[Which card replaces which](#which-card-replaces-which)** · **[Troubleshooting](#troubleshooting)** · **[Adding a card](#adding-a-card)**

---

## Native cards

In **Planner**, Today summarizes the current recommendation, Plan explains
the reasons and alternatives without authorising a write, and Hot water separates measured tank temperature from reserve estimates and the regular reheat schedule. Logbook is available when the selected heat pump has recent activity. Savings
separates modelled opportunities from the control ledger. [Add Planner](cards/daikin-planner-card/README.md#installation)
to view recommendations. **Control** lets administrators [review and authorize equipment changes](../docs/CONTROL.md).


| Daily summary | Efficiency | Performance | Reports | Building | Planner |
|---|---|---|---|---|---|
| [<img src="cards/daikin-daily-summary-card/showcase.gif" width="200" alt="Daily summary card">](cards/daikin-daily-summary-card/README.md) | [<img src="cards/daikin-efficiency-card/thumb-control.png" width="200" alt="Efficiency Control card with read-only heat-arrival context">](cards/daikin-efficiency-card/README.md) | [<img src="cards/daikin-performance-card/preview.png" width="200" alt="Performance card">](cards/daikin-performance-card/README.md) | [<img src="cards/daikin-reports-card/tabs.gif" width="200" alt="Reports card">](cards/daikin-reports-card/README.md) | [<img src="cards/daikin-building-card/screenshot-overview.png" width="200" alt="Building Overview card showing heated area and heat-loss evidence">](cards/daikin-building-card/README.md) | [<img src="cards/daikin-planner-card/preview.png" width="200" alt="Current Planner Today card">](cards/daikin-planner-card/README.md) |
| `custom:daikin-daily-summary-card` | `custom:daikin-efficiency-card` | `custom:daikin-performance-card` | `custom:daikin-reports-card` | `custom:daikin-building-card` | `custom:daikin-planner-card` |
| Today's run, cycles, quality, COP, backup heater, defrosts and alerts; 7 / 15 / 30-day tabs; tap a day for details | Live COP, water temperatures, compressor, flow and ΔT; COP per hour and against the datasheet; SPF; heating curve and advice; every graph says good / watch / act | Heat output, compressor speed and power against your model's limits at today's conditions; your model profile | Week, month, year and heating-season reports per mode, compared with the previous period or last year at the same weather; a verdict per metric | Heat loss of the house, peak load, W/m², degree days and the home profile | Recommendations, native control with nine functions, price and solar windows, and the hot-water tank and reheat schedule |
| [Documentation](cards/daikin-daily-summary-card/README.md) · [Changelog](cards/daikin-daily-summary-card/CHANGELOG.md) | [Documentation](cards/daikin-efficiency-card/README.md) · [Changelog](cards/daikin-efficiency-card/CHANGELOG.md) | [Documentation](cards/daikin-performance-card/README.md) · [Changelog](cards/daikin-performance-card/CHANGELOG.md) | [Documentation](cards/daikin-reports-card/README.md) · [Changelog](cards/daikin-reports-card/CHANGELOG.md) | [Documentation](cards/daikin-building-card/README.md) · [Changelog](cards/daikin-building-card/CHANGELOG.md) | [Documentation](cards/daikin-planner-card/README.md) · [Changelog](cards/daikin-planner-card/CHANGELOG.md) |

All six:

- appear in the **card picker** and have a **visual editor**;
- follow the Home Assistant language (or a forced one) and theme, dark
  mode included;
- find their entities in any language and after renames;
- show one heat pump: choose it in the editor when you have several;
- have a **Setup** tab (#588): versions, the inputs the card needs and
  what is missing (room sensor, weather forecast, ...), the rules it judges
  by, its own settings (saved by an administrator), links to the docs, a
  prefilled bug report and the diagnostics (**Download** / **Copy**).

### Add a native card

1. Update Daikin Cycle ML and restart Home Assistant.
2. Refresh the browser once (`Ctrl`+`Shift`+`R`; in the app, pull down).
3. **Edit dashboard → + Add card**, search **Daikin**, pick a card, set
   the options (all optional), **Save**.

In YAML (**+ Add card → Manual**), for example:

```yaml
type: custom:daikin-efficiency-card
```

---

## YAML cards

| Card | Shows | Preview |
|---|---|---|
| [Simple card](cards/simple-card/README.md) | Live phase, hydraulic diagram, COP, quality, alerts, heating-curve advice | <img src="cards/simple-card/showcase.png" width="200" alt="Simple card"> |
| [Pattern analysis](cards/pattern-analysis/README.md) | Run-length distribution, cycles against run length, COP | <img src="cards/pattern-analysis/showcase.gif" width="200" alt="Pattern analysis"> |
| [LWT fine-tuning](cards/lwt-fine-tuning/README.md) | Heating-curve advice, outdoor bands, slope / offset analysis, live LWT | <img src="cards/lwt-fine-tuning/showcase.gif" width="200" alt="LWT fine-tuning"> |
| [COP & energy](cards/cop-energy/README.md) | SPF gauge, COP per period and mode, live power flow, energy today | <img src="cards/cop-energy/showcase.png" width="200" alt="COP and energy"> |
| [Heating curve](cards/heating-curve/README.md) | Water temperature against outdoor with a COP heatmap and the live point | <img src="cards/heating-curve/preview.png" width="200" alt="Heating curve"> |
| [Daily summary (tabbed)](cards/daily-summary-tabbed/README.md) | Per-day data in five tabs, 7 / 15 / 30 days | <img src="cards/daily-summary-tabbed/screenshot-overview.png" width="200" alt="Daily summary tabbed"> |
| [Summary](cards/daily-summary/README.md) | One-page multi-day summary | <img src="cards/daily-summary/showcase.png" width="200" alt="Summary"> |

**Install, variables, language and theme** (shared by all seven):
[YAML card guide](cards/README.md).

---

## Which card replaces which

| Native card | Covers | Only in the YAML card |
|---|---|---|
| Efficiency | LWT fine-tuning, COP & energy, Heating curve | Slope / offset analysis, the COP heatmap behind the curve, the animated power flow |
| Daily summary | Daily summary (tabbed), Summary | — |
| Performance | — (new) | — |
| — | — | Simple card (hydraulic diagram), Pattern analysis |

---

## Troubleshooting

| Symptom | Check |
|---|---|
| Native card not in the card picker, or an old version | Update and restart Home Assistant, then refresh the browser once |
| Native card: `Custom element doesn't exist: daikin-efficiency-card` (or another `daikin-*-card`) | The integration serves these cards itself, once it is set up: Settings → Devices & services must list Daikin Cycle ML (not only downloaded from the Marketplace). Then restart Home Assistant and refresh; in the Companion App: Settings → Companion App → Troubleshooting → Reset frontend cache. No other custom card is needed |
| Native card says "entities not found" | Integration loaded? With several heat pumps, choose one in the editor |
| Efficiency graphs empty | Normal for the first hours; keep `thermal_power_live` and the binary sensors in the recorder |
| YAML card shows as text or `Custom element doesn't exist` | Install the three frontend cards from the Marketplace, restart, refresh ([YAML card guide](cards/README.md)) |
| YAML card outdated after an update | Re-paste the YAML from its folder |

More: [Troubleshooting §9](../docs/TROUBLESHOOTING.md#9-cards).

---

## Adding a card

**Native:** files in `custom_components/daikin_cycle_ml/frontend/` (each
under 500 lines), listed in `CARD_FILES`; tests render it under Node from
the real integration's states in English, Dutch and French and in Chromium
(`tests/test_*_native_card.py`). Documentation in `cards/<card>/`: a README
with every screenshot and a CHANGELOG.

**YAML:** a folder `cards/<card>/` with the YAML, README, CHANGELOG and
screenshots; the shared block is synced with `tools/sync_card_common.py`.
Add the card to the tables on this page.
