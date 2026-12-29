/*
 * Daikin Cycle ML — Planner card: the look of every tab (#1828).
 * Part of custom:daikin-planner-card (see daikin-planner-card.js).
 * Text and surfaces follow the Home Assistant theme; the soft greys are
 * transparent, so they work on any card colour, light or dark.
 */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const C = { water: "#257de0", heat: "#f47230", sun: "#f7cf73", sunInk: "#a86f00", night: "#6a4ce2", ice: "#5fb6cf",
    use: "#c8bdf4", battery: "#5fae8b", grid: "#c5ccd3", ok: "#00761a", past: "#9dc8f7" };
  const ICONS = {
    drop: '<path d="M12 3c4 5 6 7.6 6 11a6 6 0 0 1-12 0c0-3.4 2-6 6-11z"/>',
    heat: '<path d="M12 3c1 4 5 5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .5 1.5 1.5 2 1.5 2C10 8 11 5 12 3z"/>',
    home: '<path d="M4 11l8-7 8 7v9H4z"/><path d="M10 20v-6h4v6"/>',
    moon: '<path d="M19 14.500A8 8 0 1 1 10 4.500a6.500 6.500 0 0 0 9 10z"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.600 5.600L7 7M17 17l1.400 1.400M5.600 18.400L7 17M17 7l1.400-1.400"/>',
    cloud: '<path d="M7 18h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 11.500 3.300 3.300 0 0 0 7 18z"/>',
    rain: '<path d="M7 14h10a4 4 0 0 0 .5-8A6 6 0 0 0 6 7.500 3.300 3.300 0 0 0 7 14z"/><path d="M8 18l-1 2M12 18l-1 2M16 18l-1 2"/>',
    snow: '<path d="M12 3v18M4.200 7.500l15.600 9M19.800 7.500l-15.600 9"/>',
    ok: '<path d="M5 13l4 4 10-10"/>',
    gear: '<path d="M5 7h14M5 12h14M5 17h14"/><circle class="fill" cx="9" cy="7" r="2"/><circle class="fill" cx="15" cy="12" r="2"/><circle class="fill" cx="8" cy="17" r="2"/>',
    pause: '<path d="M9 6v12M15 6v12"/>',
    plug: '<path d="M9 3v5M15 3v5M7 8h10v4a5 5 0 0 1-10 0zM12 17v4"/>',
    tune: '<path d="M4 8h9M17 8h3M4 16h3M11 16h9"/><circle cx="15" cy="8" r="2"/><circle cx="9" cy="16" r="2"/>',
    cal: '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M8 3v4M16 3v4"/>',
    shield: '<path d="M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z"/>',
    curve: '<path d="M4 6c5 0 6 12 16 12"/>',
    ask: '<path d="M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 18v.01"/>',
  };
  const E = (v) => P.model.esc(v);
  const icon = (name, color = "currentColor", size = 20) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${color}"`
    + ` stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.ok}</svg>`;
  const round = (name, color) => `<span class="dp-ci" style="background:${color}18">${icon(name, color, 18)}</span>`;
  const TONE = { act: "g", ask: "b", advise: "b" };
  const pill = (text, tone = "n", extra = "") => (text ? `<i class="dp-pill dp-${tone}"${extra}>${E(text)}</i>` : "");
  /* body is ready-made HTML; every other argument is plain text */
  const hero = (name, color, title, text, body = "") => `<div class="dp-now"><span class="dp-big" style="background:${color}1c">${icon(name, color, 26)}</span>`
    + `<div><h2>${E(title)}</h2>${text ? `<p>${E(text)}</p>` : ""}${body}</div></div>`;
  const row = (name, color, time, title, sub, end = "") => `<div class="dp-row">${round(name, color)}${time ? `<time>${E(time)}</time>` : ""}`
    + `<div><b>${E(title)}</b>${sub ? `<small>${E(sub)}</small>` : ""}</div>${end}</div>`;
  /* A fold keeps the state the user left it in; `open` is only its first state. */
  const fold = (m, id, title, sub, body, open = false) => (body ? `<details class="dp-fold" data-dp-fold="${id}"${m.folds?.get(id) ?? open ? " open" : ""}>`
    + `<summary><span><b>${E(title)}</b>${sub ? `<small>${E(sub)}</small>` : ""}</span></summary><div class="dp-db">${body}</div></details>` : "");
  const table = (rows) => (rows.length ? `<table class="dp-kv"><tbody>${rows.map(([k, v]) => `<tr><td>${E(k)}</td><td>${E(v)}</td></tr>`).join("")}</tbody></table>` : "");
  const legend = (items) => `<div class="dp-leg">${items.map(([color, text, dashed]) =>
    `<span><i style="${dashed ? `border:2px dashed ${color}` : `background:${color}`}"></i>${E(text)}</span>`).join("")}</div>`;
  const seg = (label, items) => `<span class="dp-seg" role="group" aria-label="${E(label)}">${items.map(([attrs, text, on, off]) =>
    `<button type="button" ${attrs} aria-pressed="${!!on}" class="${on ? "on" : ""}"${off ? ` disabled title="${E(off)}"` : ""}>${E(text)}</button>`).join("")}</span>`;
  const more = (attrs, text) => `<button type="button" class="dp-more" ${attrs}>${E(text)} ›</button>`;
  const back = (attrs, text, label) => `<button type="button" class="dp-back" ${attrs} aria-label="${E(text === label ? text : text + " · " + label)}">‹ <b>${E(text)}</b></button>`;
  const old = (html, kind = "") => (html ? `<div class="dp-old${kind}">${html}</div>` : "");

  const style = `
    :host{--dp-ink:var(--primary-text-color,#191919);--dp-mut:var(--secondary-text-color,#5f6670);--dp-body:color-mix(in srgb,var(--dp-ink) 78%,transparent);
      --dp-soft:color-mix(in srgb,#5f7d99 7%,transparent);--dp-mid:color-mix(in srgb,#5f7d99 11%,transparent);--dp-line:color-mix(in srgb,#5f7d99 19%,transparent);
      --dp-paper:var(--ha-card-background,var(--card-background-color,#fff));--dp-link:#1b64be;--dp-g:#dff3e3;--dp-gi:#0a5a1c;--dp-b:#e1eefc;--dp-bi:#134a8c;
      --dp-n:#eceff2;--dp-ni:#444;--dp-ask:#fff6e0;--dp-askl:#f2d089;--dp-on:#0a5a1c}
    :host(.dp-dark){--dp-soft:color-mix(in srgb,#9db4cc 9%,transparent);--dp-mid:color-mix(in srgb,#9db4cc 15%,transparent);--dp-line:color-mix(in srgb,#9db4cc 22%,transparent);
      --dp-link:#8abbf5;--dp-g:#173a20;--dp-gi:#a5e3b2;--dp-b:#17324f;--dp-bi:#b1d4fb;--dp-n:#33383d;--dp-ni:#d4d9de;--dp-ask:#3a2f14;--dp-askl:#6f5a24;--dp-on:#1f7a35}
    ha-card{border-radius:var(--ha-card-border-radius,18px);color:var(--dp-ink)}
    ha-card.dp-shut>:not(#root,style){display:none!important}
    #root{padding:14px 14px 18px;font:15px/1.4 var(--ha-font-family-body,var(--paper-font-body1_-_font-family,Roboto,Arial,sans-serif));color:var(--dp-ink)}
    #root .body{display:block;padding:0;margin:0;min-width:0}#root .body:focus{outline:none}
    #root h2{margin:0;font-size:21px;line-height:1.25;font-weight:700}#root h3.dp-h{margin:18px 0 6px;padding:0;border:0;font-size:16px;font-weight:700;color:var(--dp-ink)}
    #root small{font-size:13px}.fill{fill:var(--dp-paper)}[hidden]{display:none!important}
    #root .dp-hd{display:flex;align-items:center;gap:12px;margin:0;padding:0 0 12px;border:0;background:none}
    #root .dp-hd .ic{width:42px;height:42px;border-radius:12px;display:grid;place-items:center;flex-shrink:0;color:#fff;background:#08779e}
    #root .dp-hd .hm{flex:1;min-width:0}#root .dp-hd .ht{font-size:17.5px;line-height:1.25;font-weight:800;letter-spacing:-.025em;white-space:normal;overflow-wrap:anywhere}
    #root .dp-hd .hs{font-size:11.2px;line-height:1.25;font-weight:500;margin-top:2px;color:var(--dp-mut);overflow-wrap:anywhere}
    .dp-gear{display:grid;place-items:center;flex-shrink:0;width:44px;height:44px;margin:0;padding:0;border:1px solid var(--dp-line);border-radius:9px;background:none;color:var(--dp-ink);cursor:pointer}
    @container (max-width:350px){#root .dp-hd{gap:8px}#root .dp-hd .ic{display:none}}
    .dp-gear[aria-expanded=true]{color:var(--dp-link);background:var(--dp-mid)}
    .dp-pill{font-style:normal;font-size:12.5px;line-height:1.4;font-weight:700;padding:4px 10px;border-radius:20px;white-space:nowrap}
    .dp-g{background:var(--dp-g);color:var(--dp-gi)}.dp-b{background:var(--dp-b);color:var(--dp-bi)}.dp-n{background:var(--dp-n);color:var(--dp-ni)}
    .dp-tabs{display:flex;justify-content:space-between;overflow-x:auto;scrollbar-width:none;border-bottom:1px solid var(--dp-line);margin:4px -4px 16px}
    .dp-tabs::-webkit-scrollbar{display:none}
    #root .dp-tabs .tab{display:block;flex:none;width:auto;min-width:0;min-height:44px;margin:0;padding:12px 4px;border:0;border-radius:0;background:none;box-shadow:none;color:var(--dp-mut);
      font-family:inherit;font-weight:600;font-size:inherit;line-height:1.4;white-space:nowrap;cursor:pointer}
    #root .dp-tabs .tab .tn{display:inline;font:inherit;white-space:nowrap}
    #root .dp-tabs .tab[aria-selected=true]{color:var(--dp-ink);box-shadow:inset 0 -3px ${C.water}}
    .dp-now{display:flex;gap:14px;align-items:center}.dp-now>div{min-width:0}.dp-big{display:grid;place-items:center;flex:0 0 52px;height:52px;border-radius:50%}
    .dp-now p{margin:2px 0 0;color:var(--dp-body)}
    .dp-nums{display:flex;flex-wrap:wrap;gap:4px 22px;margin:14px 0 4px;color:var(--dp-mut);font-size:13px}.dp-nums b{display:block;font-size:20px;line-height:1.4;color:var(--dp-ink)}
    .dp-sw{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:0 10px}
    .dp-seg{display:inline-flex;background:var(--dp-mid);border-radius:20px;padding:3px;font-size:13px}
    #root .dp-seg button{position:relative;margin:0;min-width:0;min-height:0;padding:5px 13px;border:0;border-radius:18px;background:none;color:inherit;font:inherit;font-weight:400;cursor:pointer}
    #root .dp-seg button::after{content:"";position:absolute;inset:-9px 0}
    #root .dp-seg button.on{background:var(--dp-paper);font-weight:700}#root .dp-seg button:disabled{opacity:.5;cursor:default}
    .dp-strip{display:block;width:100%;max-width:560px;height:auto;margin:6px 0 0}.dp-strip .ax,.dp-strip .nw{font-size:12px;fill:var(--dp-mut)}.dp-strip .nw{font-weight:700;fill:var(--dp-ink)}
    .dp-strip .lane{fill:var(--dp-soft)}.dp-strip .plan{fill:var(--dp-paper)}
    .dp-leg{display:flex;flex-wrap:wrap;gap:2px 16px;margin-top:4px;font-size:13px;color:var(--dp-body)}.dp-leg i{display:inline-block;box-sizing:border-box;width:12px;height:12px;border-radius:3px;margin-right:6px;vertical-align:-1px}
    .dp-row{box-sizing:border-box;display:flex;gap:12px;align-items:center;width:100%;margin:0;padding:10px 0;border:0;border-top:1px solid var(--dp-mid);border-radius:0;background:none;color:inherit;font:inherit;text-align:start}
    .dp-cmp{display:block;margin:0 0 10px;color:var(--dp-mut);font-size:13px}li>.dp-cmp{margin-left:48px}
    button.dp-row{cursor:pointer}.dp-row>div{flex:1;min-width:0;overflow-wrap:anywhere}.dp-row time{flex:none;width:min-content;min-width:62px;font-weight:700;font-size:14px}
    .dp-row small,.dp-fold summary small,.dp-lg summary small{display:block;color:var(--dp-mut);font-size:13px;font-weight:400}
    .dp-ci{display:grid;place-items:center;flex:0 0 36px;height:36px;border-radius:50%}.dp-ch{color:var(--dp-mut);font-size:20px}
    #root .dp-more{display:block;width:100%;min-height:44px;margin:0;padding:14px 0 2px;border:0;border-top:1px solid var(--dp-mid);border-radius:0;background:none;color:var(--dp-link);font-family:inherit;font-weight:600;font-size:14px;line-height:1.4;text-align:start;cursor:pointer}
    #root .dp-back,dcm-native-preferences .dp-back{display:block;min-height:44px;margin:-12px 0 2px;padding:0;border:0;background:none;color:var(--dp-link);font-family:inherit;font-weight:400;font-size:18px;line-height:1.4;text-align:start;cursor:pointer}
    .dp-back b{margin-left:4px;color:var(--dp-ink)}
    .dp-fold,.dp-lg{border-top:1px solid var(--dp-mid)}
    .dp-fold>summary,.dp-lg>summary{display:flex;align-items:center;gap:12px;box-sizing:border-box;min-height:44px;margin:0;padding:12px 0;list-style:none;cursor:pointer;color:inherit;font-size:15px}
    .dp-fold>summary::-webkit-details-marker,.dp-lg>summary::-webkit-details-marker{display:none}.dp-fold>summary::before,.dp-lg>summary::before{content:none!important}
    .dp-fold>summary>span,.dp-lg>summary>span:not(.dp-ci){flex:1;min-width:0;overflow-wrap:anywhere}
    .dp-fold>summary::after,.dp-lg>summary::after{content:"›";font-size:20px;color:var(--dp-mut);transition:.1s}.dp-fold[open]>summary::after,.dp-lg[open]>summary::after{transform:rotate(90deg)}
    .dp-db{padding:0 0 14px;font-size:14px;min-width:0}.dp-db>p{margin:0 0 10px;color:var(--dp-body)}.dp-db>p b{color:var(--dp-ink)}
    .pc-about>small{display:block;margin:4px 0;line-height:1.4;overflow-wrap:anywhere}
    #root table.dp-kv{width:100%;border-collapse:collapse;margin:0 0 8px;font-size:14px}#root .dp-kv td{padding:6px 0;border:0;color:var(--dp-body);text-align:start;overflow-wrap:anywhere}#root .dp-days td:first-child{white-space:nowrap}#root .dp-kv td:last-child{padding-left:12px;text-align:end;font-weight:600;color:var(--dp-ink)}
    .dp-wx{display:flex;justify-content:space-between;background:var(--dp-soft);border-radius:12px;padding:10px 14px;margin-bottom:8px;text-align:center}.dp-wx div{display:grid;justify-items:center;gap:3px;color:var(--dp-ink)}
    .dp-note{color:var(--dp-mut);font-size:13px;margin:12px 0}.dp-sub{margin:4px 0 0;color:var(--dp-body)}
    .dp-tk{display:flex;gap:18px;align-items:center}.dp-tk>div{min-width:0}.dp-tk p{margin:4px 0 0;color:var(--dp-body)}.dp-tk svg{flex:none}.dp-tk text{fill:#191919;font-weight:700}
    .dp-sh{display:flex;gap:2px;height:16px;border-radius:5px;overflow:hidden;margin:10px 0 8px}
    .dp-hero{background:color-mix(in srgb,${C.water} 8%,transparent);border-radius:14px;padding:12px 16px;margin-top:10px}.dp-hero small{display:block;color:var(--dp-mut)}.dp-hero b{font-size:32px;line-height:1.4;margin-right:10px}
    .dp-ask{background:var(--dp-ask);border:1px solid var(--dp-askl);border-radius:14px;padding:14px 16px;margin:0 0 14px}.dp-ask p{margin:4px 0 12px;font-size:14px;color:var(--dp-body)}
    .dp-lg .dp-db{font-size:14px;color:var(--dp-body)}.dp-lg .dp-db p{margin:0;padding:4px 0}.dp-lg .dp-db p b{color:var(--dp-ink)}.dp-lg .dp-db .dp-btn{margin-top:10px}
    #root .notice-facts{display:block;margin:0;font-size:14px}#root .notice-facts div{display:flex;justify-content:space-between;gap:12px;padding:6px 0}#root .notice-facts dt{color:var(--dp-body)}#root .notice-facts dd{color:var(--dp-ink);text-align:end}
    .dp-pau{background:var(--dp-soft);border-color:var(--dp-line);margin:12px 0 0}
    #root .dp-btn,#root .btn,#root .pc-action,#root .hw-plan7 .btn{box-sizing:border-box;display:inline-block;width:auto;min-height:44px;margin:0 8px 8px 0;padding:0 20px;border:1px solid color-mix(in srgb,#5f7d99 38%,transparent);border-radius:22px;
      background:var(--dp-paper);color:var(--dp-ink);font-family:inherit;font-weight:600;font-size:15px;line-height:1.3;cursor:pointer;text-decoration:none}
    #root a.pc-action{line-height:42px}#root .btn:disabled,#root .dp-btn:disabled{opacity:.5;cursor:default}
    #root .btn.pri,#root .dp-btn.pri,#root .pc-action-primary{background:#1b64be;border-color:#1b64be;color:#fff}
    #root .dp-full,#root .dp-boost>summary{display:grid;place-items:center;width:100%;margin:14px 0 0}
    #root .dp-boost>summary{list-style:none;margin-bottom:12px!important}.dp-boost>summary::-webkit-details-marker{display:none}.dp-boost>summary::before{content:none!important}
    #root :is(button,summary,select,input,a):focus-visible{outline:2px solid var(--dp-link);outline-offset:2px}
    .dp-gap{height:12px}[data-dp-fold=rest]>summary b{color:var(--dp-link);font-weight:600;font-size:14px}[data-dp-fold=rest]:not([open])>summary::after{color:var(--dp-link)}
    #root .sbar .btn{margin:0;padding:0 14px}.sbar .sp{display:none}.sbar .pri{order:-1}.dp-old .sf{font-size:14px}.dp-old .sf small{font-size:13px}.dp-old .sf>span{font-weight:600}
    @container (max-width:350px){.dp-row time~.dp-pill{display:none}}:host(.dp-dark) :is(.dp-ci,.dp-big) svg{filter:brightness(1.6)}
    .dp-list{list-style:none;margin:0;padding:0}.dp-list li{margin:0;padding:0}.dp-list li>.btn{margin:0 0 10px 48px}
    #root .planner-footer{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;margin:12px 0 0;padding:0;border:0;color:var(--dp-mut);font-size:13px}
    ${oldStyle()}`;

  /* The detailed views keep their own content; here they lose their boxes, so a fold holds one calm list. */
  function oldStyle() {
    const boxes = ".summary-panel,.sect,.sg,.pc-setup-box,.pc-hero,.hw-plan7,.hw-goal,.hw-best,.hw-summary,.hw-boiler-activity,.hw-reason,.hw-standing-loss,.plan-estimates,.settings-hero,.input-freshness,.act,.tlx,.hw-blueprint,.note";
    return `
    .dp-old{min-width:0;font-size:14px}.dp-old>*:first-child{margin-top:0}
    .dp-old :is(${boxes}),.dp-old:is(${boxes}){margin:0 0 14px;padding:0;border:0;border-radius:0;background:none;box-shadow:none}
    .dp-old .note,.dp-body-note{color:var(--dp-body);font-size:14px}
    #root .dp-old .note.warn,#root .note.warn{margin:0 0 14px;padding:10px 14px;border:1px solid var(--dp-askl);border-radius:12px;background:var(--dp-ask);color:var(--dp-ink)}
    .dp-old :is(h3,h4){margin:12px 0 6px;padding:0;border:0;font-size:15px;font-weight:700;text-transform:none;letter-spacing:0;color:var(--dp-ink)}
    .dp-old .muted{font-size:13px;color:var(--dp-mut)}
    .dp-old :is(.kpi,.summary-tile){border:0;background:var(--dp-soft);border-radius:12px;box-shadow:none}
    .dp-old summary{min-height:44px;display:flex;align-items:center;color:var(--dp-link);font-weight:600;font-size:14px;cursor:pointer}
    .dp-old summary>*{color:var(--dp-ink)}
    .dp-old .hw-goal:has(.hw-goal-pick)>.hw-goal-head{display:none}#root .hw-goal-pick{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin:0 0 8px}#root .hw-goal-pick .btn{margin:0}
    #root .hw-goal-pick .btn:is([data-hw-target=less],[data-hw-target=more]){width:44px;padding:0;font-size:20px}#root .hw-goal-pick output{min-width:0;font-size:24px;font-weight:700}
    #root .hw-plan7>h4:first-of-type,#root .hw-plan7-row>:is(small,.hw-plan7-badge){position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
    #root .hw-plan7{display:flex;flex-direction:column}.dp-old .hw-plan7>p{order:9}.dp-old .hw-plan7>.hw-plan7-axis{order:7}.dp-old .hw-plan7>.hw-plan7-key{order:8}
    #root .hw-plan7-day{margin:0}#root .hw-plan7-row{position:relative;grid-template-columns:28px minmax(0,1fr);column-gap:0;min-height:28px;padding:4px 0;border-radius:6px}
    #root .hw-plan7-row b{font-size:13px;font-weight:400;color:var(--dp-mut)}#root .hw-plan7-row b::first-letter{text-transform:lowercase}#root .hw-plan7-day.is-today b{font-weight:700;color:var(--dp-ink)}
    #root .hw-plan7-track{height:20px;border-radius:5px;background:var(--dp-soft)}#root .hw-plan7 i.use{background:${C.use}}#root .hw-plan7 i.run:not(.is-eco,.is-tip,.is-doubt){background:${C.water}}#root .hw-plan7 i.run{top:2px;bottom:2px}
    #root .hw-plan7-axis{grid-template-columns:28px minmax(0,1fr);column-gap:0;padding:0}#root .hw-plan7-axis em{font-size:12px}#root .hw-plan7-axis em:first-child{transform:none}#root .hw-plan7-axis em:last-child{transform:translateX(-100%)}
    #root .hw-plan7-key{margin:4px 0 10px!important;font-size:13px;color:var(--dp-body)}#root .hw-plan7-key i{width:12px!important;height:12px!important}
    #root .hw-plan7-day.is-open{padding:0 0 8px;background:var(--dp-soft);box-shadow:none;border-radius:12px}`;
  }

  P.look = { C, icon, round, TONE, pill, hero, row, fold, table, legend, seg, more, back, old, style };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
