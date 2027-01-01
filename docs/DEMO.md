# Interactive DCM dashboard demos

[Open the gallery](https://elradix.github.io/daikin_cycle_ml/demo/) once the existing
Adoption Analytics Pages workflow deploys a build containing the gallery.

The stable page shows the five native monitoring cards from v1.44.0. The beta
page uses the six cards from v2.0.0-beta.19, with Planner & Control first.
The two documents have separate browser registries, so modules with the
same custom-element names never overwrite one another.

All measurements are made up for this demo. Select heating, idle, DHW or defrost;
choose a language, theme or illustrative native mode; switch off the tariff input
or show a simulated EMHASS plan in the beta. No controls are commissioned, and no Home Assistant account,
private data, credentials, actual EMHASS solver or heating equipment is connected.
The call boundary refuses every write and unfamiliar backend read even when the beta's fictional visitor can explore administrative forms. Try the weekly schedule add/change/remove form; Save is deliberately refused and the original mock schedule never changes. Switch between normal, conflicting and off schedules, and mature-looking or sparse synthetic learning examples. The extra hot-water preview is a canned read-only estimate for the exact demo entry; no reheat is queued. Settings and sources are fictional examples, not your actual HA inputs. The mode selector changes example labels, never authority. [Native Control](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.19/docs/CONTROL.md) · [Hot-water learning](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.19/docs/LEARNED_HOT_WATER.md) · [EMHASS](https://github.com/elRadix/daikin_cycle_ml/blob/v2.0.0-beta.19/docs/EMHASS_BRIDGE.md). The official Home Assistant
[embed frontend](https://contributors.home-assistant.io/frontend/custom-ui/demo/)
is loaded from its demo site. If it is unavailable, the original DCM cards are
mounted in a clearly labelled standalone preview instead.

## Current beta mobile examples

These are unaltered screenshots of the released beta.19 Planner & Control
card running locally with fictional data, not a connected heat pump. In the
example, Tuesday has two existing hot-water runs and the user's draft can be
previewed; Save is blocked. The Automatic indicators merely illustrate that
mode on the demo. They do not mean all nine functions can be authorised together
on a real installation. Room is shown with a fictional planned rest; no control
request was sent.

| Hot water and the expanded Onecta week | Native Control with simulated Automatic mode |
|---|---|
| [![Synthetic full mobile hot-water tab showing Tuesday schedule](images/demo/beta19-hot-water-week-mobile.png)](images/demo/beta19-hot-water-week-mobile.png) | [![Synthetic full mobile Control tab with Room planned rest and illustrative Automatic labels](images/demo/beta19-control-mobile.png)](images/demo/beta19-control-mobile.png) |

## Build and verify

The existing `adoption-analytics.yml` workflow builds the Observatory first, then
checks out the two pinned releases and runs `python -m analytics.demo` to put
both demos into the same Pages artifact. It does not publish from beta or make
an independent Pages deployment. Keep the two commit pins in `analytics/demo.py`
and the workflow aligned when deliberately upgrading demo versions. This does
not change or publish either integration release. If a demo build fails, leave
the previous Pages deployment intact.

To reproduce locally with checkouts of the corresponding published releases:

    python -m analytics build --data /tmp/example-adoption-data --site /tmp/example-pages
    python -m analytics.demo --site /tmp/example-pages --stable /path/to/stable-release --beta /path/to/beta-release
    node tools/demo_models_1543.cjs /tmp/example-pages
    node tools/demo_smoke.cjs /tmp/example-pages

The browser smoke uses Playwright Chromium with an isolated local server, blocked
external embed, real released card modules and synthetic data. Use the optional
`--official` flag to require the actual HA embed frontend (network needed). The scheduled workflow verifies the models and standalone
Chromium preview before uploading the complete artifact. Manual workflow dispatch
also tests the official HA embed; its result is separate from the fallback.

## Marketplace and packages

The integration remains a local calculated integration that consumes HA entities.
DCM does not require the Onecta cloud or direct MQTT/ESPHome communication itself.
No optional connectivity classification is asserted for the whole integration.
The existing climate and energy categories and bundled card installation are retained;
separate ZIP card packages would duplicate the integration resources and are not needed.

HA 2026.11 and newer: choose Settings → Marketplace → Daikin Cycle ML →
menu → Install another version, then select the precise prerelease. Include pre-releases
is an optional setting for future prerelease updates. HA 2026.9–2026.10 uses HACS
and its Download/Redownload and Show beta versions options. Restart and refresh the
frontend; find Planner under Dashboard → Edit → Add card if using beta.
Marketplace catalog publication and polling may delay visibility (four-hour generation
and six-hour checks). These are independent of Adoption Observatory statistics.
