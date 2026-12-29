/*
 * Daikin Efficiency card — shared layout pieces (#617).
 *
 * - sec(): a section as a row that opens and closes (<details>), with a
 *   one-line summary and a level dot. Rows that need attention (watch /
 *   bad) open by themselves; what the viewer opens or closes is kept in
 *   the browser (localStorage, per viewer, optional).
 * - stats(): now / min / avg / max of every line of a graph over the
 *   chosen time range. The mean is time-weighted (a value holds until the
 *   next sample, as in Home Assistant's history).
 * - status(): one status line at the top of a tab.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const KEY = "dcm-efficiency-open";
  const W = {
    de: { last: "Zuletzt im Fenster", now: "Jetzt", min: "Min.", avg: "Ø", max: "Max." },
    en: { last: "Last in view", now: "Now", min: "Min", avg: "Avg", max: "Max" },
    pl: { last: "Ostatnia w widoku", now: "Teraz", min: "Min", avg: "Śr.", max: "Max" },
    nl: { last: "Laatste in venster", now: "Nu", min: "Min", avg: "Gem", max: "Max" },
    fr: { last: "Dernier de la période", now: "Actuel", min: "Min", avg: "Moy", max: "Max" },
    it: { last: "Ultimo visibile", now: "Ora", min: "Min", avg: "Media", max: "Max" },
  };

  const LABELS = {
    en: ["Reported today", "Weekly performance", "COP by period", "Heating curve evidence",
      "Compare measured operating points with the fitted and existing curves before changing a setting.",
      "Days used: {n}", "Operating totals and weather context", "Current settings and advice", "Review the curve before making a change",
      "No changes made", "Diagnostics here", "Planner manages the control functions", "Review control history and diagnostics here.",
      "Hour-by-hour COP by operating mode. Gaps mean no valid reading.", "Suggested at {v} outside", "Room target", "Hourly COP range"],
    pl: ["Zgłoszone dzisiaj", "Wyniki tygodniowe", "COP według okresu", "Dane o krzywej grzewczej",
      "Przed zmianą ustawienia porównaj zmierzone punkty pracy z krzywą dopasowaną i obecną.",
      "Uwzględnione dni: {n}", "Sumy pracy i warunki pogodowe", "Obecne ustawienia i zalecenia", "Sprawdź krzywą przed wprowadzeniem zmiany",
      "Niczego nie zmieniono", "Diagnostyka jest tutaj", "Funkcjami sterującymi zarządza Planner", "Tutaj sprawdzisz historię sterowania i diagnostykę.",
      "COP godzina po godzinie według trybu pracy. Przerwy oznaczają brak prawidłowego odczytu.", "Zalecane przy {v} na zewnątrz", "Temperatura zadana", "Zakres godzinowego COP"],
    nl: ["Vandaag gemeld", "Rendement deze week", "COP per periode", "Onderbouwing van de stooklijn",
      "Vergelijk gemeten werkpunten met de berekende en huidige stooklijn voordat je iets wijzigt.",
      "Gebruikte dagen: {n}", "Bedrijfstotalen en weerscontext", "Huidige instellingen en advies", "Bekijk de stooklijn voor je iets wijzigt",
      "Niets gewijzigd", "Diagnose staat hier", "Beheer de regelingen in Planner", "Bekijk hier de regelhistorie en diagnose.",
      "COP per uur en per bedrijfsmodus. Een lege plek betekent geen geldige meting.", "Advies bij {v} buiten", "Kamertemperatuurdoel", "COP-bereik per uur"],
    fr: ["Relevés du jour", "Rendement hebdomadaire", "COP par période", "Données de la loi d’eau",
      "Comparez les points mesurés aux courbes ajustée et actuelle avant de modifier un réglage.",
      "Jours utilisés : {n}", "Totaux de fonctionnement et météo", "Réglages actuels et conseil", "Consultez la loi d’eau avant de la modifier",
      "Aucun changement effectué", "Diagnostic ici", "Gérez les fonctions dans le Planificateur", "Consultez ici l’historique de pilotage et le diagnostic.",
      "COP par heure et par mode. Un blanc indique une mesure non disponible.", "Conseil à {v} dehors", "Consigne ambiante", "Plage de COP horaires"],
    it: ["Dati di oggi", "Rendimento settimanale", "COP per periodo", "Dati della curva climatica",
      "Confronta i punti misurati con le curve stimata e attuale prima di modificare un’impostazione.",
      "Giorni usati: {n}", "Totali di funzionamento e meteo", "Impostazioni attuali e consiglio", "Controlla la curva prima di modificarla",
      "Nessuna modifica effettuata", "Diagnostica qui", "Gestisci le funzioni nella Pianificazione", "Consulta qui la cronologia del controllo e la diagnostica.",
      "COP orario per modalità. Uno spazio vuoto indica una misura non disponibile.", "Consiglio a {v} esterni", "Temperatura ambiente obiettivo", "Intervallo COP orari"],
    de: ["Daten von heute", "Wochenleistung", "COP je Zeitraum", "Heizkurvendaten",
      "Vergleiche die Messpunkte mit der berechneten und der aktuellen Kurve, bevor du eine Einstellung änderst.",
      "Verwendete Tage: {n}", "Betriebssummen und Wetter", "Aktuelle Einstellungen und Empfehlung", "Prüfe die Kurve, bevor du sie änderst",
      "Keine Änderung vorgenommen", "Diagnose hier", "Funktionen in der Planung verwalten", "Hier findest du den Steuerungsverlauf und die Diagnose.",
      "COP je Stunde und Betriebsart. Eine Lücke bedeutet, dass kein Messwert vorliegt.", "Empfehlung bei {v} außen", "Raumsolltemperatur", "Bereich der Stunden-COP"],
  };
  const names = ["today", "week", "period", "curve", "curveNote", "days", "operating", "settings", "review",
    "advice", "ctlKicker", "ctlTitle", "ctlNote", "hourNote", "atOutside", "roomTarget", "hourRange"];
  const design = (lang) => Object.fromEntries((LABELS[lang] || LABELS.en).map((text, i) => [names[i], text]));

  function lead(kicker, title, note, badge) {
    const e = P.data.esc;
    return `<section class="eff-lead"><div class="eff-lead-meta"><span>${e(kicker)}</span>`
      + (badge ? `<b class="eff-basis">${e(badge)}</b>` : "") + `</div><h3>${e(title)}</h3>`
      + (note ? `<p>${e(note)}</p>` : "") + `</section>`;
  }

  function frame(title, note, body) {
    const e = P.data.esc;
    return `<section class="eff-frame"><h4>${e(title)}</h4>` + (note ? `<p>${e(note)}</p>` : "") + body + `</section>`;
  }

  /* Today electricity presentation keeps the independent meter-only amount
     out of the denominator of its per-mode COP. */
  function todayEnergy(attrs) {
    const n = P.data.num;
    const observed = k => n(attrs[k + "_observed_el_kwh"]) ?? n(attrs[k + "_el_kwh"]);
    return {
      el: observed("total"), th: n(attrs.total_th_kwh),
      unpairedEl: n(attrs.total_unpaired_el_kwh), unpairedDuration: n(attrs.total_unpaired_duration_s),
      modes: ["heating", "dhw", "cooling"].map(k => ({
        k, el: observed(k), pairedEl: n(attrs[k + "_el_kwh"]), th: n(attrs[k + "_th_kwh"]),
      })),
    };
  }

  function todayEnergyModes(modes, t, f, ui) {
    const esc = P.data.esc;
    const rows = modes.filter(x => (x.el || 0) > 0 || (x.th || 0) > 0);
    if (!rows.length) return "";
    const body = rows.map(x => {
      const paired = x.pairedEl ?? x.el;
      return `<div class="mr"><span>${esc(t[x.k])}</span><span>${esc(f.n1(x.el))} kWh ${esc(t.elec)}</span>`
        + `<span>${esc(f.n1(x.th))} kWh ${esc(t.heat_out)}</span><b>COP ${esc(f.n2(paired > 0 ? x.th / paired : null))}</b></div>`;
    }).join("");
    return sec(ui, "today-mode", t.by_mode, rows.map(x => t[x.k]).join(" · "), "", `<div class="mt">${body}</div>`);
  }

  function loadOpen() {
    try {
      const v = JSON.parse(window.localStorage.getItem(KEY) || "{}");
      return v && typeof v === "object" && !Array.isArray(v) ? v : {};
    } catch (err) {
      return {};
    }
  }

  function saveOpen(open) {
    try { window.localStorage.setItem(KEY, JSON.stringify(open)); } catch (err) { /* private window: the defaults apply */ }
  }

  const isOpen = (ui, id, lvl) => (ui && ui.open && typeof ui.open[id] === "boolean" ? ui.open[id] : lvl === "watch" || lvl === "bad");

  /* a row that opens and closes; body is HTML; sum and title are text */
  function sec(ui, id, title, sum, lvl, body) {
    const esc = P.data.esc;
    return `<details class="sec" data-sec="${esc(id)}"${isOpen(ui, id, lvl) ? " open" : ""}><summary>`
      + `<i class="lv ${lvl || ""}"></i><span class="st-t">${esc(title)}</span><span class="st-s">${esc(sum || "")}</span></summary>`
      + `<div class="sb">${body}</div></details>`;
  }

  /* the viewer opened or closed a row: remember it (no redraw needed) */
  function onToggle(card, ev) {
    const path = ev.composedPath ? ev.composedPath() : [ev.target];
    const el = path[0];
    if (!el || !el.getAttribute || !el.getAttribute("data-sec")) return;
    const id = el.getAttribute("data-sec");
    if (!card._ui.open) card._ui.open = {};
    if (card._ui.open[id] === el.open) return;
    card._ui.open[id] = el.open;
    saveOpen(card._ui.open);
  }

  const TAB_ICON = { live: "↯", today: "☀", eff: "▥", curve: "↗", advice: "◇", control: "⚙" };
  function tabButton(k, selected, t, lv) {
    const esc = P.data.esc;
    const full = t["tab_" + k], compact = k === "eff" ? "COP" : t["tab_" + k + "_short"];
    const short = compact && compact !== full ? compact : "";
    const status = lv === "bad" || lv === "watch" ? t["lvl_" + lv] : "";
    // WCAG Label in Name: the mobile-only abbreviation must also be in the spoken name.
    const name = short && !full.toLocaleLowerCase().includes(short.toLocaleLowerCase()) ? short + " · " + full : full;
    const accessible = short ? ` aria-label="${esc(name + (status ? " · " + status : ""))}"` : "";
    return `<button type="button" role="tab" id="eff-tab-${k}" class="tab${k === selected ? " on" : ""}" aria-selected="${k === selected}" title="${esc(full)}"${accessible} aria-controls="eff-panel" tabindex="${k === selected ? 0 : -1}" data-act="tab" data-tab="${k}">`
      + `<span class="ti" aria-hidden="true">${TAB_ICON[k]}</span><span class="tn">${short ? `<span class="eff-long-name">${esc(full)}</span><span class="eff-short-name">${esc(short)}</span>` : esc(full)}`
      + (status ? `<i class="tdot ${lv}" role="img" aria-label="${esc(status)}"></i>` : "") + `</span></button>`;
  }

  /* The active tab is the single tab stop; arrow/Home/End selects a tab. */
  function onTabKey(card, ev) {
    const current = ev.composedPath()[0];
    if (!current?.matches?.('[role="tab"]') || ev.altKey || ev.ctrlKey || ev.metaKey
        || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key)) return;
    const tabs = Array.from(current.closest('[role="tablist"]').querySelectorAll('[role="tab"]'));
    const direction = getComputedStyle(current).direction === "rtl" ? -1 : 1;
    const offset = (ev.key === "ArrowRight" ? 1 : -1) * direction;
    const index = ev.key === "Home" ? 0 : ev.key === "End" ? tabs.length - 1
      : (tabs.indexOf(current) + offset + tabs.length) % tabs.length;
    const tab = tabs[index].dataset.tab;
    ev.preventDefault();
    tabs[index].click();
    card.shadowRoot.getElementById("eff-tab-" + tab)?.focus();
  }

  function status(lvl, title, text, extra) {
    const esc = P.data.esc;
    return `<div class="stl ${lvl || "good"}"><b>${esc(title)}</b>${text ? `<span>${esc(text)}</span>` : ""}${extra || ""}</div>`;
  }

  /* one row per line: { l: label, c: colour, get: (sample) => number, d: decimals, u: unit, dash } */
  function summarize(samples, to, get, recorded = false) {
    let sum = 0, dur = 0, lo = null, hi = null, now = null;
    samples.forEach((s, i) => {
      const v = get(s);
      if (v === null || v === undefined || !Number.isFinite(v)) return;
      const next = samples[i + 1];
      const end = recorded && (!next || next.t - s.t > 300 || !Number.isFinite(get(next))) ? s.t : (next?.t ?? to);
      lo = lo === null ? v : Math.min(lo, v);
      hi = hi === null ? v : Math.max(hi, v);
      now = v;
      if (end > s.t) { sum += v * (end - s.t); dur += end - s.t; }
    });
    // A recorded point can establish the last reading and extrema, but
    // without measured elapsed time it cannot establish a weighted average.
    return { now, min: lo, max: hi, avg: dur > 0 ? sum / dur : (recorded ? null : now) };
  }

  function stats(win, lines, lang, f) {
    const esc = P.data.esc, w = W[lang] || W.en, samples = (win && win.samples) || [];
    if (!samples.length) return "";
    const fmt = (v, d) => (v === null ? "—" : d === 0 ? f.n0(v) : d === 2 ? f.n2(v) : f.n1(v));
    const rows = lines.map((x) => {
      const r = summarize(samples, win.to, x.get, win.recorded);
      if (r.now === null) return "";
      const u = x.u ? " " + x.u : "";
      return `<tr data-stat="${esc(x.k || x.l)}"><td><i style="background:${x.c}${x.dash ? ";opacity:.55" : ""}"></i>${esc(x.l)}</td>`
        + `<td class="now">${esc(fmt(r.now, x.d) + u)}</td><td>${esc(fmt(r.min, x.d))}</td><td>${esc(fmt(r.avg, x.d))}</td><td>${esc(fmt(r.max, x.d))}</td></tr>`;
    }).join("");
    if (!rows) return "";
    return `<table class="stats"><thead><tr><th></th><th>${esc(win.historical ? w.last : w.now)}</th><th>${esc(w.min)}</th><th>${esc(w.avg)}</th><th>${esc(w.max)}</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  const STYLE = `
    .eff-lead { padding: 14px; margin-block-end: 10px; border: 1px solid var(--divider-color);
      border-radius: var(--eff-hero-radius); background: var(--eff-tint); }
    .eff-lead-meta { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 5px 8px;
      color: var(--secondary-text-color); font-size: .75em; font-weight: 800; text-transform: uppercase; letter-spacing: .055em; }
    .eff-lead h3 { margin: 4px 0 0; font-size: 1.36em; font-weight: 800; line-height: 1.27; }
    .eff-lead p, .eff-frame p { margin: 5px 0 0; color: var(--secondary-text-color); line-height: 1.38; overflow-wrap: anywhere; }
    .eff-basis { padding: 3px 8px; border: 1px solid var(--divider-color); border-radius: 999px;
      background: var(--card-background-color); text-transform: none; letter-spacing: 0; }
    .eff-frame { padding: 11px 12px; margin: 0 0 10px; min-width: 0; border: 1px solid var(--divider-color); border-radius: var(--eff-radius); }
    .eff-short-name { display: none; }
    .eff-live-support { display: flex; flex-wrap: wrap; column-gap: 12px; row-gap: 4px; font-size: .85em; margin: 0 0 8px; color: var(--secondary-text-color); }
    .eff-frame h4 { margin: 0; font-size: 1.05em; }
    .eff-frame > :is(svg,.cwrap,.gauges) { margin-top: 8px; }
    .eff-frame .gauges { border: 0; padding: 0; }
    .eff-frame .legend { margin-top: 7px; }
    .eff-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 0 0 10px; }
    .eff-metrics.three { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .eff-metrics .tile { display: flex; flex-direction: column; border-top: 3px solid color-mix(in srgb, var(--eff-accent) 65%, var(--divider-color));
      background: var(--card-background-color); }
    .eff-metrics .tv { order: -1; font-size: 1.23em; }
    .eff-metrics .tl { font-size: .8em; text-transform: none; letter-spacing: 0; font-weight: 600; }
    .eff-link-row { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 6px;
      border: 1px solid var(--divider-color); border-radius: var(--eff-radius); padding: 7px 10px; margin: 8px 0; }
    .eff-link-row button { min-height: 44px; margin: 0; }
    [data-planner-control] button { min-height: 44px; border: 1px solid var(--eff-accent); margin: 0 0 4px;
      border-radius: 9px; color: var(--primary-text-color); background: var(--eff-tint); padding: 5px 10px; }
    .body > [data-planner-control] { background: transparent; padding: 0; border: 0; }
    .body > [data-planner-control] span { display: block; color: var(--secondary-text-color); }
    .eff-settings { display: grid; place-items: center; min-width: 44px; min-height: 44px; flex-shrink: 0;
      cursor: pointer; border: 1px solid var(--divider-color); border-radius: 9px; color: var(--primary-text-color);
      background: var(--card-background-color); }
    .eff-settings > span { display: grid; place-items: center; }
    .eff-settings:focus-visible, .eff-settings[aria-expanded="true"] { outline: 2px solid var(--eff-accent); outline-offset: 1px; }
    .eff-footer { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; padding: 0 14px; min-height: 44px;
      border-top: 1px solid var(--divider-color); color: var(--secondary-text-color); font-size: .82em; font-weight: 700; }
    .eff-footer .chip { font: inherit; border: 0; color: var(--primary-text-color); background: transparent; padding: 0 4px;
      min-height: 44px; max-width: 100%; display: inline-flex; align-items: center; }
    .eff-footer button.chip { text-decoration: underline; text-underline-offset: 2px; }
    .eff-footer button.chip:focus-visible { outline: 2px solid var(--eff-accent); outline-offset: -2px; }
    .chip, .dx, .vd, .adv, .stl { --eff-level: var(--eff-accent); }
    :is(.chip, .dx, .vd, .adv, .stl).good { --eff-level: #43A047; }
    :is(.chip, .dx, .vd, .adv, .stl).watch { --eff-level: #FB8C00; }
    :is(.chip, .dx, .vd, .adv, .stl).bad { --eff-level: #E53935; }
    .body > :first-child { margin-block-start: 0; }
    .tracker, .gauges, .tile, .panel, .specs, .note { border: 1px solid var(--divider-color); border-radius: var(--eff-radius); }
    .tracker, .gauges { padding: 10px 12px; }
    .tile, .panel { padding: 9px 10px; overflow-wrap: anywhere; }
    .body[data-eff-panel="today"] > .tiles { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .sect { font-size: 1em; margin: 14px 0 6px; overflow-wrap: anywhere; }
    .dx, .stl, .adv, .vd { border: 1px solid var(--divider-color); border-inline-start: 4px solid var(--eff-level);
      border-radius: var(--eff-radius); background: color-mix(in srgb, var(--eff-level) 8%, var(--card-background-color)); }
    .body[data-eff-panel="control"] > .dx:first-child { padding: 14px; border-radius: var(--eff-hero-radius); }
    .body[data-eff-panel="control"] > .dx:first-child .dh { font-size: 1.24em; font-weight: 800; }
    .body[data-eff-panel="control"] > .dx:first-child .da { color: var(--secondary-text-color); }
    details.sec { border: 1px solid var(--divider-color); border-radius: var(--eff-radius); margin-block: 6px; min-width: 0; }
    .body :is(button, summary, a):focus-visible { outline: 2px solid var(--eff-accent); outline-offset: -2px; }
    .body :is(.win, .ctl, .hh, .more) { min-height: 44px; }
    .body .go { max-width: 100%; white-space: normal; overflow-wrap: anywhere; text-align: start; }
    .body .wins { flex-wrap: wrap; }
    .win.on { color: var(--primary-text-color); background: var(--eff-tint); }
    @container (max-width: 599px) {
      .body[data-eff-panel="today"] > .tiles, .cells, .panels { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @container (max-width: 399px) {
      .eff-short-name { display: inline; }
      .eff-long-name { display: none; }
    }
    @container (max-width: 359px) {
      .tab { font-size: .73em; }
      .eff-metrics .tile { padding-inline: 6px; }
      .hr .pw { overflow-wrap: anywhere; }
    }
    details.sec > summary { list-style: none; display: grid; grid-template-columns: 10px minmax(0,1fr) auto 12px; gap: 8px; align-items: center;
      padding: 6px 10px; box-sizing: border-box; min-height: 44px; cursor: pointer; font-weight: 700; font-size: .92em; }
    details.sec > summary::-webkit-details-marker { display: none; }
    details.sec > summary::after { content: "›"; color: var(--secondary-text-color); transition: transform .15s; text-align: center; }
    details.sec[open] > summary::after { transform: rotate(90deg); }
    details.sec > summary:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: -2px; border-radius: 6px; }
    details.sec .lv { width: 9px; height: 9px; border-radius: 50%; background: var(--divider-color); }
    details.sec .lv.good { background: #43A047; } details.sec .lv.watch { background: #FB8C00; } details.sec .lv.bad { background: #E53935; } details.sec .lv.info { background: #1E88E5; }
    details.sec .st-t { min-width: 0; } details.sec .st-s { color: var(--secondary-text-color); font-weight: 500; font-size: .9em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 14em; }
    details.sec > .sb { padding: 8px 10px 10px; border-top: 1px solid var(--divider-color); min-width: 0; }
    @container (max-width: 420px) {
      details.sec > summary { grid-template-columns: 9px minmax(0, 1fr) minmax(0, .8fr) 12px; gap: 5px; }
      details.sec .st-s { white-space: normal; overflow-wrap: anywhere; }
    }
    .stl { border-radius: 12px; padding: 10px 12px; margin: 4px 0 10px; background: var(--secondary-background-color); border-left: 5px solid #43A047; }
    .stl.watch { border-left-color: #FB8C00; } .stl.bad { border-left-color: #E53935; } .stl.info { border-left-color: #1E88E5; }
    .stl b { display: block; font-size: 1.02em; line-height: 1.3; } .stl span { display: block; font-size: .86em; color: var(--secondary-text-color); margin-top: 2px; line-height: 1.35; }
    .stats { color:var(--primary-text-color); width: 100%; border-collapse: collapse; font-size: .78em; font-variant-numeric: tabular-nums; margin: 2px 0 4px; }
    .stats th { color: var(--secondary-text-color); font-weight: 600; text-align: right; padding: 2px 4px; }
    .stats td { text-align: right; padding: 2px 4px; white-space: nowrap; border-top: 1px solid var(--divider-color); }
    .stats th:first-child, .stats td:first-child { text-align: left; white-space: normal; }
    .stats td:first-child i { display: inline-block; width: 10px; height: 3px; border-radius: 2px; margin-right: 6px; vertical-align: middle; }
    .stats td.now { font-weight: 800; }
    @media (prefers-reduced-motion: reduce) { details.sec > summary::after { transition: none; } .st.on .dot { animation: none; } }
  `;

  Object.assign(P, { ui: { sec, isOpen, onToggle, tabButton, onTabKey, loadOpen, saveOpen, status, stats, summarize, design, lead, frame, todayEnergy, todayEnergyModes, STYLE, KEY } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
