# Changelog · Damped LWT comfort trim (blueprint)

Re-import the blueprint to update (Settings → Automations & scenes →
Blueprints → ⋮ → Re-import blueprint); your automations keep their settings.

## [1.1.0] - 2026-12-05

### Added

- Reports every step and refused write to Daikin Cycle ML
  (`daikin_cycle_ml.report_action`): the Control tab shows who controls the
  heat pump and whether the trim works.
- The cooldown is kept by Daikin Cycle ML, for every backend, also across a
  restart. The *last step helper* is no longer needed (still honoured).
- Steps back while another blueprint has control (room start / stop) and
  waits while the turnover guard holds the heat pump back.

## [1.0.0] - 2026-12-05

### Added

- First version (#574): 1 K per cooldown towards the room target; P1/P2
  offset, Onecta offset or ESPAltherma v2 water target (working memory
  only); write budget, offset range, minimum / maximum water; refuses an
  absolute temperature as an offset.
