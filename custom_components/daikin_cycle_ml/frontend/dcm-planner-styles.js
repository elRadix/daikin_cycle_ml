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
    .em-section small,.em-section p,.em-axis { color:var(--secondary-text-color); line-height:1.55; }
    .em-section { padding: 12px 14px; min-width:0; color:var(--primary-text-color); font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
    .body .em-section { padding:4px 0; }
    .em-section h3 { margin:18px 0 8px; padding-top:14px; border-top:1px solid var(--divider-color); font-size:1.04em; }
    .em-head [role=status] { font-size:.88em; font-weight:600; padding:5px 10px; border-radius:16px; background:color-mix(in srgb,currentColor 10%,transparent); }
    .em-ok { color:var(--dp-gi,#0a5a1c); }
    .em-warn { color:var(--primary-text-color); }
    .em-hint { padding:12px; border-radius:10px; background:var(--secondary-background-color); }
    .em-future { background:color-mix(in srgb,var(--primary-color,#168bd2) 8%,transparent); border-radius:14px; padding:12px 14px 0; margin-top:12px; }
    .em-future .em-watts { display:block; font-size:1.7em; line-height:1.2; }
    .em-strip { position:relative; height:44px; margin-top:12px; border-bottom:1px solid var(--divider-color); }
    .em-strip i { position:absolute; bottom:0; box-sizing:border-box; background:var(--primary-color,#168bd2); border-right:1px solid var(--card-background-color,#fff); border-radius:3px 3px 0 0; }
    .em-future .em-axis { margin:5px 0 0; }
    .em-cost,.em-feedback,.em-footer { margin-top:12px; }
    .em-footer { border-top:1px solid var(--divider-color); }
    .em-footer a { display:inline-block; padding:12px 0; color:var(--dp-link,#1b64be); }
    .em-section summary { min-height:24px; line-height:24px; }
    .em-scroll { max-height:18rem; overflow:auto; }
    .em-scroll th { position:sticky; top:0; background:var(--card-background-color,var(--primary-background-color)); }
    .em-scroll :is(th,td):first-child { text-align:left; }
    .em-grid.em-totals { grid-template-columns:repeat(3,minmax(0,1fr)); }
    .em-totals div:first-child { border-top:3px solid #3797df; }
    .em-totals div:nth-child(2) { border-top:3px solid #139b81; }
    @container (max-width:460px) {
      .em-grid.em-totals { grid-template-columns:repeat(2,minmax(0,1fr)); }
      .em-totals div:last-child { grid-column:1/-1; display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px; align-items:center; }
    }
    .em-head,.em-axis,.em-key { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }
    .em-broken { color:#98251c; font-weight:600; }
    :host(.dp-dark) .em-broken { color:#ffb4ab; }
    .em-head strong { font-size:1.2em; }
    .em-key,.em-axis { font-size:.8em; margin:9px 0; }
    .em-key span { border-left:8px solid var(--series,var(--primary-text-color)); padding-left:5px; }
    .em-plan { --series:#3797df; }
    .em-meter { --series:#139b81; }
    .em-est { --series:#df932c; }
    .em-bars { position:relative; height:132px; border-block:1px solid var(--divider-color); background:linear-gradient(transparent 49%,var(--divider-color) 50%,transparent 51%); }
    .em-slot { position:absolute; inset-block:0; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); align-items:end; justify-items:center; }
    .em-slot i { grid-row:1; width:84%; max-width:32px; border-radius:2px 2px 0 0; background:var(--series); }
    .em-slot .em-plan { grid-column:1; }
    .em-slot :is(.em-meter,.em-est) { grid-column:2; }
    .em-slot i.em-zero { background:none; box-shadow:inset 0 0 0 1px var(--series); max-width:4px; height:4px; border-radius:50%; }
    .em-slot b { position:absolute; width:100%; border-top:2px solid var(--primary-text-color); }
    .em-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(126px,100%),1fr)); gap:8px; margin:8px 0; }
    .em-grid div { padding:10px; border-radius:10px; background:var(--secondary-background-color); }
    .em-grid strong { display:block; font-size:1.14em; }
    .em-grid p { grid-column:1/-1; margin:0; }
    .em-section summary { cursor:pointer; padding:10px 0; font-weight:600; }
    .em-section table { width:100%; table-layout:fixed; font-size:.85em; text-align:right; }
    .em-section td { border-bottom:1px solid var(--divider-color); padding-block:5px; }
    .head { display: flex; gap: 12px; align-items: center; padding: 12px 16px 10px; }
    .ic { width: 36px; height: 36px; border-radius: 10px; background: var(--dcm-accent, #0097E0); display: flex; align-items: center;
      justify-content: center; font-size: 18px; flex-shrink: 0; }
    .ht { font-size: 1.25em; font-weight: 800; color: var(--primary-text-color); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .hs { font-size: .8em; line-height: 1.25; font-weight: 600; color: var(--secondary-text-color); overflow-wrap: anywhere; }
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
    .planner-gear, .pc-action, .pc-link { cursor: pointer; font: inherit; color: var(--primary-text-color);
      min-height: 44px; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 9px; }
    .planner-gear { min-width: 44px; flex-shrink: 0; font-size: 1.15em; }
    .planner-gear[aria-pressed="true"], .planner-gear:focus-visible, .pc-action:focus-visible, .pc-link:focus-visible, [data-control-panel]:focus-visible {
      outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 1px; }
    .planner-native-mode { max-width:32%; white-space:normal; text-align:center; text-wrap:balance; overflow-wrap:anywhere; }
    .planner-native-mode[data-planner-native-mode="ask"] { background:color-mix(in srgb,#df9116 17%,var(--card-background-color,#fff)); }
    .planner-native-mode[data-planner-native-mode="act"] { background:color-mix(in srgb,#20975f 17%,var(--card-background-color,#fff)); }
    .planner-today-authority { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:6px 12px;
      border:1px solid var(--divider-color); border-radius:12px; padding:9px 12px; margin-block:0 10px;
      background:color-mix(in srgb, var(--dcm-accent, #0097e0) 9%, var(--card-background-color,#fff)); }
    .planner-today-authority small { display:block; color:var(--secondary-text-color); }
    .planner-today-authority .btn { min-height:44px; }
    .planner-footer { border-top:1px solid var(--divider-color); padding-top:7px; display:flex;
      flex-wrap:wrap; align-items:center; justify-content:space-between; gap:4px 10px; }
    .dcm-planner-tour { margin:10px 12px 0; padding:10px 11px; border:1px solid var(--divider-color);
      border-inline-start:3px solid var(--dcm-accent, #0097e0); border-radius:10px;
      background:color-mix(in srgb,var(--dcm-accent,#0097e0) 9%,var(--card-background-color,#fff));
      color:var(--primary-text-color); overflow-wrap:anywhere; }
    .dcm-planner-tour h3, .dcm-planner-tour p { margin:0; color:inherit; }
    .dcm-planner-tour h3 { font-size:1em; }
    .dcm-planner-tour small { font-size:.8em; }
    .dcm-planner-tour p { margin-block:5px 7px; font-size:.87em; }
    .dcm-tour-actions { display:flex; flex-wrap:wrap; align-items:center; justify-content:flex-end; gap:5px; }
    .dcm-tour-btn { cursor:pointer; font:inherit; font-size:.83em; font-weight:700; min-height:44px;
      padding:5px 9px; border:1px solid var(--divider-color); border-radius:8px;
      background:var(--card-background-color,#fff); color:var(--primary-text-color); }
    .planner-footer .dcm-tour-btn { margin-inline-start:auto; border-radius:999px; }
    .dcm-tour-primary { color:#fff; background:#046c91; border-color:#046c91; }
    .dcm-tour-btn:focus-visible, .dcm-planner-tour h3:focus { outline:2px solid var(--dcm-accent,#0097e0); outline-offset:1px; }
    .control-head { padding: clamp(13px, 3cqi, 23px) clamp(12px, 3cqi, 24px) 13px; }
    .control-head .ic { width: clamp(36px, 7cqi, 45px); height: clamp(36px, 7cqi, 45px);
      border-radius: 12px; color: white; background: #087ba9; }
    .control-head .ht { letter-spacing: -.025em; font-size: clamp(1.09em, 4.65cqi, 1.48em); }
    .control-head .hs { font-weight: 500; margin-top: 3px; }
    .control-head .planner-native-mode { color: var(--primary-text-color);
      background: color-mix(in srgb, var(--dcm-accent, #0097e0) 10%, var(--card-background-color,#fff));
      border-color: color-mix(in srgb, var(--dcm-accent, #0097e0) 30%, var(--divider-color)); }
    .control-head .planner-native-mode[data-planner-native-mode="ask"] { background:color-mix(in srgb,#df9116 17%,var(--card-background-color,#fff)); }
    .control-head .planner-native-mode[data-planner-native-mode="act"] { background:color-mix(in srgb,#20975f 17%,var(--card-background-color,#fff)); }
    .control-tabs { padding-inline: clamp(7px, 2.8cqi, 22px); }
    .control-tabs .tab { justify-content:center; font-size:.86em; min-height:44px; padding: 5px 3px 4px; }
    .control-tabs .tab .tn { white-space:normal; overflow:visible; overflow-wrap:anywhere; text-overflow:clip; hyphens:auto; text-align:center; }
    .control-tabs .tab.on { background:transparent; color:var(--primary-text-color); border-color:var(--dcm-accent, #0097e0); font-weight:800; }
    .control-tabs .tab:focus-visible { outline-offset:-3px; border-radius:4px; }
    @container (max-width: 555px) {
      .control-tabs { grid-template-columns: repeat(min(4, var(--n, 4)), minmax(0, 1fr)); }
      .control-tabs .tab { font-size:.81em; }
      .control-head .planner-native-mode { display:block; font-size:.66em; max-width:32%; padding:4px 7px; }
    }
    .pc-hub { display: grid; min-width: 0; gap: 12px; overflow-wrap: anywhere;
      --pc-surface: color-mix(in srgb, var(--dcm-accent, #0097e0) 10%, var(--card-background-color, #fff)); }
    .pc-hub h3, .pc-hub h4, .pc-hub p { margin: 0; }
    .pc-hub h4 { display:flex; align-items:baseline; gap:6px; justify-content:space-between; margin:0 0 7px;
      color:var(--primary-text-color); font-size:.91em; font-weight:800; letter-spacing:normal; text-transform:none; }
    .pc-hub h4 small { font-weight:500; text-align:end; }
    .pc-hub small, .pc-note { color: var(--secondary-text-color); font-size: .79em; line-height: 1.4; }
    .pc-hero { display:grid; gap:5px; padding:14px; border:1px solid var(--divider-color); border-radius:14px; background:var(--pc-surface); }
    .pc-hero h3 { font-size:1.35em; line-height:1.16; font-weight:800; letter-spacing:-.02em; }
    .pc-hero > small, .pc-update-head small, .pc-native-head small { font-size:.73em; font-weight:800; text-transform:uppercase; letter-spacing:.075em; }
    .pc-hero p { color:var(--secondary-text-color); font-size:.87em; }
    .pc-hero summary, .pc-more > summary, .pc-row > summary { cursor:pointer; min-height:44px; align-content:center; }
    .pc-update { margin-top:4px; }
    .pc-update > summary { display:inline-flex; align-items:center; gap:5px; list-style:none; }
    .pc-update > summary::-webkit-details-marker { display:none; }
    .pc-action { display:inline-flex; min-height:44px; align-items:center; justify-self:start; gap:5px; padding:4px 11px;
      text-decoration:none; font-size:.84em; font-weight:750; }
    .pc-action.pc-action-primary { background:#046c91; color:#fff; border-color:#046c91; }
    .pc-update-panel { display:grid; gap:8px; margin-top:8px; padding:9px; border:1px solid var(--divider-color); border-radius:12px;
      background:var(--card-background-color, var(--secondary-background-color)); }
    .pc-update-head, .pc-native-head { display:grid; gap:4px; background:var(--pc-surface); border-radius:9px; padding:8px; }
    .pc-native-head > div { display:flex; justify-content:space-between; align-items:center; gap:8px; }
    .pc-row { border:1px solid var(--divider-color); border-radius:12px; margin:0 0 6px; }
    .pc-row > summary, .pc-versions li { display:flex; gap:8px; align-items:center; padding:8px 9px; min-height:52px; }
    .pc-row > summary::after { content:"›"; color:var(--secondary-text-color); font-size:1.15em; }
    .pc-row[open] > summary::after { transform:rotate(90deg); }
    .pc-glyph { display:grid; place-items:center; width:30px; height:30px; flex:0 0 30px; border-radius:9px;
      background:var(--pc-surface); color:var(--primary-text-color); }
    .pc-grow { min-width:0; flex:1; }
    .pc-grow b { font-size:.92em; line-height:1.25; display:block; }
    .pc-grow small { display:block; margin-top:2px; }
    .pc-chip { margin-inline-start:auto; padding:3px 8px; border-radius:999px; flex:0 0 auto; max-width:42%; text-align:center;
      background:var(--secondary-background-color); color:var(--primary-text-color); font-weight:750; font-size:.74em; }
    .pc-chip[data-pc-mode="act"] { background:color-mix(in srgb, #20975f 17%, var(--card-background-color, #fff)); }
    .pc-chip[data-pc-mode="advise"], .pc-chip[data-pc-mode="preview"] { background:var(--pc-surface); }
    .pc-chip[data-pc-mode="ask"] { background:color-mix(in srgb, #df9116 17%, var(--card-background-color, #fff)); }
    .pc-detail { display:grid; gap:8px; padding:8px 10px 10px; border-top:1px solid var(--divider-color); }
    .pc-native { display:grid; gap:6px; }
    .pc-native ul { margin-block:4px; padding-inline-start:1.2em; }
    .pc-versions { list-style:none; margin:0; padding:0; display:grid; gap:4px; }
    .pc-versions li { border:1px solid var(--divider-color); border-radius:9px; }
    /* the mode at a glance: green controls, amber asks first, blue only advises, grey is off (the chip says it in words) */
    .pc-versions li[data-row-mode] { --row:#7d8790; background:color-mix(in srgb, var(--row) 9%, var(--card-background-color, #fff));
      border-color:color-mix(in srgb, var(--row) 30%, var(--card-background-color, #fff)); }
    .pc-versions li[data-row-mode="act"] { --row:#20975f; }
    .pc-versions li[data-row-mode="ask"] { --row:#df9116; }
    .pc-versions li[data-row-mode="advise"] { --row:#2f8fc4; }
    .pc-versions li[data-row-mode] > .pc-chip { background:color-mix(in srgb, var(--row) 24%, var(--card-background-color, #fff)); }
    .pc-more > summary { display:flex; justify-content:space-between; align-items:center; gap:7px; font-size:.91em; }
    .pc-more[open] > summary small { visibility:hidden; }
    .pc-footer { display:flex; align-items:center; flex-wrap:wrap; gap:0 8px; border-top:1px solid var(--divider-color); }
    .pc-footer .pc-link { min-height:44px; padding:0; border:0; background:none; font-size:.82em; font-weight:750;
      text-decoration:underline; text-underline-offset:2px; color:var(--primary-text-color); }
    @container (max-width:359px) {
      .control-tabs .tab { font-size:.68em; }
      .pc-row > summary, .pc-versions li { gap:6px; }
      .pc-glyph { flex-basis:26px; width:26px; height:26px; }
    }
    .hw-layout { display: grid; gap: 10px; min-width: 0; overflow-wrap: anywhere;
      --hw-actual: var(--dcm-accent, #0097E0); --hw-plan: var(--dcm-hot-water-plan-color, #b997ed); }
    :host(.hw-wide) .hw-layout { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: stretch; grid-template-areas: "tank rail" "tank advice"; }
    :host(.hw-wide) .hw-summary { grid-area: tank; }
    :host(.hw-wide) .hw-timeline { grid-area: rail; }
    :host(.hw-wide) .hw-reason { grid-area: advice; }
    .hw-summary, .hw-timeline, .hw-stats > div { background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 16px; }
    .hw-summary { display: flex; align-items: center; gap: 10px; padding: 10px; }
    .hw-status { min-width: 0; flex: 1; }
    .hw-status h3 { margin: 3px 0 5px; font-size: 1.42em; line-height: 1.1; }
    .hw-timeline h4 { margin: 0 0 10px; font-size: 1em; }
    .hw-kicker, .hw-basis, .hw-stats small, .hw-legend, .hw-explain { font-size: .82em; color: var(--secondary-text-color); }
    .hw-until { font-size: 1.04em; font-weight: 700; margin-bottom: 4px; }
    .hw-active, .hw-measure { margin: 5px 0; }
    .hw-active { font-weight: 700; }
    .hw-reason { display: flex; align-items: center; gap: 8px; border-radius: 10px; min-width: 0; margin-top: 6px; padding: 8px 10px; border-left: 3px solid var(--hw-plan); background: var(--secondary-background-color);
      background: color-mix(in srgb, var(--hw-plan) 16%, var(--secondary-background-color)); }
    .hw-guidance-icon { font-weight: 800; font-size: 1.28em; }
    .hw-timeline { padding: 12px 9px; min-width: 0; }
    .hw-tank { width: 126px; height: 192px; flex: 0 0 126px; overflow: visible; color: var(--hw-temperature-color, var(--secondary-text-color, #6d7f8e)); }
    :host(.hw-wide) .hw-tank { width: 145px; height: 221px; flex-basis: 145px; }
    .hw-tank .shell { stroke: currentColor; stroke-width: 1.65; }
    .hw-tank .rim, .hw-tank .steam, .hw-tank .feet { fill: none; stroke: currentColor; stroke-width: 1.35; stroke-linecap: round; }
    .hw-tank .rim { stroke-opacity: .56; }
    .hw-tank .glass-light { stop-color: currentColor; stop-opacity: .17; }
    .hw-tank .glass-mid { stop-color: currentColor; stop-opacity: .045; }
    .hw-tank .glass-edge { stop-color: currentColor; stop-opacity: .22; }
    .hw-tank .water-light { stop-color: currentColor; stop-opacity: .60;
      stop-color: color-mix(in srgb, currentColor 82%, white); }
    .hw-tank .water-deep { stop-color: currentColor; stop-opacity: .89;
      stop-color: color-mix(in srgb, currentColor 81%, #172027); }
    .hw-tank .meniscus { fill: currentColor; fill-opacity: .42; stroke: currentColor; stroke-opacity: .78; stroke-width: .8; }
    .hw-tank .hatch-line { fill: none; stroke: var(--primary-text-color); stroke-width: 1.1; opacity: .31; }
    .hw-tank .shine, .hw-tank .tank-edge { fill: none; stroke: var(--primary-text-color); stroke-width: 1.25; stroke-linecap: round; opacity: .25; }
    .hw-tank .tank-edge { opacity: .16; }
    .hw-tank .tank-shadow { fill: var(--primary-text-color); opacity: .07; }
    .hw-tank.reserve-unknown .shell { fill: none; }
    .hw-tank .unknown-hatching { opacity: .48; }
    .hw-tank.historical .band { opacity: .30; }
    .hw-tank.historical .readout-bg { stroke-dasharray: 3 2; }
    .hw-tank.reserve-unknown.thermal .shell { stroke-width: 1.15; }
    .hw-tank .readout-bg { fill: var(--primary-background-color, #fff); stroke: var(--divider-color); stroke-width: 1; }
    .hw-tank .readout { fill: var(--primary-text-color, #17242d); font-size: 19px; font-weight: 800; font-variant-numeric: tabular-nums; }
    .hw-tank .probe-caption { fill: var(--secondary-text-color); font-size: 9px; font-weight: 700; }
    .hw-tank .probe-readout { font-size: 15px; }
    .hw-tank .probe-older .readout-bg { stroke-dasharray: 3 2; }
    .hw-reserve-label { margin-top: 5px; font-size: .88em; }
    .hw-measure { font-size: .79em; color: var(--secondary-text-color); }
    .hw-probes { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 8em), 1fr)); gap: 5px 10px; }
    .hw-probes dt { overflow-wrap: anywhere; }
    .hw-probes dd { margin: 0; font-weight: 700; color: var(--primary-text-color); font-variant-numeric: tabular-nums; }
    .hw-extra { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
      padding: 14px; margin: 12px 0; border: 1px solid var(--divider-color); border-radius: 16px; }
    .hw-extra > div:first-child { flex: 1 1 200px; min-width: 0; }
    .hw-extra h4, .hw-extra p { margin: 0 0 5px; }
    .hw-extra-status { font-weight: 700; margin: 6px 0 3px; }
    .hw-extra-action { display: flex; flex-wrap: wrap; gap: 8px; flex: 0 1 auto; max-width: 100%; }
    .hw-extra-action .btn { margin: 0; white-space: normal; }
    @media (max-width: 420px) { .hw-extra-action, .hw-extra-action .btn { width: 100%; } }

    .hw-tank .steam { opacity: 0; stroke-width: 1.8; }
    .hw-tank.heating .steam { opacity: .85; animation: hw-steam 2.2s ease-in-out infinite alternate; }
    @keyframes hw-steam { from { opacity: .35; transform: translateY(3px); } to { opacity: .9; transform: translateY(-2px); } }
    @media (prefers-reduced-motion: reduce) { .hw-tank.heating .steam { animation: none; } }
    .hw-rail { position: relative; list-style: none; display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 3px; margin: 0; padding: 0; }
    .hw-rail::before, .hw-rail.has-next::after { content: ""; height: 0; position: absolute; top: 16px; left: 16.666%; width: 33.333%; border-top: 2px solid var(--divider-color); }
    .hw-rail:has(.is-actual)::before { border-color: var(--hw-actual); border-top-width: 3px; }
    .hw-rail.has-next::after { left: 50%; border-top-style: dashed; border-color: var(--hw-plan); border-top-width: 3px; }
    .hw-stop { position: relative; min-width: 0; z-index: 1; text-align: center; display: grid; grid-template-rows: 36px auto auto 1fr; justify-items: center; gap: 3px; }
    .hw-stop-marker { width: 11px; height: 11px; box-sizing: border-box; margin-top: 11px; border-radius: 50%; background: var(--secondary-background-color); border: 2px solid var(--secondary-text-color); }
    .is-actual .hw-stop-marker { background: var(--hw-actual); border-color: var(--secondary-background-color); box-shadow: 0 0 0 1px var(--hw-actual); }
    .is-now .hw-stop-marker { border-color: var(--primary-text-color); width: 13px; height: 13px; margin-top: 10px; }
    .is-next .hw-stop-marker { border-radius: 2px; transform: rotate(45deg); border-color: var(--hw-plan); }
    .is-unknown .hw-stop-marker { opacity: .5; }
    .hw-stop-time { font-size: 1em; font-weight: 800; line-height: 1.15; font-variant-numeric: tabular-nums; max-width: 100%; overflow-wrap: anywhere; }
    .hw-stop-label { font-size: .84em; line-height: 1.25; max-width: 100%; overflow-wrap: anywhere; }
    .hw-stop-basis { color: var(--secondary-text-color); font-size: .73em; line-height: 1.2; max-width: 100%; overflow-wrap: anywhere; }
    .is-now .hw-stop-label { border-radius: 999px; padding: 2px 6px; border: 1px solid var(--hw-actual); background: color-mix(in srgb, var(--hw-actual) 18%, var(--secondary-background-color)); font-weight: 700; }
    .hw-event-details ol { list-style: none; margin: 6px 0 0; padding: 0; }
    .hw-event-details li { border-top: 1px solid var(--divider-color); }
    .hw-event-details summary { display: flex; flex-wrap: wrap; align-items: center; gap: 3px 8px; min-height: 44px; cursor: pointer; }
    .hw-event-details summary::before { content: "▸"; }
    .hw-event-details details[open] summary::before { content: "▾"; }
    .hw-event-details details p { margin: 0 0 8px 16px; }
    .hw-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 78px), 1fr)); gap: 6px; margin: 8px 0 0; }
    .hw-stats > div { padding: 6px 8px; min-width: 0; overflow-wrap: anywhere; }
    .hw-stats dt { font-size: .83em; }
    .hw-stats dd { margin: 2px 0; font-weight: 800; }
    .hw-explain { margin: 6px 0; }
    .hw-blueprint { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:4px 12px;
      padding:8px 10px; margin:8px 0 10px; border:1px solid var(--divider-color, #678398); border-radius:12px; }
    .hw-blueprint p { font-size:.84em; color:var(--secondary-text-color); margin:0; }
    .hw-blueprint a { display:inline-flex; align-items:center; color:var(--link-text-color, var(--primary-text-color));
      min-height:44px; font-size:.88em; font-weight:650; text-decoration:underline; text-underline-offset:3px; }
    .hw-blueprint a:focus-visible { outline:2px solid currentColor; outline-offset:3px; }
    .hero { border-radius: 16px; padding: 14px; background: var(--secondary-background-color);
      background: color-mix(in srgb, var(--dcm-accent, #0097E0) 10%, var(--card-background-color, var(--secondary-background-color)));
      border: 1px solid var(--divider-color); border-inline-start: 4px solid var(--dcm-accent, #0097E0);
      display: grid; gap: 5px; overflow-wrap: anywhere; }
    .hero.decision-stale, .hero.decision-uncertain { border-inline-start-color: var(--warning-color, #e79024); }
    .hero.k-preheat { border-left-color: #F4511E; } .hero.k-coast { border-left-color: #5C6BC0; } .hero.k-dhw_reheat { border-left-color: #8E24AA; } .hero.k-solar_boost { border-left-color: #7CB342; }
    .hk { font-size: .72em; font-weight: 800; letter-spacing: .06em; text-transform: uppercase; color: var(--secondary-text-color); }
    .hv { font-size: 1.24em; font-weight: 800; line-height: 1.23; margin: 0; color: var(--primary-text-color); }
    .hw { font-size: .88em; line-height: 1.35; }
    .hm2 { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: .84em; font-weight: 700; }
    .hm2 .sv { margin: 0; } .hm2 .cf { color: var(--secondary-text-color); }
    .kpis { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
    .kpi { background: var(--card-background-color, var(--secondary-background-color)); border-radius: 12px;
      padding: 8px 10px; min-width: 0; border: 1px solid var(--divider-color); border-top-width: 3px; overflow-wrap: anywhere; }
    .today-up .ur .n { white-space: normal; overflow-wrap: anywhere; }
    .today-up .sh .btn { min-height: 44px; margin: 0; }
    .tariff-summary { border: 1px solid var(--divider-color); border-radius: 12px; padding: 10px 12px;
      margin: 0; font-size: .88em; color: var(--primary-text-color); }
    .hour-picker { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: .88em; }
    .hour-picker select { min-height: 44px; padding: 4px 8px; font: inherit; border: 1px solid var(--divider-color);
      border-radius: 8px; color: var(--primary-text-color); background: var(--card-background-color, var(--secondary-background-color)); }
    .hour-picker select:focus-visible { outline: 2px solid var(--primary-color, #0097E0); outline-offset: 2px; }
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
    .cost-details { margin-top: 2px; }
    .status { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .advice-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-block: 10px; }
    .advice-controls label { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; max-width: 100%; }
    .advice-controls select { max-width: 100%; min-width: 0; min-height: 36px; font: inherit; color: var(--primary-text-color);
      background: var(--card-background-color,#fff); border: 1px solid var(--divider-color,#ccc); border-radius: 8px; padding: 4px 8px; }
    .advice-pages { justify-content: center; }
    .savings-hero { background: color-mix(in srgb, var(--dcm-accent, #0097e0) 10%, var(--card-background-color, #fff));
      border-radius: 14px; padding: 14px 16px; }
    .savings-hero strong { display: block; font-size: 2rem; line-height: 1.2; margin-block: 4px; font-variant-numeric: tabular-nums; }
    .savings-meters { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 130px), 1fr)); gap: 8px; margin-block: 8px; }
    .savings-meters b { display: block; font-variant-numeric: tabular-nums; }
    .savings-comparison, .savings-opportunity { margin-block: 6px; }
    .savings-opportunity.more { border-inline-start: 3px solid var(--warning-color, #a36316); }
    .seg { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 999px; overflow: hidden; }
    .seg button { border: 0; background: none; font: inherit; font-size: .8em; font-weight: 700; padding: 0 12px; min-height: 36px; cursor: pointer; color: var(--secondary-text-color); }
    .seg button.on { background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; }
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
    .sf.ch > span::after { content: " •"; color: var(--dcm-text-accent, color-mix(in srgb, var(--dcm-accent, #0097E0) 45%, var(--primary-text-color, #202020))); }
    .sf .u { display: flex; align-items: center; gap: 6px; } .sf .u em { font-style: normal; color: var(--secondary-text-color); }
    .sf input, .sf select { font: inherit; min-height: 40px; box-sizing: border-box; width: 100%; min-width: 0; padding: 4px 8px; border-radius: 8px;
      border: 1px solid var(--divider-color); background: var(--card-background-color, #fff); color: var(--primary-text-color); }
    .sf input:disabled, .sf select:disabled { opacity: .8; }
    .sf.sw { grid-template-columns: 1fr auto; align-items: center; } .sf.sw small { grid-column: 1 / -1; }
    .sf input[type=checkbox] { width: 22px; min-height: 22px; height: 22px; margin: 0; accent-color: var(--dcm-accent, #0097E0); }
    .sf.many { grid-column: 1 / -1; } .sf.many > div { display: flex; flex-wrap: wrap; gap: 4px 16px; }
    .sf.many label { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; }
    .sf .rg input[type=range] { min-height: 44px; padding: 0; border: 0; background: none; accent-color: var(--dcm-accent, #0097E0); flex: 1; }
    .sf .rg output { min-width: 3.5em; text-align: right; font-weight: 800; font-variant-numeric: tabular-nums; }
    .sf.bad input, .sf.bad select { border-color: #C62828; } .sf .fe { color: #C62828; font-weight: 700; }
    .sbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; } .sbar .sp { flex: 1; }
    .sbar .dirty { font-size: .84em; font-weight: 700; color: #E65100; }
    .btn { font: inherit; font-size: .86em; font-weight: 700; min-height: 44px; padding: 0 14px; border-radius: 999px; cursor: pointer;
      border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); }
    .btn.pri { background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); border-color: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; }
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
    @container (max-width: 459px) { .head:has(.planner-gear) .ht { white-space: normal; overflow-wrap: anywhere; } }
    @container (max-width: 359px) {
      .advo { display: none; } .tab { font-size: .7em; } .kpi .tv { font-size: 1.2em; }
    }

    :host { display: block; }
    ha-card { display: block; overflow: hidden; overflow: clip; container-type: inline-size; }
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
    .input-freshness { padding: 8px 10px; border: 1px solid var(--divider-color); border-radius: 8px;
      background: var(--secondary-background-color); font-size: .86em; line-height: 1.35; overflow-wrap: anywhere; }
    .input-freshness ul { margin: 3px 0 0; padding-inline-start: 17px; }
    .input-freshness li + li { margin-top: 3px; }
    .input-freshness small { display: block; color: var(--secondary-text-color); font-size: .95em; }
    .planner-overview, .hero, .hw-summary, .savings-hero {
      --planner-surface: color-mix(in srgb, var(--dcm-accent, #0097e0) 10%, var(--card-background-color, #fff));
      background: var(--planner-surface); border: 1px solid var(--divider-color); border-radius: 14px; padding: 14px;
    }
    .planner-overview h3 { margin: 6px 0 3px; font-size: 1.3em; line-height: 1.18; }
    .planner-overview p { margin: 0; color: var(--secondary-text-color); font-size: .88em; }
    .plan-rail { position: relative; height: 10px; border-radius: 8px; overflow: hidden; background: var(--divider-color); }
    .plan-rail span { position: absolute; height: 100%; background: var(--dcm-accent, #0097e0); }
    .plan-rail .k-dhw_reheat { background: var(--dcm-hot-water-plan-color, #9e6dce); }
    .plan-rail .k-solar_boost { background: var(--dcm-solar-color, #b37700); }
    .plan-rail .k-coast { background: var(--dcm-heat-coast-color, #6c8499); }
    .plan-rail-hours { display: flex; justify-content: space-between; gap: 4px; padding-top: 5px;
      color: var(--secondary-text-color); font-size: .72em; font-variant-numeric: tabular-nums; }
    .st-summary { display: grid; gap: 0; border: 1px solid var(--divider-color); border-radius: 12px; padding: 0 12px; }
    .st-summary > div { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; padding: 8px 0; overflow-wrap: anywhere; }
    .st-summary > div + div { border-top: 1px solid var(--divider-color); }
    .st-summary dt, .st-summary dd { margin: 0; }
    .st-summary dd { text-align: end; font-weight: 650; }
    .settings-source-status { display: inline-block; font-size: .79em; font-weight: 650;
      padding: 2px 6px; border-radius: 999px; background: var(--secondary-background-color);
      color: var(--secondary-text-color); margin-inline-start: 4px; }
    .settings-hero { padding: clamp(10px, 2.4cqi, 16px); }
    .settings-hero .hv { margin-block: 4px; }
    .tab.on { color: var(--primary-text-color); background: color-mix(in srgb, var(--dcm-accent, #0097e0) 8%, transparent); }
    .plan-state { padding: 3px 0 5px; }
    .plan-state h3 { margin: 0 0 4px; font-size: 1.12em; }
    .plan-state p, .plan-context ul { margin: 0; color: var(--secondary-text-color); font-size: .88em; }
    .plan-context ul { padding: 6px 0 0 20px; }
    .plan-context li + li { margin-top: 5px; }
    .plan-blueprint { border-top: 1px solid var(--divider-color); margin-top: 8px; padding-top: 6px; }
    .plan-blueprint a { color: var(--primary-color, #0074a8); font-weight: 700; overflow-wrap: anywhere; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip { font-size: .78em; font-weight: 700; border-radius: 999px; padding: 2px 9px; background: var(--secondary-background-color); border: 1px solid var(--divider-color); }
    .chip.k-cheap { border-color: #43A047; } .chip.k-expensive { border-color: #E53935; } .chip.k-solar { border-color: #FFB300; } .chip.k-mild { border-color: #0097E0; }
    h4 { margin: 4px 0 0; font-size: .82em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); }
    .tw { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: .86em; color: inherit; }
    th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid var(--divider-color); }
    th { font-size: .78em; color: var(--secondary-text-color); font-weight: 700; }
    td.r, th.r { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; } td.neg { color: #C62828; }
    .hw-native-schedule, .hw-boiler-activity { border-top: 1px solid var(--divider-color); padding-top: 9px; margin-top: 9px; }
    .hw-native-schedule div, .hw-boiler-activity li { font-size: .86em; }
    .hw-native-schedule ul { display: flex; flex-wrap: wrap; gap: 4px; list-style: none; margin: 5px 0; padding: 0; }
    .hw-native-schedule li { font-size: .79em; padding: 3px 6px; border: 1px solid var(--divider-color); border-radius: 6px; }
    .hw-native-schedule small, .hw-boiler-activity small { color: var(--secondary-text-color); }
    .hw-activity-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 5px 8px; }
    .hw-activity-head .hw-basis { padding: 2px 6px; border-radius: 100px; border: 1px solid var(--divider-color); }
    .hw-activity-head .is-heating { border-color: var(--hw-actual); color: var(--primary-text-color); }
    .hw-boiler-activity ol { padding: 0; margin: 6px 0 0; list-style: none; }
    .hw-boiler-activity li { padding: 4px 0 4px 8px; border-inline-start: 2px solid var(--hw-actual); }
    .hw-boiler-activity time { font-weight: 700; font-variant-numeric: tabular-nums; }
  `;
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
