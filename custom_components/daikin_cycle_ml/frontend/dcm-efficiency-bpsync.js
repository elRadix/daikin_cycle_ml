/*
 * Daikin Efficiency card — blueprint settings and updates (#625).
 *
 * Per blueprint row: "uses the house settings" (the blueprint reads them at
 * every run, wider after it hunted) or "own settings, N differ" with a Sync
 * button that writes the house settings into the automation's inputs
 * (config/automation/config/<id>, an administrator).
 * "Blueprint updates": the installed official blueprints (blueprint/list)
 * against the versions this release ships (control sensor
 * blueprint_catalog); "Update" imports the file of the release tag and
 * saves it over the old one (blueprint/import + blueprint/save), after
 * which Home Assistant reloads the automations that use it.
 */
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
      sync: "Sync house settings", sync_ask: "Write these values into {name}?", sync_do: "Write", cancel: "Cancel",
      synced: "Settings written to {name}.", busy: "Working…", failed: "Not changed: {msg}", admin: "Only an administrator can do this.",
      sec_upd: "Blueprint updates", upd_sum: "{n} to update", upd_none: "all up to date", upd_load: "checking…",
      upd_to: "Update to {v}", upd_ok: "{v}: up to date", upd_old: "{have} installed, {v} available", upd_unknown: "version unknown, {v} available",
      upd_done: "{name} updated to {v}: Home Assistant reloaded the automations that use it.", upd_admin: "Only an administrator can see and update blueprints.",
      upd_unverified: "Could not verify the installed blueprint. Re-import the intended file from Home Assistant's Blueprints page.",
      upd_tip: "An update keeps every automation's settings; new inputs take their default.",
      k: { cooldown_h: "Cooldown", deadband_k: "Deadband", min_offset_k: "Lowest offset", max_offset_k: "Highest offset", min_lwt_c: "Lowest water temperature",
        max_lwt_c: "Highest water temperature", hysteresis_k: "Hysteresis", min_on_min: "Minimum on time", min_off_min: "Minimum off time",
        frost_guard_c: "Frost guard", turnover_c: "Turnover point", guard_hysteresis_k: "Hysteresis", guard_min_hold_min: "Minimum hold time" },
    },
    nl: {
      house: "Gebruikt de huisinstellingen", house_lvl: "Gebruikt de huisinstellingen, {n} stap(pen) ruimer na pendelen",
      own: "Eigen instellingen: {n} wijken af van de huisinstellingen", own_ok: "Eigen instellingen: gelijk aan de huisinstellingen",
      sync: "Huisinstellingen overnemen", sync_ask: "Deze waarden in {name} zetten?", sync_do: "Overnemen", cancel: "Annuleren",
      synced: "Instellingen gezet in {name}.", busy: "Bezig…", failed: "Niet gewijzigd: {msg}", admin: "Alleen een beheerder kan dit.",
      sec_upd: "Blueprint-updates", upd_sum: "{n} bij te werken", upd_none: "alles bijgewerkt", upd_load: "controleren…",
      upd_to: "Bijwerken naar {v}", upd_ok: "{v}: bijgewerkt", upd_old: "{have} geïnstalleerd, {v} beschikbaar", upd_unknown: "versie onbekend, {v} beschikbaar",
      upd_done: "{name} bijgewerkt naar {v}: Home Assistant heeft de automatiseringen die het gebruiken herladen.", upd_admin: "Alleen een beheerder kan blueprints zien en bijwerken.",
      upd_unverified: "Het geïnstalleerde blueprint kon niet worden gecontroleerd. Importeer het gewenste bestand opnieuw via Blueprints in Home Assistant.",
      upd_tip: "Een update houdt de instellingen van elke automatisering; nieuwe invoer krijgt zijn standaardwaarde.",
      k: { cooldown_h: "Wachttijd", deadband_k: "Dode band", min_offset_k: "Laagste verschuiving", max_offset_k: "Hoogste verschuiving", min_lwt_c: "Laagste watertemperatuur",
        max_lwt_c: "Hoogste watertemperatuur", hysteresis_k: "Hysterese", min_on_min: "Minimale aan-tijd", min_off_min: "Minimale uit-tijd",
        frost_guard_c: "Vorstbeveiliging", turnover_c: "Omslagpunt", guard_hysteresis_k: "Hysterese", guard_min_hold_min: "Minimale houdtijd" },
    },
    fr: {
      house: "Utilise les réglages de la maison", house_lvl: "Utilise les réglages de la maison, {n} cran(s) plus large après des allers-retours",
      own: "Réglages propres : {n} diffèrent de ceux de la maison", own_ok: "Réglages propres : égaux à ceux de la maison",
      sync: "Reprendre les réglages de la maison", sync_ask: "Écrire ces valeurs dans {name} ?", sync_do: "Écrire", cancel: "Annuler",
      synced: "Réglages écrits dans {name}.", busy: "En cours…", failed: "Pas changé : {msg}", admin: "Seul un administrateur peut le faire.",
      sec_upd: "Mises à jour des blueprints", upd_sum: "{n} à mettre à jour", upd_none: "tout est à jour", upd_load: "vérification…",
      upd_to: "Mettre à jour vers {v}", upd_ok: "{v} : à jour", upd_old: "{have} installée, {v} disponible", upd_unknown: "version inconnue, {v} disponible",
      upd_done: "{name} mis à jour vers {v} : Home Assistant a rechargé les automatisations qui l'utilisent.", upd_admin: "Seul un administrateur peut voir et mettre à jour les blueprints.",
      upd_unverified: "Impossible de vérifier le blueprint installé. Réimportez le fichier voulu dans la page Blueprints de Home Assistant.",
      upd_tip: "Une mise à jour garde les réglages de chaque automatisation ; les nouvelles entrées prennent leur valeur par défaut.",
      k: { cooldown_h: "Temps d'attente", deadband_k: "Bande morte", min_offset_k: "Décalage minimal", max_offset_k: "Décalage maximal", min_lwt_c: "Température d'eau minimale",
        max_lwt_c: "Température d'eau maximale", hysteresis_k: "Hystérésis", min_on_min: "Durée de marche minimale", min_off_min: "Durée d'arrêt minimale",
        frost_guard_c: "Protection antigel", turnover_c: "Point de bascule", guard_hysteresis_k: "Hystérésis", guard_min_hold_min: "Durée de maintien minimale" },
    },
    it: {
      house: "Usa le impostazioni della casa", house_lvl: "Usa le impostazioni della casa, {n} passo/i più ampie dopo le oscillazioni",
      own: "Impostazioni proprie: {n} diverse da quelle della casa", own_ok: "Impostazioni proprie: uguali a quelle della casa",
      sync: "Riprendi le impostazioni della casa", sync_ask: "Scrivere questi valori in {name}?", sync_do: "Scrivi", cancel: "Annulla",
      synced: "Impostazioni scritte in {name}.", busy: "In corso…", failed: "Non cambiato: {msg}", admin: "Solo un amministratore può farlo.",
      sec_upd: "Aggiornamenti dei blueprint", upd_sum: "{n} da aggiornare", upd_none: "tutto aggiornato", upd_load: "verifica…",
      upd_to: "Aggiorna a {v}", upd_ok: "{v}: aggiornato", upd_old: "{have} installata, {v} disponibile", upd_unknown: "versione sconosciuta, {v} disponibile",
      upd_done: "{name} aggiornato a {v}: Home Assistant ha ricaricato le automazioni che lo usano.", upd_admin: "Solo un amministratore può vedere e aggiornare i blueprint.",
      upd_unverified: "Impossibile verificare il blueprint installato. Importa di nuovo il file desiderato dalla pagina Blueprint di Home Assistant.",
      upd_tip: "Un aggiornamento mantiene le impostazioni di ogni automazione; i nuovi input prendono il valore predefinito.",
      k: { cooldown_h: "Attesa", deadband_k: "Banda morta", min_offset_k: "Offset minimo", max_offset_k: "Offset massimo", min_lwt_c: "Temperatura acqua minima",
        max_lwt_c: "Temperatura acqua massima", hysteresis_k: "Isteresi", min_on_min: "Tempo minimo acceso", min_off_min: "Tempo minimo spento",
        frost_guard_c: "Protezione antigelo", turnover_c: "Punto di commutazione", guard_hysteresis_k: "Isteresi", guard_min_hold_min: "Tempo minimo di mantenimento" },
    },
  };
  const tx = (lang) => T[lang] || T.en;
  const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_, k) => (v[k] === undefined || v[k] === null ? "" : String(v[k])));
  const VER = /Version\s+(\d+(?:\.\d+)+)/i;
  const verOf = (text) => { const m = VER.exec(String(text || "")); return m ? m[1] : null; };
  const cmp = (a, b) => {
    const x = String(a).split(".").map(Number), y = String(b).split(".").map(Number);
    for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) < (y[i] || 0) ? -1 : 1;
    return 0;
  };
  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);
  const isAdmin = (hass) => !hass.user || hass.user.is_admin !== false;
  // Both the stored source and the actual local installation path must
  // identify the catalog item. A filename or an arbitrary copy's metadata
  // cannot by itself authorize an overwrite.
  const sourcePattern = /^https:\/\/(?:raw\.githubusercontent\.com\/elRadix\/daikin_cycle_ml\/|github\.com\/elRadix\/daikin_cycle_ml\/(?:blob|raw)\/)(?:refs\/(?:heads|tags)\/)?[\w.-]+\/blueprints\/(automation|script)\/daikin_cycle_ml\/(\w+)\.yaml$/i;
  const pathPattern = /^(?:elRadix|daikin_cycle_ml)\/(\w+)\.yaml$/i;
  const officialSource = (url, domain, id) => {
    const m = sourcePattern.exec(String(url || ""));
    return !!m && m[1] === domain && m[2] === id;
  };
  function installedCatalogFiles(cat, domain, files) {
    const out = {};
    for (const [path, bp] of Object.entries(files || {})) {
      const match = pathPattern.exec(path), id = match && match[1];
      const info = id && cat[id], md = bp && bp.metadata;
      if (!info || info.domain !== domain || !md || bp.error
          || !officialSource(info.url, domain, id) || !officialSource(md.source_url, domain, id)) continue;
      // Do not pick one based on the listing order when two installations
      // both look official. The user can re-import the intended file directly.
      out[id] = Object.hasOwn(out, id) ? null : { path, domain, version: verOf(md.description), name: md.name || id };
    }
    return out;
  }
  const num = (v) => (typeof v === "number" ? String(Math.round(v * 10) / 10) : v === null || v === undefined ? "—" : String(v));

  /* the badge + Sync button under a blueprint row */
  function badge(c, auto, ui) {
    const bp = (c.a.blueprints || {})[auto] || {}, t = tx(c.lang), esc = P.data.esc;
    if (bp.house === undefined) return "";
    const name = c.names[auto] || auto;
    if (bp.house) {
      const txt = bp.level ? fill(t.house_lvl, { n: bp.level }) : t.house;
      return `<div class="bss house" data-bs="house">🏠 ${esc(txt)}</div>`;
    }
    const diff = bp.sync || [];
    let s = `<div class="bss" data-bs="own">${esc(diff.length ? fill(t.own, { n: diff.length }) : t.own_ok)}</div>`;
    if (ui.bsMsg && ui.bsMsg.auto === auto) s += `<div class="note${ui.bsMsg.ok ? "" : " warn"}" role="status">${esc(ui.bsMsg.text)}</div>`;
    /* a YAML automation has no id to write to (the row says where to change it) */
    if (!diff.length || auto.startsWith("script.") || !(c.edit && c.edit[auto])) return s;
    if (ui.bsBusy === auto) return s + `<div class="bpb"><span class="muted">${esc(t.busy)}</span></div>`;
    if (ui.bsAsk === auto) {
      const rows = diff.map((d) => `<div class="sgr"><span>${esc((t.k[d.key] || d.input))}</span><b>${esc(num(d.current))} → ${esc(num(d.suggested))}</b></div>`).join("");
      return s + `<div class="note">${esc(fill(t.sync_ask, { name }))}</div><div class="sg">${rows}</div>`
        + `<div class="bpb"><button class="go" data-act="bs-yes" data-bp="${esc(auto)}">${esc(t.sync_do)}</button> <button class="go" data-act="bs-no">${esc(t.cancel)}</button></div>`;
    }
    return s + `<div class="bpb"><button class="go" data-act="bs-sync" data-bp="${esc(auto)}">${esc(t.sync)}</button></div>`;
  }

  /* blueprint/list of both domains, once per card (and again after an update) */
  function load(card) {
    const ui = card._ui, hass = card._hass;
    if (ui.bsList !== undefined || !hass || typeof hass.callWS !== "function") return null;
    if (!isAdmin(hass)) { ui.bsList = { denied: true }; return null; }
    ui.bsList = null;   /* loading */
    const get = (domain) => Promise.resolve(hass.callWS({ type: "blueprint/list", domain })).then((r) => ({ domain, r: r || {} }), () => ({ domain, r: {} }));
    const m0 = card._lastModel, cat = (m0 && m0.ctl && m0.ctl.a.blueprint_catalog) || {};
    return Promise.all([get("automation"), get("script")]).then((res) => {
      const out = Object.assign({}, ...res.map(({ domain, r }) => installedCatalogFiles(cat, domain, r)));
      ui.bsList = out;
      card._sig = null; card._draw();
    });
  }

  /* the "Blueprint updates" section body and its summary */
  function updates(c, ui) {
    const t = tx(c.lang), esc = P.data.esc, cat = c.a.blueprint_catalog || {}, L = ui.bsList;
    if (L === undefined || L === null) return { sum: t.upd_load, worst: "", body: `<div class="note">${esc(t.upd_load)}</div>` };
    if (L.denied) return { sum: "—", worst: "", body: `<div class="note">${esc(t.upd_admin)}</div>` };
    const names = (P.ctltext.T[c.lang] || P.ctltext.T.en).names;
    let todo = 0, rows = "";
    for (const [id, info] of Object.entries(cat)) {
      const have = L[id];
      if (!have) continue;
      const old = !have.version || cmp(have.version, info.version) < 0;
      if (old) todo++;
      const state = !old ? fill(t.upd_ok, { v: info.version }) : have.version ? fill(t.upd_old, { have: have.version, v: info.version }) : fill(t.upd_unknown, { v: info.version });
      let btn = "";
      if (ui.bsBusy === "upd:" + id) btn = `<span class="muted">${esc(t.busy)}</span>`;
      else if (old) btn = `<button class="go" data-act="bs-upd" data-bp="${esc(id)}">${esc(fill(t.upd_to, { v: info.version }))}</button>`;
      rows += `<li class="bp ${old ? "watch" : "good"}" data-upd="${esc(id)}"><div class="bph"><b>${esc(names[id] || have.name)}</b></div>`
        + `<div class="muted">${esc(state)}</div>${btn ? `<div class="bpb">${btn}</div>` : ""}</li>`;
    }
    const msg = ui.bsMsg && ui.bsMsg.auto === "upd" ? `<div class="note${ui.bsMsg.ok ? "" : " warn"}" role="status">${esc(ui.bsMsg.text)}</div>` : "";
    if (!rows) return msg ? { sum: "", worst: "", body: msg } : null;
    return { sum: todo ? fill(t.upd_sum, { n: todo }) : t.upd_none, worst: todo ? "watch" : "",
      body: msg + `<ul class="bps">${rows}</ul><div class="note">${esc(t.upd_tip)}</div>` };
  }

  function done(card, auto, ok, text) {
    card._ui.bsBusy = null;
    card._ui.bsMsg = { auto, ok, text };
    card._sig = null; card._draw();
  }

  /* Sync: the automation's config with the house settings in its inputs */
  function sync(card, auto, c, t) {
    const hass = card._hass, st = hass.states[auto], id = st && st.attributes && st.attributes.id;
    const diff = ((c.a.blueprints || {})[auto] || {}).sync || [];
    if (!isAdmin(hass)) return Promise.resolve(done(card, auto, false, fill(t.failed, { msg: t.admin })));
    if (!id) return Promise.resolve(done(card, auto, false, fill(t.failed, { msg: "no id" })));
    const path = "config/automation/config/" + encodeURIComponent(String(id));
    return Promise.resolve(hass.callApi("GET", path)).then((cfg) => {
      const ub = cfg && cfg.use_blueprint;
      if (!ub) throw new Error("not a blueprint automation");
      ub.input = Object.assign({}, ub.input || {});
      for (const d of diff) ub.input[d.input] = d.suggested;
      return hass.callApi("POST", path, cfg);
    }).then(() => done(card, auto, true, fill(t.synced, { name: c.names[auto] || auto })),
      (err) => done(card, auto, false, fill(t.failed, { msg: errText(err) })));
  }

  /* Update: import the release's file, check its version, save it over the old one */
  function update(card, id, c, t) {
    const hass = card._hass, info = (c.a.blueprint_catalog || {})[id], have = (card._ui.bsList || {})[id];
    if (!isAdmin(hass) || !info || !have || !officialSource(info.url, have.domain, id)) {
      return Promise.resolve(done(card, "upd", false, fill(t.failed, { msg: !isAdmin(hass) ? t.admin : t.upd_unverified })));
    }
    return Promise.resolve(hass.callWS({ type: "blueprint/import", url: info.url })).then(async (res) => {
      const got = verOf(res && res.blueprint && res.blueprint.metadata && res.blueprint.metadata.description);
      if (!res || !res.raw_data || got !== info.version) throw new Error(`${info.url}: version ${got || "?"}`);
      // A file can be replaced while the card's list is open or the import is
      // pending. Recheck its source, path and version before using override.
      const list = await hass.callWS({ type: "blueprint/list", domain: have.domain });
      const current = installedCatalogFiles({ [id]: info }, have.domain, list)[id];
      if (!current || current.path !== have.path || current.version !== have.version
          || (current.version && cmp(current.version, info.version) >= 0)) throw new Error(t.upd_unverified);
      return hass.callWS({ type: "blueprint/save", domain: current.domain, path: current.path.replace(/\.yaml$/, ""),
        yaml: res.raw_data, source_url: info.url, allow_override: true });
    }).then(() => {
      card._ui.bsList = undefined;   /* read the versions again */
      const names = (P.ctltext.T[c.lang] || P.ctltext.T.en).names;
      done(card, "upd", true, fill(t.upd_done, { name: names[id] || id, v: info.version }));
      load(card);
    }, (err) => done(card, "upd", false, fill(t.failed, { msg: errText(err) })));
  }

  /* data-act bs-sync / bs-yes / bs-no / bs-upd */
  function click(card, el, act) {
    const ui = card._ui, auto = el.getAttribute("data-bp");
    const m = card._lastModel, c = m && m.ctl;
    if (!c) return null;
    c.lang = T[m.lang] ? m.lang : "en";
    const t = tx(c.lang);
    if (act === "bs-no") { ui.bsAsk = null; return card._draw(); }
    if (act === "bs-sync") { ui.bsAsk = auto; ui.bsMsg = null; return card._draw(); }
    ui.bsAsk = null; ui.bsMsg = null;
    ui.bsBusy = act === "bs-upd" ? "upd:" + auto : auto;
    card._draw();
    return act === "bs-upd" ? update(card, auto, c, t) : sync(card, auto, c, t);
  }

  const STYLE = `
    .bss { margin-top: 4px; font-size: .86em; color: var(--secondary-text-color); } .bss.house { color: #43A047; }
  `;

  Object.assign(P, { bpsync: { T, badge, load, updates, click, verOf, cmp, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
