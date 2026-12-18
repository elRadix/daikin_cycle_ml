/* Existing settings and navigation to native control. */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: {
      house: "Uses the house settings", house_lvl: "Uses the house settings, {n} step(s) wider after it hunted",
      own: "Own settings: {n} differ from the house settings", own_ok: "Own settings: equal to the house settings",
    },
    nl: {
      house: "Gebruikt de huisinstellingen", house_lvl: "Gebruikt de huisinstellingen, {n} stap(pen) ruimer na pendelen",
      own: "Eigen instellingen: {n} wijken af van de huisinstellingen", own_ok: "Eigen instellingen: gelijk aan de huisinstellingen",
    },
    fr: {
      house: "Utilise les réglages de la maison", house_lvl: "Utilise les réglages de la maison, {n} cran(s) plus large après des allers-retours",
      own: "Réglages propres : {n} diffèrent de ceux de la maison", own_ok: "Réglages propres : égaux à ceux de la maison",
    },
    it: {
      house: "Usa le impostazioni della casa", house_lvl: "Usa le impostazioni della casa, {n} passo/i più ampie dopo le oscillazioni",
      own: "Impostazioni proprie: {n} diverse da quelle della casa", own_ok: "Impostazioni proprie: uguali a quelle della casa",
    },
  };
  const tx = (lang) => T[lang] || T.en;
  const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_, k) => (v[k] === undefined || v[k] === null ? "" : String(v[k])));
  function badge(c, auto) {
    const bp = (c.a.blueprints || {})[auto] || {}, t = tx(c.lang), esc = P.data.esc;
    if (bp.house === undefined) return "";
    const n = (bp.sync || []).length;
    const label = bp.house ? (bp.level ? fill(t.house_lvl, {n:bp.level}) : t.house) : n ? fill(t.own, {n}) : t.own_ok;
    return `<div class="bss${bp.house ? " house" : ""}" data-bs="${bp.house ? "house" : "own"}">${esc(label)}</div>`;
  }

  const STYLE = `
    .bss { margin-top: 4px; font-size: .86em; color: var(--secondary-text-color); } .bss.house { color: #43A047; }
  `;

  const PLANNER = {
    en: ["Open Planner & Control", "NCO", "Planner is not on this view. The previous controls are shown below."],
    nl: ["Open Planner & regeling", "NCO", "Planner staat niet in deze weergave. De vorige bediening staat hieronder."],
    fr: ["Ouvrir Planificateur et pilotage", "NCO", "Le Planificateur n’est pas dans cette vue. Les anciennes commandes sont ci-dessous."],
    it: ["Apri Pianificazione e controllo", "NCO", "La Pianificazione non è in questa vista. I comandi precedenti sono qui sotto."],
  };

  function plannerLink(lang) {
    const [label, note] = PLANNER[lang], esc = P.data.esc;
    return `<div class="note" data-planner-control><button type="button" class="go" data-act="bp-planner">${esc(label)} →</button> <span>${esc(note)}</span></div>`;
  }

  function openPlanner(card, lang) {
    const entry = card._lastModel?.ids?.cycle_state;
    if (entry && !window.dispatchEvent(new CustomEvent("dcm-open-planner-control", { cancelable: true, detail: { entry } }))) {
      return;
    }
    card._ui.ctlLegacy = true;
    card._ui.ctlMsg = PLANNER[lang][2];
    card._draw();
  }

  Object.assign(P, { bpsync: { T, badge, plannerLink, openPlanner, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
