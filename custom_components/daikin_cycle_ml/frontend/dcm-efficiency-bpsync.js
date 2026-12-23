/* Existing settings and navigation to native control. */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    pl: {
      house: "Korzysta z ustawień profilu budynku", house_lvl: "Korzysta z ustawień profilu budynku. Liczba kroków korekty po wykryciu wahań sterowania: {n}.",
      own: "Ustawienia własne. Liczba różnic względem profilu budynku: {n}", own_ok: "Ustawienia własne są zgodne z profilem budynku",
      sync: "Zastosuj ustawienia profilu budynku", sync_ask: "Zapisać te wartości w automatyzacji {name}?", sync_do: "Zapisz", cancel: "Anuluj",
      synced: "Zapisano ustawienia w automatyzacji {name}.", busy: "Zapisywanie…", failed: "Nie zapisano zmian: {msg}", admin: "Tylko administrator może to zrobić.",
      sec_upd: "Aktualizacje szablonów automatyzacji", upd_sum: "{n} do aktualizacji", upd_none: "wszystkie aktualne", upd_load: "sprawdzanie…",
      upd_to: "Zaktualizuj do wersji {v}", upd_ok: "{v} (aktualna wersja)", upd_old: "Zainstalowano {have}, dostępna wersja {v}", upd_unknown: "Nieznana wersja zainstalowana, dostępna wersja {v}",
      upd_done: "Zaktualizowano szablon {name} do wersji {v}. Home Assistant ponownie wczytał korzystające z niego automatyzacje.", upd_admin: "Tylko administrator może wyświetlać i aktualizować szablony automatyzacji.",
      upd_unverified: "Nie udało się zweryfikować zainstalowanego szablonu. Zaimportuj ponownie właściwy plik na stronie Szablony w Home Assistant.",
      upd_tip: "Aktualizacja zachowuje ustawienia automatyzacji. Nowe pola otrzymują wartości domyślne.",
      k: { cooldown_h: "Minimalny odstęp między zmianami", deadband_k: "Strefa nieczułości", min_offset_k: "Minimalne przesunięcie nastawy", max_offset_k: "Maksymalne przesunięcie nastawy", min_lwt_c: "Minimalna temperatura zasilania",
        max_lwt_c: "Maksymalna temperatura zasilania", hysteresis_k: "Histereza", min_on_min: "Minimalny czas pracy", min_off_min: "Minimalny czas postoju",
        frost_guard_c: "Próg ochrony przeciwzamrożeniowej", turnover_c: "Temperatura wyłączenia ogrzewania", guard_hysteresis_k: "Histereza", guard_min_hold_min: "Minimalny czas utrzymania stanu" },
    },
    de: {
      house: "Verwendet die Gebäudeeinstellungen", house_lvl: "Verwendet die Gebäudeeinstellungen, nach Regelschwingungen um {n} Schritte erweitert",
      own: "Eigene Einstellungen: {n} Abweichungen von den Gebäudeeinstellungen", own_ok: "Eigene Einstellungen stimmen mit den Gebäudeeinstellungen überein",
      sync: "Gebäudeeinstellungen übernehmen", sync_ask: "Diese Werte in {name} schreiben?", sync_do: "Übernehmen", cancel: "Abbrechen",
      synced: "Einstellungen in {name} gespeichert.", busy: "In Arbeit…", failed: "Unverändert: {msg}", admin: "Nur mit Administratorrechten möglich.",
      sec_upd: "Blueprint-Updates", upd_sum: "{n} Updates verfügbar", upd_none: "alle aktuell", upd_load: "Prüfung läuft…",
      upd_to: "Auf {v} aktualisieren", upd_ok: "{v}: aktuell", upd_old: "{have} installiert, {v} verfügbar", upd_unknown: "Version unbekannt, {v} verfügbar",
      upd_done: "{name} auf {v} aktualisiert. Home Assistant hat die zugehörigen Automatisierungen neu geladen.", upd_admin: "Nur Administratoren können Blueprints ansehen und aktualisieren.",
      upd_unverified: "Der installierte Blueprint konnte nicht geprüft werden. Importiere die gewünschte Datei erneut über die Blueprint-Seite von Home Assistant.",
      upd_tip: "Bei einem Update bleiben alle Einstellungen erhalten. Neue Eingaben erhalten ihre Standardwerte.",
      k: { cooldown_h: "Wartezeit", deadband_k: "Totband", min_offset_k: "Kleinste Verschiebung", max_offset_k: "Größte Verschiebung", min_lwt_c: "Minimale Wassertemperatur",
        max_lwt_c: "Maximale Wassertemperatur", hysteresis_k: "Hysterese", min_on_min: "Mindestlaufzeit", min_off_min: "Mindeststillstandszeit",
        frost_guard_c: "Frostschutz", turnover_c: "Taktgrenze", guard_hysteresis_k: "Hysterese", guard_min_hold_min: "Mindesthaltezeit" },
    },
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
    pl: ["Otwórz Planner i sterowanie", "NCO", "Karty Planner nie ma w tym widoku. Poniżej są dotychczasowe elementy sterujące."],
    nl: ["Open Planner & regeling", "NCO", "Planner staat niet in deze weergave. De vorige bediening staat hieronder."],
    fr: ["Ouvrir Planificateur et pilotage", "NCO", "Le Planificateur n’est pas dans cette vue. Les anciennes commandes sont ci-dessous."],
    it: ["Apri Pianificazione e controllo", "NCO", "La Pianificazione non è in questa vista. I comandi precedenti sono qui sotto."],
    de: ["Planung und Steuerung öffnen", "NCO", "Die Planung ist in dieser Ansicht nicht enthalten. Frühere Befehle stehen unten."],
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
