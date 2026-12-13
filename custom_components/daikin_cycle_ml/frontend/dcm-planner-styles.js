/*
 * Daikin Cycle ML — Planner card: the stylesheet (#672). Part of
 * custom:daikin-planner-card (see daikin-planner-card.js). Home Assistant
 * theme variables only, so light and dark follow the dashboard; layout by
 * the card's own width (container queries), from 320 px.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  P.styles = `
    .head { display: flex; gap: 12px; align-items: center; padding: 12px 16px 10px; }
    .ic { width: 36px; height: 36px; border-radius: 10px; background: var(--dcm-accent, #0097E0); display: flex; align-items: center;
      justify-content: center; font-size: 18px; flex-shrink: 0; }
    .ht { font-size: 1.25em; font-weight: 800; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .hs { font-size: .8em; font-weight: 600; color: var(--secondary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .hs .stale { color: #E65100; }
    .advo { flex-shrink: 0; font-size: .72em; font-weight: 800; border-radius: 999px; padding: 3px 10px; border: 1px solid var(--divider-color);
      color: var(--secondary-text-color); white-space: nowrap; }
    .tabs { display: grid; grid-template-columns: repeat(var(--n, 5), minmax(0, 1fr)); border-bottom: 1px solid var(--divider-color); }
    .tab { border: 0; background: none; font: inherit; font-size: .78em; font-weight: 700; padding: 6px 2px 4px; min-height: 48px; cursor: pointer;
      color: var(--secondary-text-color); border-bottom: 3px solid transparent; display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 0; }
    .tab .ti { font-size: 1.25em; line-height: 1; }
    .tab .tn { max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0); }
    .tab:focus-visible, .x:focus-visible, summary:focus-visible, .btn:focus-visible, .seg button:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .hero { border-radius: 12px; padding: 12px 14px; background: var(--secondary-background-color); border-left: 5px solid var(--dcm-accent, #0097E0); display: grid; gap: 4px; }
    .hero.k-preheat { border-left-color: #F4511E; } .hero.k-coast { border-left-color: #5C6BC0; } .hero.k-dhw_reheat { border-left-color: #8E24AA; } .hero.k-solar_boost { border-left-color: #7CB342; }
    .hk { font-size: .72em; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: var(--secondary-text-color); }
    .hv { font-size: 1.12em; font-weight: 800; line-height: 1.25; }
    .hw { font-size: .88em; line-height: 1.35; }
    .hm2 { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: .84em; font-weight: 700; }
    .hm2 .sv { margin: 0; } .hm2 .cf { color: var(--secondary-text-color); }
    .kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
    .kpi { background: var(--secondary-background-color); border-radius: 12px; padding: 8px 10px; min-width: 0; border-top: 3px solid transparent; }
    .kpi.c-comfort { border-top-color: #0097E0; } .kpi.c-saving { border-top-color: #43A047; } .kpi.c-solar { border-top-color: #FFB300; }
    .kpi.lv-cheap { border-top-color: #43A047; } .kpi.lv-expensive { border-top-color: #E53935; } .kpi.lv-normal { border-top-color: #90A4AE; }
    .kpi .tv { font-size: 1.4em; }
    .sect { display: grid; gap: 6px; min-width: 0; }
    .sh { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }
    .sh h4 { margin: 0; }
    .pc { width: 100%; height: auto; display: block; }
    .pc .z { stroke: var(--secondary-text-color); stroke-width: .8; }
    .pc .ax { fill: var(--secondary-text-color); font-size: 9px; text-anchor: middle; font-variant-numeric: tabular-nums; }
    .pc .now { stroke: var(--primary-text-color); stroke-width: 1.4; stroke-dasharray: 3 2; }
    .pc .nowt { fill: var(--primary-text-color); font-size: 9px; font-weight: 800; text-anchor: middle; }
    .pc .wl { font-size: 8.5px; font-weight: 800; text-anchor: middle; }
    .up { display: grid; gap: 4px; }
    .ur { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 8px 10px; border-radius: 10px;
      background: var(--secondary-background-color); border-left: 4px solid #8E8E93; font-size: .9em; min-height: 28px; }
    .ur.k-preheat { border-left-color: #F4511E; } .ur.k-coast { border-left-color: #5C6BC0; } .ur.k-dhw_reheat { border-left-color: #8E24AA; } .ur.k-solar_boost { border-left-color: #7CB342; }
    .ur .t { font-weight: 800; font-variant-numeric: tabular-nums; } .ur .n { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .ur .s { font-weight: 700; color: #2E7D32; white-space: nowrap; } .ur .s.neg { color: #C62828; }
    details.tlx { border: 1px solid var(--divider-color); border-radius: 12px; padding: 0 10px; }
    details.tlx > summary { cursor: pointer; min-height: 44px; display: flex; align-items: center; font-weight: 800; font-size: .9em; list-style: none; gap: 8px; }
    details.tlx > summary::-webkit-details-marker { display: none; }
    details.tlx > summary::before { content: "▸"; transition: transform .15s; }
    details.tlx[open] > summary::before { transform: rotate(90deg); }
    details.tlx > div { display: grid; gap: 8px; padding-bottom: 10px; }
    .cb { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 4px 10px; align-items: center; font-size: .86em; }
    .cb .bar { height: 12px; border-radius: 6px; background: var(--divider-color); overflow: hidden; }
    .cb .bar i { display: block; height: 100%; border-radius: 6px; }
    .cb b { font-variant-numeric: tabular-nums; text-align: right; }
    .status { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 999px; overflow: hidden; }
    .seg button { border: 0; background: none; font: inherit; font-size: .8em; font-weight: 700; padding: 0 12px; min-height: 36px; cursor: pointer; color: var(--secondary-text-color); }
    .seg button.on { background: var(--dcm-accent, #0097E0); color: #fff; }
    .sv.neg, .hm2 .sv.neg { color: #C62828; }
    .act details > summary { cursor: pointer; min-height: 32px; display: flex; align-items: center; }
    .act details .kvs { margin-top: 4px; }
    .grid2 { display: grid; gap: 10px; min-width: 0; }
    .sg { display: grid; gap: 8px; min-width: 0; border-top: 1px solid var(--divider-color); padding-top: 8px; }
    .sg h4 { margin: 0; font-size: .78em; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: var(--secondary-text-color); }
    .prof { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
    .pc2 { font: inherit; text-align: left; cursor: pointer; min-height: 44px; display: grid; gap: 2px; align-content: start; padding: 8px 10px; border-radius: 12px;
      border: 2px solid var(--divider-color); background: var(--secondary-background-color); color: var(--primary-text-color); min-width: 0; }
    .pc2 b { font-size: .9em; } .pc2 span { font-size: .76em; color: var(--secondary-text-color); line-height: 1.3; } .pc2 em { font-style: normal; font-size: .74em; font-weight: 700; }
    .pc2.on { border-color: var(--dcm-accent, #0097E0); box-shadow: inset 0 0 0 1px var(--dcm-accent, #0097E0); }
    .pc2:disabled { cursor: default; opacity: .75; } .pc2.on:disabled { opacity: 1; }
    .pc2:focus-visible, .sf input:focus-visible, .sf select:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .bandp { display: grid; gap: 4px; font-size: .84em; }
    .br { display: grid; grid-template-columns: 6.5em minmax(60px, 1fr) auto; gap: 8px; align-items: center; }
    .bn { font-weight: 700; color: var(--secondary-text-color); } .bx { font-variant-numeric: tabular-nums; font-weight: 700; text-align: right; }
    .bs { position: relative; height: 12px; border-radius: 6px; background: var(--divider-color); }
    .bb { position: absolute; top: 0; bottom: 0; border-radius: 6px; } .bb.b0 { background: #90A4AE; } .bb.b1 { background: var(--dcm-accent, #0097E0); }
    .bt { position: absolute; left: 50%; top: -3px; bottom: -3px; width: 2px; margin-left: -1px; background: var(--primary-text-color); }
    .sfs { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px 14px; }
    .sf { display: grid; gap: 3px; min-width: 0; font-size: .86em; } .sf > span { font-weight: 700; }
    .sf small { color: var(--secondary-text-color); font-size: .86em; line-height: 1.3; }
    .sf.ch > span::after { content: " •"; color: var(--dcm-accent, #0097E0); }
    .sf .u { display: flex; align-items: center; gap: 6px; } .sf .u em { font-style: normal; color: var(--secondary-text-color); }
    .sf input, .sf select { font: inherit; min-height: 40px; box-sizing: border-box; width: 100%; min-width: 0; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
    .sf input:disabled, .sf select:disabled { opacity: .8; }
    .sf .rg input[type=range] { min-height: 44px; padding: 0; border: 0; background: none; accent-color: var(--dcm-accent, #0097E0); flex: 1; }
    .sf .rg output { min-width: 3.5em; text-align: right; font-weight: 800; font-variant-numeric: tabular-nums; }
    .sf.bad input, .sf.bad select { border-color: #C62828; } .sf .fe { color: #C62828; font-weight: 700; }
    .sbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; } .sbar .sp { flex: 1; }
    .sbar .dirty { font-size: .84em; font-weight: 700; color: #E65100; }
    .btn { font: inherit; font-size: .86em; font-weight: 700; min-height: 44px; padding: 0 14px; border-radius: 999px; cursor: pointer;
      border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); }
    .btn.pri { background: var(--dcm-accent, #0097E0); border-color: var(--dcm-accent, #0097E0); color: #fff; }
    .btn:disabled { opacity: .5; cursor: default; }
    .smsg { font-size: .86em; font-weight: 700; } .smsg.ok { color: #2E7D32; } .smsg.err { color: #C62828; }
    @media (prefers-reduced-motion: reduce) { details.tlx > summary::before { transition: none; } }
    @container (min-width: 760px) {
      .grid2 { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; }
      .grid2 > .wide { grid-column: 1 / -1; }
    }
    @container (max-width: 599px) {
      .kpis, .tiles, .tiles.t4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .tl .ax { font-size: 11px; } .tl .ln { font-size: 11.5px; } .tl .sc { font-size: 10px; } .tl .nowt { font-size: 10.5px; }
      .pc .ax, .pc .nowt { font-size: 11px; } .pc .wl { font-size: 10px; }
      .prof { grid-template-columns: repeat(2, minmax(0, 1fr)); } .sfs { grid-template-columns: minmax(0, 1fr); }
      .br { grid-template-columns: 5em minmax(40px, 1fr); } .br .bx { grid-column: 1 / -1; text-align: left; }
    }
    @container (max-width: 359px) {
      .advo { display: none; } .tab { font-size: .7em; } .kpi .tv { font-size: 1.2em; }
    }

    :host { display: block; }
    ha-card { overflow: hidden; container-type: inline-size; }
    .hm { min-width: 0; flex: 1; }
    .body { padding: 10px 14px 14px; color: var(--primary-text-color); display: grid; gap: 10px; min-width: 0; }
    .tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
    .tile { background: var(--secondary-background-color); border-radius: 12px; padding: 8px 10px; min-width: 0; border-left: 4px solid transparent; }
    .tiles.t4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .note.adv { border-left: 4px solid #8E24AA; }
    .ws .sa.comfort, .lgd .sw.comfort { fill: #E64A19; background: #E64A19; } .ws .sa.eco, .lgd .sw.eco { fill: #FFB74D; background: #FFB74D; }
    .ws .sa.num { fill: #F4511E; } .lgd .sw.off { background: var(--secondary-background-color); border: 1px solid var(--divider-color); }
    .ws .bpm, .lgd .sw.bpm { fill: #1565C0; background: #1565C0; stroke: var(--card-background-color); stroke-width: 1.5; }
    .lgd .sw.bpm { transform: rotate(45deg) scale(.8); } .ws .ln.td { fill: #E64A19; } .ws .bg.td { stroke: #E64A19; stroke-width: 1; }
    .lgd { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: .8em; color: var(--secondary-text-color); margin: 2px 0 6px; }
    .lgd span { display: inline-flex; align-items: center; gap: 5px; } .lgd .sw { display: inline-block; width: 11px; height: 11px; border-radius: 2px; }
    .bpl { list-style: none; margin: 0; padding: 0; font-size: .86em; }
    .bpl li { display: grid; grid-template-columns: minmax(4.6em, auto) minmax(0, 1fr); gap: 2px 10px; padding: 5px 0; border-bottom: 1px solid var(--divider-color); }
    .bpl .lt { color: var(--secondary-text-color); white-space: nowrap; font-variant-numeric: tabular-nums; }
    .bpl .hb { font-size: .82em; font-weight: 700; color: #1565C0; border-radius: 8px; padding: 0 6px; background: var(--secondary-background-color); }
    .tile.wide { grid-column: 1 / -1; border-left-color: var(--dcm-accent, #0097E0); }
    .tile.lv-cheap { border-left-color: #43A047; } .tile.lv-expensive { border-left-color: #E53935; }
    .tk { font-size: .72em; font-weight: 700; color: var(--secondary-text-color); text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .tv { font-size: 1.15em; font-weight: 800; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
    .ts { font-size: .78em; font-weight: 600; color: var(--secondary-text-color); }
    .chart { min-width: 0; }
    .tl { width: 100%; height: auto; display: block; touch-action: manipulation; }
    .tl .bg { fill: var(--secondary-background-color); }
    .tl .ln { fill: var(--primary-text-color); font-size: 10.5px; font-weight: 700; }
    .tl .sc { fill: var(--secondary-text-color); font-size: 8.5px; font-variant-numeric: tabular-nums; }
    .tl .ax { fill: var(--secondary-text-color); font-size: 9px; text-anchor: middle; font-variant-numeric: tabular-nums; }
    .tl .gl { stroke: var(--divider-color, #e0e0e0); stroke-width: 1; }
    .tl .now { stroke: var(--primary-text-color); stroke-width: 1.5; stroke-dasharray: 3 2; }
    .tl .nowt { fill: var(--primary-text-color); font-size: 9px; font-weight: 800; text-anchor: middle; }
    .tl .pl { fill: #fff; font-size: 9px; font-weight: 700; text-anchor: middle; pointer-events: none; }
    .tl .sel { fill: var(--dcm-accent, #0097E0); opacity: .14; }
    .tl .hit { fill: transparent; cursor: pointer; }
    .lg { display: flex; gap: 6px 12px; flex-wrap: wrap; justify-content: center; font-size: .76em; color: var(--secondary-text-color); }
    .lg i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 4px; vertical-align: -1px; }
    .lg i.line, .lg i.dash { height: 0; border-top: 2.5px solid; border-radius: 0; width: 14px; vertical-align: 3px; } .lg i.dash { border-top-style: dashed; }
    .hint { text-align: center; }
    .hour { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 12px; }
    .hh { display: flex; justify-content: space-between; align-items: center; font-weight: 800; margin-bottom: 4px; }
    .x { border: 0; background: none; font: inherit; font-size: 1.2em; line-height: 1; cursor: pointer; color: var(--secondary-text-color); min-width: 44px; min-height: 44px; }
    .kvs { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 2px 12px; }
    .kv { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px solid var(--divider-color); padding: 3px 0; font-size: .88em; min-width: 0; }
    .kv b { font-variant-numeric: tabular-nums; text-align: right; }
    .note { padding: 9px 12px; border-radius: 10px; background: var(--secondary-background-color); font-size: .86em; line-height: 1.35; }
    .note.warn { border-left: 4px solid #FB8C00; }
    .muted { color: var(--secondary-text-color); font-size: .8em; }
    .ro { font-style: italic; }
    .acts { display: grid; gap: 8px; }
    .act { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 12px; border-left: 4px solid #8E8E93; }
    .act.k-preheat { border-left-color: #F4511E; } .act.k-coast { border-left-color: #5C6BC0; } .act.k-dhw_reheat { border-left-color: #8E24AA; } .act.k-solar_boost { border-left-color: #7CB342; }
    .act.past { opacity: .55; }
    .ah { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
    .bs { font-size: .72em; font-weight: 800; text-transform: uppercase; letter-spacing: .04em; color: var(--secondary-text-color);
      border: 1px solid var(--divider-color); border-radius: 999px; padding: 0 7px; white-space: nowrap; }
    .aw { font-size: .86em; line-height: 1.35; margin-top: 2px; }
    .sv { font-size: .86em; font-weight: 800; color: #2E7D32; margin-top: 2px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip { font-size: .78em; font-weight: 700; border-radius: 999px; padding: 2px 9px; background: var(--secondary-background-color); border: 1px solid var(--divider-color); }
    .chip.k-cheap { border-color: #43A047; } .chip.k-expensive { border-color: #E53935; } .chip.k-solar { border-color: #FFB300; } .chip.k-mild { border-color: #0097E0; }
    h4 { margin: 4px 0 0; font-size: .82em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
    .tw { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: .86em; color: inherit; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
    th { font-size: .78em; color: var(--secondary-text-color); font-weight: 700; }
    td.r, th.r { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; } td.neg { color: #C62828; }
  `;
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
