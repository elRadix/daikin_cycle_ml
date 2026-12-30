/*
 * Daikin Cycle ML — Daily summary card (native Lovelace card)
 *
 *   type: custom:daikin-daily-summary-card
 *
 * Served by the integration itself: no Marketplace frontend cards needed
 * (no button-card, stack-in-card, card-mod). Loaded automatically on
 * every dashboard once the integration is set up.
 *
 * Tabs: Today (live run, today's numbers, today's alerts), Overview,
 * Quality, Cycles, Duration, Events. Day details on tap. English /
 * Dutch / French. Light and dark theme follow Home Assistant. Entities
 * are found through the entity registry (any language, several heat
 * pumps via device_id).
 *
 * Config (all optional):
 *   device_id:   pick the heat pump when there are several
 *   title:       header title (default: "Daily summary")
 *   default_tab: today | overview | quality | cycles | duration | events
 *   window:      7 | 15 | 30 (days)
 *   tabs:        list of tabs to show (default: all)
 *   language:    '' (auto) | en | nl | fr | it | de
 *   show_help:   true | false
 */
(function () {
  "use strict";

  /* DCM-PATCH:BEGIN (same block in every native card; tests/test_488_card_patch.py)
   * #488: a redraw updates the nodes that changed instead of replacing the
   * whole card (innerHTML). Replacing it made the page jump to the top on
   * some browsers (iOS Safari has no scroll anchoring), reset scrolled
   * tables, dropped the focus and wiped a number being typed. */
  function dcmPatch(root, html) {
    const tpl = document.createElement("template");
    tpl.innerHTML = html;
    dcmSync(root, tpl.content);
  }
  function dcmSync(live, next) {
    const a = Array.from(live.childNodes), b = Array.from(next.childNodes);
    b.forEach((y, i) => {
      const x = a[i];
      if (!x) { live.appendChild(y); return; }
      if (x.nodeType !== y.nodeType || x.nodeName !== y.nodeName) { live.replaceChild(y, x); return; }
      if (x.nodeType !== 1) { if (x.nodeValue !== y.nodeValue) x.nodeValue = y.nodeValue; return; }
      /* an input keeps what is typed in it until its stored value changes */
      const val = x.nodeName === "INPUT" && x.getAttribute("value") !== y.getAttribute("value");
      // A user-edited switch has dirty checkedness: updating its attribute alone
      // does not restore its property. Preserve drafts unless the model changed.
      const checked = x.nodeName === "INPUT" && ["checkbox", "radio"].includes(y.type) && x.hasAttribute("checked") !== y.hasAttribute("checked");
      for (const at of Array.from(x.attributes)) if (!y.hasAttribute(at.name)) x.removeAttribute(at.name);
      for (const at of Array.from(y.attributes)) if (x.getAttribute(at.name) !== at.value) x.setAttribute(at.name, at.value);
      if (val) x.value = y.getAttribute("value") || "";
      if (checked) x.checked = y.hasAttribute("checked");
      dcmSync(x, y);
    });
    for (let i = a.length - 1; i >= b.length; i--) live.removeChild(a[i]);
  }
  /* DCM-PATCH:END */

  /* DCM-DIAG:BEGIN (same block in every native card; tests/test_card_diagnostics_export.py)
   * Diagnostics for a bug report straight from the card: the same file as
   * Home Assistant's "Download diagnostics", without the list of every other
   * custom integration Home Assistant adds (custom_components,
   * integration_manifest, setup_times). Download, or copy to paste.
   * #572: named daikin_cycle_ml_diagnostics_<date>_<time>.json; the Android
   * app names a blob: download after its random id, so there the file goes
   * through the app's own handleBlob message, which keeps the name. */
  const DCM_DIAG_T = {
    pl: { label: "Dane diagnostyczne do zgłoszenia błędu", save: "Pobierz", copy: "Kopiuj", busy: "Zbieranie danych…", saved: "Zapisano: {name}", copied: "Skopiowano: wklej dane do zgłoszenia",
      no_entry: "Nie znaleziono pasującego wpisu integracji Daikin Cycle ML.", failed: "Niedostępne: {msg}" },
    de: { label: "Diagnosedaten für einen Fehlerbericht", save: "Herunterladen", copy: "Kopieren", busy: "Daten werden gesammelt…", saved: "Gespeichert: {name}", copied: "Kopiert – füge die Daten in deinen Fehlerbericht ein",
      no_entry: "Kein passender Eintrag für Daikin Cycle ML gefunden.", failed: "Nicht verfügbar: {msg}" },
    en: { label: "Diagnostics for a bug report", save: "Download", copy: "Copy", busy: "Collecting…", saved: "Saved: {name}", copied: "Copied: paste it into your issue",
      no_entry: "No Daikin Cycle ML entry found for this card.", failed: "Not available: {msg}" },
    nl: { label: "Diagnose voor een foutmelding", save: "Downloaden", copy: "Kopiëren", busy: "Verzamelen…", saved: "Opgeslagen: {name}", copied: "Gekopieerd: plak het in je issue",
      no_entry: "Geen Daikin Cycle ML-installatie gevonden voor deze kaart.", failed: "Niet beschikbaar: {msg}" },
    fr: { label: "Diagnostic pour un rapport de bug", save: "Télécharger", copy: "Copier", busy: "Collecte…", saved: "Enregistré : {name}", copied: "Copié : collez-le dans votre issue",
      no_entry: "Aucune installation Daikin Cycle ML trouvée pour cette carte.", failed: "Indisponible : {msg}" },
    it: { label: "Diagnostica per una segnalazione di bug", save: "Scarica", copy: "Copia", busy: "Raccolta…", saved: "Salvato: {name}", copied: "Copiato: incollalo nella tua issue",
      no_entry: "Nessuna installazione di Daikin Cycle ML trovata per questa scheda.", failed: "Non disponibile: {msg}" },
  };
  const DCM_DIAG_DROP = ["custom_components", "integration_manifest", "setup_times"];
  function dcmDiagEntry(hass, ids) {
    const found = new Set();
    for (const id of Object.values(ids || {})) {
      const e = id && hass && hass.entities && hass.entities[id];
      if (!e || (e.platform && e.platform !== "daikin_cycle_ml")) continue;
      const d = e.device_id && hass.devices && hass.devices[e.device_id];
      const entry = e.config_entry_id || d?.config_entry_id
        || (Array.isArray(d?.config_entries) && d.config_entries.length === 1 ? d.config_entries[0] : null);
      if (typeof entry === "string" && entry) found.add(entry);
    }
    return found.size === 1 ? [...found][0] : null;
  }
  const dcmDiagText = (raw) => JSON.stringify(Object.fromEntries(Object.entries(raw).filter(([k]) => !DCM_DIAG_DROP.includes(k))), null, 2);
  const dcmDiagName = (ms, d = new Date(ms), p = (n) => String(n).padStart(2, "0")) =>
    `daikin_cycle_ml_diagnostics_${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}.json`;
  function dcmDiagAndroid(text, name) {
    const v2 = window.externalAppV2, v1 = window.externalApp;
    if (!(v2 && v2.postMessage) && !(v1 && v1.externalBus)) return false;
    const bytes = new TextEncoder().encode(text); let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    const payload = { type: "handleBlob", data: "data:application/json;base64," + btoa(bin), filename: name };
    if (v2 && v2.postMessage) v2.postMessage(JSON.stringify({ type: "externalBus", payload })); else v1.externalBus(JSON.stringify(payload));
    return true;
  }
  async function dcmDiagRun(hass, entryId, how, isCurrent) {
    const raw = await hass.callApi("GET", "diagnostics/config_entry/" + entryId);
    if (!isCurrent()) return null;
    const text = dcmDiagText(raw);
    if (how === "copy") { await navigator.clipboard.writeText(text); return { key: "copied" }; }
    const name = dcmDiagName(Date.now());
    if (dcmDiagAndroid(text, name)) return { key: "saved", name };
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return { key: "saved", name };
  }
  function dcmDiagHtml(t, msg) {
    const b = "font:inherit;font-size:12px;min-height:32px;padding:4px 12px;border-radius:8px;cursor:pointer;"
      + "border:1px solid var(--divider-color,#ccc);background:var(--card-background-color,#fff);color:var(--primary-text-color)";
    const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    return `<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 16px 12px;font-size:12px;color:var(--secondary-text-color)">`
      + `<span>${esc(t.label)}</span><span style="display:flex;gap:8px">`
      + `<button type="button" data-diag="save" style="${b}">${esc(t.save)}</button>`
      + `<button type="button" data-diag="copy" style="${b}">${esc(t.copy)}</button></span>`
      + (msg ? `<span role="status">${esc(msg)}</span>` : "") + `</div>`;
  }
  /* mounts the row in box; info() -> { lang, ids }; returns the redraw */
  function dcmDiag(card, box, info) {
    let msg = "", scope = null, request = 0;
    const selected = () => dcmDiagEntry(card._hass, info().ids);
    const scopeKey = () => JSON.stringify([selected(), card._hass?.user?.id ?? null, card._hass?.user?.is_admin === true]);
    const sync = () => {
      const current = scopeKey();
      if (scope !== current) { scope = current; request += 1; msg = ""; }
    };
    const tr = () => DCM_DIAG_T[info().lang] || DCM_DIAG_T.en;
    const draw = () => { sync(); dcmPatch(box, dcmDiagHtml(tr(), msg)); };
    box.addEventListener("click", async (ev) => {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      const btn = path.find((n) => n && n.getAttribute && n.getAttribute("data-diag"));
      if (!btn) return;
      sync();
      const t = tr(), entry = selected(), id = ++request;
      if (!entry) { msg = t.no_entry; draw(); return; }
      const isCurrent = () => id === request && scope === scopeKey();
      msg = t.busy; draw();
      try {
        const done = await dcmDiagRun(card._hass, entry, btn.getAttribute("data-diag"), isCurrent);
        if (!done || !isCurrent()) { draw(); return; }
        msg = t[done.key].replace("{name}", done.name || "");
      } catch (err) {
        if (!isCurrent()) { draw(); return; }
        msg = t.failed.replace("{msg}", (err && (err.message || (err.body && err.body.message))) || String(err));
      }
      draw();
    });
    draw.refreshScope = () => { if (scope !== scopeKey()) draw(); };
    return draw;
  }
  /* DCM-DIAG:END */

  const CARD_VERSION = "1.9.11";
  const TAG = "daikin-daily-summary-card";
  const EDITOR_TAG = "daikin-daily-summary-card-editor";
  const DOMAIN = "daikin_cycle_ml";
  const TABS = ["today", "overview", "quality", "cycles", "duration", "events"];
  const WINDOWS = [7, 15, 30];
  const MODES = ["heating", "dhw", "cooling"];
  const LANGS = ["en", "nl", "fr", "it", "de", "pl"];
  const HYBRID_PHASES = ["heat_pump_only_s", "combined_s", "boiler_only_s", "defrost_s", "unknown_s"];

  /* role -> object-id suffixes in en / nl / fr (fallback when the entity
     registry is not available). Generated from translations/*.json and
     checked by tests/test_daily_summary_native_card.py. */
  const SUFFIX = {
    daily_summary_recent: ["daily_summary_recent", "recent_dagoverzicht", "resume_des_derniers_jours", "riepilogo_giornaliero_recente", "letzte_tageszusammenfassungen", "podsumowania_ostatnich_dni"],
    hp_specs: ["hp_specs", "wp_specs", "caracteristiques_de_la_pac", "specifiche_pdc", "technische_daten_der_warmepumpe", "dane_techniczne_pompy_ciepla"],
    cycle_state: ["cycle_state", "cyclus_status", "etat_du_cycle", "stato_ciclo", "taktstatus", "stan_cyklu"],
    current_cycle: ["current_cycle", "huidige_cyclus", "cycle_en_cours", "ciclo_attuale", "aktueller_takt", "biezacy_cykl"],
    last_cycle: ["last_cycle", "laatste_cyclus", "dernier_cycle", "ultimo_ciclo", "letzter_takt", "ostatni_cykl"],
    quality_today: ["quality_today", "kwaliteit_vandaag", "qualite_du_jour", "qualita_oggi", "taktqualitat_heute", "dzisiejsza_jakosc_cykli"],
    cycles_today: ["cycles_today", "cycli_vandaag", "cycles_aujourd_hui", "cicli_oggi", "takte_heute", "dzisiejsze_cykle"],
    compressor_starts_today: ["compressor_starts_today", "compressorstarts_vandaag", "demarrages_compresseur_aujourd_hui", "avvii_compressore_oggi", "verdichterstarts_heute", "dzisiejsze_uruchomienia_sprezarki"],
    runtime_compressor_today: ["runtime_compressor_today", "compressorbedrijfstijd_vandaag", "marche_compresseur_aujourd_hui", "ore_compressore_oggi", "verdichterlaufzeit_heute", "dzisiejszy_czas_pracy_sprezarki"],
    cop_combined_today: ["cop_combined_today", "cop_gecombineerd_vandaag", "cop_global_du_jour", "cop_combinato_oggi", "gesamt_cop_heute", "laczny_cop_dzisiaj"],
    alerts_today: ["alerts_today", "alerts_vandaag", "alertes_aujourd_hui", "avvisi_oggi", "warnungen_heute", "dzisiejsze_alerty"],
    runtime_buh_today: ["runtime_buh_today", "buh_bedrijfstijd_vandaag", "marche_appoint_aujourd_hui", "ore_buh_oggi", "heizstablaufzeit_heute", "dzisiejszy_czas_pracy_grzalki"],
    defrost_count_today: ["defrost_count_today", "ontdooiingen_vandaag", "degivrages_aujourd_hui", "conteggio_sbrinamenti_oggi", "abtauvorgange_heute", "dzisiejsza_liczba_odszranian"],
    defrost_duration_today: ["defrost_duration_today", "ontdooiingsduur_vandaag", "duree_de_degivrage_aujourd_hui", "durata_sbrinamenti_oggi", "abtaudauer_heute", "dzisiejszy_czas_odszraniania"],
    savings: ["savings", "besparing", "economies", "risparmio", "einsparung", "oszczednosci"],
    solar: ["solar", "zonne_aandeel", "part_solaire", "quota_solare", "solar", "energia_sloneczna"],
  };
  const REQUIRED_ROLES = ["daily_summary_recent"];

  const C = {
    heating: "#E53935", dhw: "#29B6F6", cooling: "#1E88E5",
    buh: "#FB8C00", defrost: "#42A5F5",
    good: "#43A047", mid: "#FB8C00", low: "#E53935",
    avg: "#8E24AA", info: "#1E88E5", warning: "#FB8C00", critical: "#E53935",
  };
  const MODE_ICON = { heating: "🔥", dhw: "🚿", cooling: "❄️" };
  const ALERTS_SHOWN = 3;

  const I18N = {
    pl: {
      sessions: {
        title: "Ostatnie okresy pracy hybrydowej dzisiaj",
        elapsed: "Czas od rozpoczęcia",
        active: "Ostatnia zaobserwowana aktywność",
        empty: "Brak zarejestrowanych okresów pracy",
        unconfirmed: "Dostępne odczyty nie potwierdzają ogrzewania. Pompa może nadal pracować, ponieważ niezmienione odczyty MQTT mogą nie otrzymać nowego znacznika czasu w Home Assistant.",
        noPhases: "Brak danych o fazach pracy",
        unknownStart: "Nie zaobserwowano początku", unknownEnd: "Nie zaobserwowano końca",
        basis: "Paski pokazują czas całej sesji. Zmierzony czas pracy sprężarki jest podany osobno.",
        bridge: "Fazy pracy kotła są ustalane na podstawie stanu kotła z mostka.",
        proxy: "Do określenia faz pracy kotła użyto sygnału zapotrzebowania zamiast pomiaru pracy palnika.",
      },
      hybrid: {
        title: "Dzisiejsza praca układu hybrydowego",
        compressorTime: "Zmierzony czas pracy sprężarki",
        compressorStarts: "Potwierdzone uruchomienia sprężarki",
        episode: "Bieżący okres ogrzewania",
        idle: "Brak zarejestrowanego bieżącego ogrzewania",
        lastEpisode: "Ostatni zarejestrowany okres ogrzewania",
        coverage: "Czas z ustaloną fazą pracy: {time}",
        noCoverage: "Nie ustalono jeszcze czasu pracy poszczególnych faz",
        minimum: "Czas pracy sprężarki to potwierdzone minimum. Pełny okres ogrzewania może być dłuższy.",
        evidence: "Zliczane są tylko potwierdzone pomiary. Czas trwania faz może różnić się od czasu pracy sprężarki.",
        phases: ["Tylko pompa ciepła", "Pompa ciepła + kocioł", "Tylko kocioł", "Odszranianie", "Nieznana faza lub luka w pomiarach"],
      },
      title: "Podsumowanie dnia", subtitle: "Cykle · czas trwania · jakość · zdarzenia",
      tab_today: "Dzisiaj", tab_overview: "Przegląd", tab_quality: "Jakość",
      tab_cycles: "Cykle", tab_duration: "Czas pracy", tab_events: "Zdarzenia",
      days: "dni", d: "d", heating: "Ogrzewanie", dhw: "Ciepła woda", cooling: "Chłodzenie",
      running: "W trakcie pracy", idle: "Sprężarka wyłączona", cycle_unknown: "Stan sprężarki nieznany", since: "od", run_for: "czas pracy:",
      live_score: "Bieżąca ocena", cycles_today: "Dzisiejsze cykle", starts_today: "Starty dzisiaj",
      runtime_today: "Czas pracy dzisiaj", cop_today: "COP dzisiaj", quality_today: "Dzisiejsza jakość cykli",
      buh_today: "Grzałka", defrost_today: "Odszraniania",
      alerts_today: "Dzisiejsze alerty", no_alerts: "Brak dzisiejszych alertów", alerts_unavailable: "Dzisiejsze alerty są niedostępne",
      first_run: "Pierwszy cykl wciąż trwa. Ocena jakości i dane cyklu pojawią się po jego zakończeniu.",
      alert_original: "Oryginalny tekst, wtedy nie zapisano go w Twoim języku.",
      defrost_counts: "Źródło: {native} · zaobserwowane przez DCM: {computed}",
      defrost_regressed: "Licznik dzisiaj się cofnął. Suma dzienna jest chwilowo nieznana.",
      sv_line: "Cała pompa ciepła wobec Twojego odniesienia: {parts}.", sv_day: "{day} {v}", sv_less: "{p} % (o {k} kWh mniej)", sv_more: "{p} % (o {k} kWh więcej)", sv_month: "w tym miesiącu {p} %",
      quality_now: "Starsze dni przeliczono według dzisiejszych zasad oceny, aby można było porównać wszystkie dni.",
      carry_help: "Jasny kolor = praca trwa dalej: tego dnia pompa ciepła pracowała w cyklu, który zaczął się dzień wcześniej lub jeszcze się nie skończył. Przykład 1+2: 1 zakończony cykl rozpoczęty tego dnia i 2 trwające dalej. Taki cykl liczy się tylko raz, w dniu rozpoczęcia, po zakończeniu.",
      avg_cycle: "Śr. cykl", longest_cycle: "Najdłuższy cykl", still: "Trwa nadal", whole: "Całe cykle rozpoczęte tego dnia",
      cycle_help: "Każdy blok to jeden cykl z czasem pracy tego dnia; suma jest u góry. Cykl trwający przez północ jest widoczny w obu dniach: dotknij dnia rozpoczęcia, aby zobaczyć cały czas. Średni i najdłuższy cykl dotyczą całych cykli.",
      carry: "Trwa dalej", started: "start", green: "Udział zielonej energii", green_of: "{g} z {h} kWh", starts_unit: "licznik pompy ciepła",
      no_data: "Brak danych dziennych. Pierwsze wartości pojawią się po pełnej dobie.",
      not_found: "Nie znaleziono encji Daikin Cycle ML. Sprawdź konfigurację integracji.",
      quality_mixed: "Zmieniono zasady oceny. Wyniki obliczone według różnych zasad są wyświetlane osobno.",
      quality: "Jakość", avg_quality: "Śr. jakość", cycles: "Cykle", runtime: "Czas pracy",
      avg_run: "Średni czas odcinka pracy", longest: "Najdłuższy odcinek pracy", best_day: "Najlepszy dzień", worst_day: "Najgorszy dzień",
      run_segment_help: "Cykl trwający przez północ ma osobny odcinek w każdej dobie. Liczby pokazują czas takich odcinków.",
      mode_split: "Czas pracy według trybu", trends: "Trendy", per_day: "dziennie",
      good_days: "Dni z wysoką oceną", mid_days: "Dni ze średnią oceną", low_days: "Dni z niską oceną",
      total: "Razem", avg_day: "Śr. dziennie", max_day: "Maksymalnie w ciągu doby",
      buh_min: "Grzałka wspomagająca (min)", defrost_events: "Zaobserwowane odszraniania", per_cycle: "na cykl",
      quality_chart: "Dzienna jakość cykli", cycles_chart: "Cykle dziennie",
      duration_chart: "Dzienny czas pracy", events_chart: "Zdarzenia na dobę",
      good: "Wysoka ≥70", mid: "Średnia 40–70", low: "Niska <40", avg: "średnia",
      tap_day: "Dotknij dnia, aby zobaczyć szczegóły", close: "Zamknij",
      day_open: "z cyklami trwającymi dalej", carried: "kontynuacja cyklu z wcześniejszej doby",
      h_quality: "Jakość to średnia ocen (0–100) cykli rozpoczętych danego dnia. Każdy cykl liczy się raz. Jeśli jedyna praca danego dnia to kontynuacja wcześniejszego cyklu, jego ocenę pokazuje osobny punkt poza średnią.",
      h_cycles: "Cykl to jeden okres ciągłej pracy sprężarki. Częste krótkie cykle obniżają sprawność i przyspieszają zużycie.",
      h_duration: "Dzienny czas pracy według trybu. Pracę obejmującą północ rozdzielono między obie doby.",
      h_events: "Dzienny czas pracy grzałki i liczba odszraniań. Niższe wartości są korzystniejsze.",
      h_today: "Dane za bieżący dzień. Liczniki zerują się o północy.",
      sev_info: "info", sev_warning: "ostrzeżenie", sev_critical: "krytyczne",
      ago: "temu", today: "dzisiaj", yesterday: "wczoraj", show_all: "Pokaż wszystkie", show_less: "Pokaż mniej",
    },
    de: {
      sessions: {
        title: "Letzte Hybridläufe heute",
        elapsed: "Dauer",
        active: "Zuletzt aktiv",
        empty: "Noch keine Läufe erfasst",
        unconfirmed: "Die Messwerte bestätigen keinen Heizbetrieb. Die Heizung kann dennoch laufen, da unveränderte MQTT-Werte in Home Assistant nicht immer einen neuen Zeitstempel erhalten.",
        noPhases: "Keine Phasen erfasst",
        unknownStart: "Start nicht erfasst", unknownEnd: "Ende nicht erfasst",
        basis: "Die Balken zeigen die verstrichene Zeit des Laufs, nicht die gemessene Verdichterlaufzeit.",
        bridge: "Die Kesselphasen beruhen auf dem Kesselstatus der Bridge.",
        proxy: "Die Kesselphasen beruhen auf der Anforderung. Der Brennerbetrieb wird nicht direkt gemessen.",
      },
      hybrid: {
        title: "Hybridbetrieb heute",
        compressorTime: "Gemessene Verdichterlaufzeit",
        compressorStarts: "Bestätigte Verdichterstarts",
        episode: "Heizbetrieb aktiv",
        idle: "Kein aktiver Heizbetrieb erfasst",
        lastEpisode: "Letzte erfasste Heizphase",
        coverage: "Zugeordnete Zeit: {time}",
        noCoverage: "Noch keine Zeitdaten",
        minimum: "Die bestätigte Verdichterlaufzeit ist ein Mindestwert. Die Heizphase kann länger dauern.",
        evidence: "Nur bestätigte Messwerte zählen. Die Phasendauer entspricht nicht der Verdichterlaufzeit.",
        phases: ["Nur Wärmepumpe", "Wärmepumpe + Kessel", "Nur Kessel", "Abtauung", "Unbekannte Phase oder Messlücke"],
      },
      title: "Tageszusammenfassung", subtitle: "Takte · Dauer · Qualität · Ereignisse",
      tab_today: "Heute", tab_overview: "Übersicht", tab_quality: "Qualität",
      tab_cycles: "Takte", tab_duration: "Dauer", tab_events: "Ereignisse",
      days: "Tage", d: "T", heating: "Heizen", dhw: "Warmwasser", cooling: "Kühlen",
      running: "In Betrieb", idle: "Verdichter aus", cycle_unknown: "Verdichterstatus unbekannt", since: "seit", run_for: "läuft seit",
      live_score: "Aktuelle Bewertung", cycles_today: "Takte heute", starts_today: "Starts heute",
      runtime_today: "Laufzeit heute", cop_today: "COP heute", quality_today: "Qualität heute",
      buh_today: "Heizstab", defrost_today: "Abtauen",
      defrost_counts: "Quelle: {native} · Von DCM erkannt: {computed}",
      defrost_regressed: "Der Zähler ist heute gesunken. Die Tageszahl bleibt vorerst unbekannt.",
      alerts_today: "Warnungen heute", no_alerts: "Heute keine Warnungen", alerts_unavailable: "Heutige Warnungen nicht verfügbar",
      alert_original: "Ursprünglicher Text, damals nicht in deiner Sprache gespeichert.",
      first_run: "Der erste Takt läuft noch. Qualität und Taktwerte erscheinen nach seinem Ende.",
      sv_line: "Gesamte Wärmepumpe gegenüber deiner Referenz: {parts}.", sv_day: "{day} {v}", sv_less: "{p} % ({k} kWh weniger)", sv_more: "{p} % ({k} kWh mehr)", sv_month: "diesen Monat {p} %",
      no_data: "Tageswerte erscheinen nach dem ersten vollständigen Tag.",
      not_found: "Keine Entitäten für Daikin Cycle ML gefunden. Ist die Integration eingerichtet?",
      quality_now: "Ältere Tage sind auf die heutige Bewertungsregel umgerechnet, damit alle Tage vergleichbar sind.",
      carry_help: "Hell = läuft weiter: An diesem Tag lief die Wärmepumpe in einem Takt, der am Vortag begann oder jetzt noch nicht fertig ist. Beispiel 1+2: 1 fertiger Takt, der an diesem Tag startete, 2 laufen weiter. Ein solcher Takt zählt nur einmal: am Starttag, sobald er fertig ist.",
      avg_cycle: "Ø Takt", longest_cycle: "Längster Takt", still: "Läuft noch", whole: "Ganze Takte ab diesem Tag",
      cycle_help: "Jeder Block ist ein Takt mit seiner Dauer an diesem Tag; oben steht die Summe. Ein Takt über Mitternacht steht an beiden Tagen: Tippe auf den Starttag für die ganze Dauer. Ø und längster Takt gelten für ganze Takte.",
      carry: "Läuft weiter", started: "gestartet", green: "Solaranteil heute", green_of: "{g} von {h} kWh", starts_unit: "Zähler der Wärmepumpe",
      quality_mixed: "Die Bewertungsregeln haben sich geändert. Werte nach unterschiedlichen Regeln werden nicht verglichen.",
      quality: "Qualität", avg_quality: "Ø Qualität", cycles: "Takte", runtime: "Laufzeit",
      avg_run: "Ø Laufabschnitt", longest: "Längster Laufabschnitt", best_day: "Bester Tag", worst_day: "Schlechtester Tag",
      run_segment_help: "Ein Lauf über Mitternacht wird auf beide Tage aufgeteilt. Die Werte beziehen sich auf die einzelnen Abschnitte.",
      mode_split: "Laufzeit je Betriebsart", trends: "Trends", per_day: "pro Tag",
      good_days: "Gute Tage", mid_days: "Mittlere Tage", low_days: "Schwache Tage",
      total: "Gesamt", avg_day: "Ø pro Tag", max_day: "Tagesmaximum",
      buh_min: "Heizstab (min)", defrost_events: "Beobachtete Abtauungen", per_cycle: "pro Takt",
      quality_chart: "Qualität pro Tag", cycles_chart: "Takte pro Tag",
      duration_chart: "Laufzeit pro Tag", events_chart: "Ereignisse pro Tag",
      good: "Gut ≥ 70", mid: "Mittel 40–70", low: "Niedrig < 40", avg: "Durchschnitt",
      tap_day: "Tippe für Details auf einen Tag", close: "Schließen",
      day_open: "einschließlich weiterlaufender Takte", carried: "Takt vom Vortag",
      h_quality: "Die Qualität ist die mittlere Bewertung aller an diesem Tag begonnenen Takte (0–100). Jeder Takt zählt einmal. Lief den ganzen Tag nur ein früher begonnener Takt, erscheint dessen Wert als offener Punkt außerhalb des Durchschnitts.",
      h_cycles: "Ein Takt ist ein ununterbrochener Verdichterlauf. Viele kurze Takte senken die Effizienz und erhöhen den Verschleiß.",
      h_duration: "Tägliche Laufzeit nach Betriebsart. Läufe über Mitternacht zählen anteilig an beiden Tagen.",
      h_events: "Heizstablaufzeit und Abtauvorgänge pro Tag. Niedrige Werte sind günstig.",
      h_today: "Aktuelle Tageswerte. Die Zählung beginnt um Mitternacht neu.",
      sev_info: "Hinweis", sev_warning: "Warnung", sev_critical: "Kritisch",
      ago: "vor", today: "Heute", yesterday: "Gestern", show_all: "Alle anzeigen", show_less: "Weniger anzeigen",
    },
    en: {
      sessions: {
        title: "Recent hybrid sessions today",
        elapsed: "Elapsed",
        active: "Last observed active",
        empty: "No recorded sessions yet",
        unconfirmed: "No heating session could be confirmed from the available readings. This does not mean heating stopped. Unchanged MQTT readings may not receive a new timestamp in Home Assistant.",
        noPhases: "No phase breakdown recorded",
        unknownStart: "Start not observed", unknownEnd: "End not observed",
        basis: "Bars show elapsed session time, not measured compressor-on time.",
        bridge: "Boiler phases use bridge boiler status.",
        proxy: "Boiler phases use demand as a proxy, not a burner measurement.",
      },
      hybrid: {
        title: "Hybrid activity today",
        compressorTime: "Measured compressor-on time",
        compressorStarts: "Verified compressor starts",
        episode: "Active heating episode",
        idle: "No active heating episode recorded",
        lastEpisode: "Last recorded heating episode",
        coverage: "Classified time: {time}",
        noCoverage: "No timed coverage yet",
        minimum: "Compressor time is a confirmed minimum, not the full heating period.",
        evidence: "Only confirmed samples are counted. Phase durations are not compressor runtime.",
        phases: ["Heat pump only", "Heat pump + boiler", "Boiler only", "Defrost", "Unknown phase or sampling gap"],
      },
      title: "Daily summary", subtitle: "Cycles · duration · quality · events",
      tab_today: "Today", tab_overview: "Overview", tab_quality: "Quality",
      tab_cycles: "Cycles", tab_duration: "Duration", tab_events: "Events",
      days: "days", d: "d", heating: "Heating", dhw: "Hot water", cooling: "Cooling",
      running: "Running", idle: "Compressor off", cycle_unknown: "Compressor status unknown", since: "since", run_for: "running for",
      live_score: "Live score", cycles_today: "Cycles today", starts_today: "Starts today",
      runtime_today: "Runtime today", cop_today: "COP today", quality_today: "Quality today",
      buh_today: "Backup heater", defrost_today: "Defrosts",
      defrost_counts: "Source: {native} · DCM observed: {computed}",
      defrost_regressed: "The counter went down today. The daily total is temporarily unknown.",
      alerts_today: "Today's alerts", no_alerts: "No alerts today", alerts_unavailable: "Today’s alerts are unavailable",
      alert_original: "Original text, not stored in your language at the time.",
      first_run: "The first cycle is still running. Quality and per-cycle numbers appear when it ends.",
      sv_line: "Whole heat pump against your baseline: {parts}.", sv_day: "{day} {v}", sv_less: "{p} % ({k} kWh less)", sv_more: "{p} % ({k} kWh more)", sv_month: "this month {p} %",
      no_data: "No daily data yet. Numbers appear after the first full day.",
      not_found: "Daikin Cycle ML entities not found. Is the integration set up?",
      quality_now: "Older days are converted to today's scoring rule, so every day can be compared.",
      carry_help: "Light = runs on: that day the heat pump ran in a cycle that began the day before, or that is not finished yet. Example 1+2: 1 finished cycle that started that day, 2 that run on. A cycle that runs on counts only once, on the day it started, when it is finished.",
      avg_cycle: "Avg cycle", longest_cycle: "Longest cycle", still: "Still running", whole: "Whole cycles started this day",
      cycle_help: "Each block is one run with its duration on that day; the total is on top. A run past midnight is on both days: tap the day it started for the whole duration. The average and longest cycle are for whole cycles.",
      carry: "Runs on", started: "started", green: "Green share today", green_of: "{g} of {h} kWh", starts_unit: "heat pump's own counter",
      quality_mixed: "Scoring rules changed. Scores using different rules are not compared.",
      quality: "Quality", avg_quality: "Avg quality", cycles: "Cycles", runtime: "Runtime",
      avg_run: "Avg run segment", longest: "Longest run segment", best_day: "Best day", worst_day: "Worst day",
      run_segment_help: "A run crossing midnight has a separate segment on each day. These figures describe segments, not full runs.",
      mode_split: "Runtime per mode", trends: "Trends", per_day: "per day",
      good_days: "Good days", mid_days: "Mid days", low_days: "Low days",
      total: "Total", avg_day: "Avg/day", max_day: "Max day",
      buh_min: "Backup heater (min)", defrost_events: "Observed defrosts", per_cycle: "per cycle",
      quality_chart: "Quality per day", cycles_chart: "Cycles per day",
      duration_chart: "Runtime per day", events_chart: "Events per day",
      good: "Good ≥70", mid: "Mid 40–70", low: "Low <40", avg: "average",
      tap_day: "Tap a day for details", close: "Close",
      day_open: "includes runs that carry on", carried: "run from an earlier day",
      h_quality: "Quality = average score of the cycles that started that day (0–100). The average counts every cycle once. A day covered only by a run that started earlier shows that run's score as an open point, outside the average.",
      h_cycles: "A cycle is one continuous compressor run. Many short cycles cost efficiency and wear.",
      h_duration: "Runtime per day split per mode. Runs crossing midnight count on both days.",
      h_events: "Backup-heater minutes and defrosts per day. Few is good.",
      h_today: "Live values of today. The day resets at midnight.",
      sev_info: "info", sev_warning: "warning", sev_critical: "critical",
      ago: "ago", today: "today", yesterday: "yesterday", show_all: "Show all", show_less: "Show less",
    },
    nl: {
      sessions: {
        title: "Recente hybride sessies vandaag",
        elapsed: "Verstreken",
        active: "Laatst actief gemeten",
        empty: "Nog geen sessies vastgelegd",
        unconfirmed: "Met de beschikbare metingen kon geen verwarmingssessie worden bevestigd. Dit betekent niet dat de verwarming stopte. Ongewijzigde MQTT-metingen krijgen in Home Assistant niet altijd een nieuw tijdstempel.",
        noPhases: "Geen faseverdeling vastgelegd",
        unknownStart: "Start niet gemeten", unknownEnd: "Einde niet gemeten",
        basis: "De balken tonen verstreken sessietijd, niet de gemeten compressorbedrijfstijd.",
        bridge: "Ketelfasen volgen de ketelstatus van de bridge.",
        proxy: "Ketelfasen volgen de warmtevraag, geen meting van de brander.",
      },
      hybrid: {
        title: "Hybride activiteit vandaag",
        compressorTime: "Gemeten compressorbedrijfstijd",
        compressorStarts: "Bevestigde compressorstarts",
        episode: "Actieve verwarmingsperiode",
        idle: "Geen actieve verwarmingsperiode vastgelegd",
        lastEpisode: "Laatst vastgelegde verwarmingsperiode",
        coverage: "Geclassificeerde tijd: {time}",
        noCoverage: "Nog geen gemeten tijd",
        minimum: "De gemeten compressortijd is een minimum, niet de duur van de hele verwarmingsperiode.",
        evidence: "Alleen bevestigde metingen tellen mee. Faseduren zijn geen compressorbedrijfstijd.",
        phases: ["Alleen warmtepomp", "Warmtepomp + ketel", "Alleen ketel", "Ontdooien", "Onbekende fase of meetgat"],
      },
      title: "Dagoverzicht", subtitle: "Cycli · duur · kwaliteit · events",
      tab_today: "Vandaag", tab_overview: "Overzicht", tab_quality: "Kwaliteit",
      tab_cycles: "Cycli", tab_duration: "Duur", tab_events: "Events",
      days: "dagen", d: "d", heating: "Verwarming", dhw: "Warm water", cooling: "Koeling",
      running: "In bedrijf", idle: "Compressor uit", cycle_unknown: "Compressorstatus onbekend", since: "sinds", run_for: "draait",
      live_score: "Live score", cycles_today: "Cycli vandaag", starts_today: "Starts vandaag",
      runtime_today: "Bedrijfstijd vandaag", cop_today: "COP vandaag", quality_today: "Kwaliteit vandaag",
      buh_today: "Bijverwarming", defrost_today: "Ontdooiingen",
      defrost_counts: "Bron: {native} · DCM telde: {computed}",
      defrost_regressed: "De teller is vandaag gedaald. Het dagtotaal is voorlopig onbekend.",
      alerts_today: "Meldingen vandaag", no_alerts: "Geen meldingen vandaag", alerts_unavailable: "Meldingen van vandaag zijn niet beschikbaar",
      alert_original: "Oorspronkelijke tekst, destijds niet in jouw taal bewaard.",
      first_run: "De eerste cyclus loopt nog. Kwaliteit en cijfers per cyclus verschijnen zodra hij stopt.",
      sv_line: "Hele warmtepomp tegen je basislijn: {parts}.", sv_day: "{day} {v}", sv_less: "{p} % ({k} kWh minder)", sv_more: "{p} % ({k} kWh meer)", sv_month: "deze maand {p} %",
      no_data: "Nog geen dagdata. De cijfers verschijnen na de eerste volledige dag.",
      not_found: "Daikin Cycle ML-entiteiten niet gevonden. Is de integratie ingesteld?",
      quality_now: "Oudere dagen zijn omgerekend naar de huidige scoreregel, zodat alle dagen te vergelijken zijn.",
      carry_help: "Licht = loopt door: de warmtepomp draaide die dag in een run die de dag ervoor begon, of die nu nog bezig is. Voorbeeld 1+2: 1 afgeronde run die op die dag startte, 2 die doorlopen. Een doorlopende run telt maar één keer mee: op de dag dat hij startte, zodra hij klaar is.",
      avg_cycle: "Gem. cyclus", longest_cycle: "Langste cyclus", still: "Loopt nog", whole: "Hele cycli gestart op deze dag",
      cycle_help: "Elk blok is één run met de duur op die dag; bovenaan staat het totaal. Een run over middernacht staat op beide dagen: tik op de startdag voor de hele duur. De gemiddelde en langste cyclus gaan over hele cycli.",
      carry: "Loopt door", started: "gestart", green: "Groen aandeel vandaag", green_of: "{g} van {h} kWh", starts_unit: "teller van de warmtepomp",
      quality_mixed: "De scoreregels zijn gewijzigd. Scores volgens verschillende regels worden niet vergeleken.",
      quality: "Kwaliteit", avg_quality: "Gem. kwaliteit", cycles: "Cycli", runtime: "Bedrijfstijd",
      avg_run: "Gem. runsegment", longest: "Langste runsegment", best_day: "Beste dag", worst_day: "Slechtste dag",
      run_segment_help: "Een run over middernacht wordt per dag opgesplitst. Deze cijfers gaan over die delen, niet over volledige runs.",
      mode_split: "Bedrijfstijd per modus", trends: "Trends", per_day: "per dag",
      good_days: "Goede dagen", mid_days: "Matige dagen", low_days: "Slechte dagen",
      total: "Totaal", avg_day: "Gem./dag", max_day: "Max dag",
      buh_min: "Backup heater (min)", defrost_events: "Waargenomen ontdooiingen", per_cycle: "per cyclus",
      quality_chart: "Kwaliteit per dag", cycles_chart: "Cycli per dag",
      duration_chart: "Bedrijfstijd per dag", events_chart: "Events per dag",
      good: "Goed ≥70", mid: "Matig 40–70", low: "Laag <40", avg: "gemiddelde",
      tap_day: "Tik op een dag voor details", close: "Sluiten",
      day_open: "inclusief doorlopende runs", carried: "run van een eerdere dag",
      h_quality: "Kwaliteit = gemiddelde score van de cycli die die dag startten (0–100). Het gemiddelde telt elke cyclus één keer. Een dag met alleen een run die eerder startte toont de score van die run als open punt, buiten het gemiddelde.",
      h_cycles: "Een cyclus is één ononderbroken compressorrun. Veel korte cycli kosten rendement en slijtage.",
      h_duration: "Bedrijfstijd per dag per modus. Runs over middernacht tellen op beide dagen.",
      h_events: "Minuten backup heater en ontdooiingen per dag. Weinig is goed.",
      h_today: "Live waarden van vandaag. De dag begint opnieuw om middernacht.",
      sev_info: "info", sev_warning: "waarschuwing", sev_critical: "kritiek",
      ago: "geleden", today: "vandaag", yesterday: "gisteren", show_all: "Alles tonen", show_less: "Minder tonen",
    },
    fr: {
      sessions: {
        title: "Sessions hybrides récentes aujourd’hui",
        elapsed: "Durée écoulée",
        active: "Dernière observation : active",
        empty: "Aucune session enregistrée",
        unconfirmed: "Les mesures disponibles ne permettent pas de confirmer une session de chauffage. Cela ne signifie pas que le chauffage s’est arrêté. Home Assistant ne renouvelle pas toujours l’horodatage des valeurs MQTT inchangées.",
        noPhases: "Aucun détail des phases enregistré",
        unknownStart: "Début non observé", unknownEnd: "Fin non observée",
        basis: "Les barres montrent le temps écoulé de la session, pas le temps de marche mesuré du compresseur.",
        bridge: "Les phases chaudière suivent l’état de la passerelle.",
        proxy: "Les phases chaudière sont déduites de la demande, pas d’une mesure du brûleur.",
      },
      hybrid: {
        title: "Activité hybride aujourd'hui",
        compressorTime: "Temps de marche mesuré du compresseur",
        compressorStarts: "Démarrages confirmés du compresseur",
        episode: "Épisode de chauffage en cours",
        idle: "Aucun épisode de chauffage en cours enregistré",
        lastEpisode: "Dernier épisode de chauffage enregistré",
        coverage: "Temps classé : {time}",
        noCoverage: "Pas encore de mesure de durée",
        minimum: "Le temps mesuré du compresseur est un minimum, pas la durée totale de l’épisode.",
        evidence: "Seules les mesures confirmées sont comptées. Les durées des phases ne sont pas le temps de marche du compresseur.",
        phases: ["Pompe à chaleur seule", "Pompe à chaleur + chaudière", "Chaudière seule", "Dégivrage", "Phase inconnue ou mesure manquante"],
      },
      title: "Résumé quotidien", subtitle: "Cycles · durée · qualité · événements",
      tab_today: "Aujourd'hui", tab_overview: "Synthèse", tab_quality: "Qualité",
      tab_cycles: "Cycles", tab_duration: "Durée", tab_events: "Événements",
      days: "jours", d: "j", heating: "Chauffage", dhw: "Eau chaude", cooling: "Rafraîchissement",
      running: "En marche", idle: "Compresseur arrêté", cycle_unknown: "État du compresseur inconnu", since: "depuis", run_for: "en marche depuis",
      live_score: "Score en direct", cycles_today: "Cycles du jour", starts_today: "Démarrages du jour",
      runtime_today: "Marche du jour", cop_today: "COP du jour", quality_today: "Qualité du jour",
      buh_today: "Appoint", defrost_today: "Dégivrages",
      defrost_counts: "Source : {native} · Détectés par DCM : {computed}",
      defrost_regressed: "Le compteur a baissé aujourd’hui. Le total du jour reste provisoirement inconnu.",
      alerts_today: "Alertes du jour", no_alerts: "Aucune alerte aujourd'hui", alerts_unavailable: "Alertes du jour indisponibles",
      alert_original: "Texte d'origine, pas enregistré dans votre langue à l'époque.",
      first_run: "Le premier cycle est toujours en cours. La qualité et les chiffres par cycle apparaissent à sa fin.",
      sv_line: "Pompe à chaleur entière, par rapport à votre référence : {parts}.", sv_day: "{day} {v}", sv_less: "{p} % ({k} kWh de moins)", sv_more: "{p} % ({k} kWh de plus)", sv_month: "ce mois-ci {p} %",
      no_data: "Pas encore de données journalières. Elles apparaissent après la première journée complète.",
      not_found: "Entités Daikin Cycle ML introuvables. L'intégration est-elle configurée ?",
      quality_now: "Les jours plus anciens sont convertis selon la règle de notation actuelle pour rester comparables.",
      carry_help: "En clair = se poursuit : ce jour-là, la pompe à chaleur tournait dans un cycle commencé la veille ou pas encore terminé. Exemple 1+2 : 1 cycle terminé qui a démarré ce jour-là, 2 qui se poursuivent. Un tel cycle ne compte qu'une fois, le jour où il a démarré, quand il est terminé.",
      avg_cycle: "Cycle moyen", longest_cycle: "Cycle le plus long", still: "En cours", whole: "Cycles entiers démarrés ce jour",
      cycle_help: "Chaque bloc est un cycle avec sa durée ce jour-là ; le total est au-dessus. Un cycle qui passe minuit figure sur les deux jours : touchez le jour de départ pour la durée entière. Le cycle moyen et le plus long portent sur des cycles entiers.",
      carry: "Se poursuit", started: "démarrés", green: "Part verte du jour", green_of: "{g} sur {h} kWh", starts_unit: "compteur de la pompe à chaleur",
      quality_mixed: "Les règles de notation ont changé. Les scores calculés selon des règles différentes ne sont pas comparés.",
      quality: "Qualité", avg_quality: "Qualité moy.", cycles: "Cycles", runtime: "Marche",
      avg_run: "Segment moyen", longest: "Plus long segment", best_day: "Meilleur jour", worst_day: "Pire jour",
      run_segment_help: "Un cycle qui traverse minuit est découpé par jour. Ces chiffres décrivent les segments, pas les cycles entiers.",
      mode_split: "Marche par mode", trends: "Tendances", per_day: "par jour",
      good_days: "Bons jours", mid_days: "Jours moyens", low_days: "Jours faibles",
      total: "Total", avg_day: "Moy./jour", max_day: "Jour max",
      buh_min: "Appoint (min)", defrost_events: "Dégivrages observés", per_cycle: "par cycle",
      quality_chart: "Qualité par jour", cycles_chart: "Cycles par jour",
      duration_chart: "Marche par jour", events_chart: "Événements par jour",
      good: "Bon ≥70", mid: "Moyen 40–70", low: "Faible <40", avg: "moyenne",
      tap_day: "Toucher un jour pour le détail", close: "Fermer",
      day_open: "cycles qui se poursuivent compris", carried: "cycle d'un jour précédent",
      h_quality: "Qualité = score moyen des cycles démarrés ce jour-là (0–100). La moyenne compte chaque cycle une fois. Un jour couvert seulement par un cycle démarré plus tôt montre le score de ce cycle en point ouvert, hors moyenne.",
      h_cycles: "Un cycle est une marche continue du compresseur. Beaucoup de cycles courts coûtent rendement et usure.",
      h_duration: "Marche par jour et par mode. Un cycle à cheval sur minuit compte sur les deux jours.",
      h_events: "Minutes d'appoint et dégivrages par jour. Peu, c'est bien.",
      h_today: "Valeurs du jour en direct. La journée repart à minuit.",
      sev_info: "info", sev_warning: "avertissement", sev_critical: "critique",
      ago: "plus tôt", today: "aujourd'hui", yesterday: "hier", show_all: "Tout afficher", show_less: "Afficher moins",
    },
    it: {
      sessions: {
        title: "Sessioni ibride recenti di oggi",
        elapsed: "Tempo trascorso",
        active: "Ultima osservazione: attiva",
        empty: "Nessuna sessione registrata",
        unconfirmed: "Le misure disponibili non permettono di confermare una sessione di riscaldamento. Non significa che il riscaldamento si sia fermato. Home Assistant non aggiorna sempre l’orario delle misure MQTT rimaste invariate.",
        noPhases: "Nessun dettaglio delle fasi registrato",
        unknownStart: "Inizio non osservato", unknownEnd: "Fine non osservata",
        basis: "Le barre mostrano il tempo trascorso della sessione, non quello misurato del compressore.",
        bridge: "Le fasi caldaia seguono lo stato del bridge.",
        proxy: "Le fasi caldaia derivano dalla richiesta, non da una misura del bruciatore.",
      },
      hybrid: {
        title: "Attività ibrida di oggi",
        compressorTime: "Tempo di funzionamento misurato del compressore",
        compressorStarts: "Avvii confermati del compressore",
        episode: "Episodio di riscaldamento in corso",
        idle: "Nessun episodio di riscaldamento in corso registrato",
        lastEpisode: "Ultimo episodio di riscaldamento registrato",
        coverage: "Tempo classificato: {time}",
        noCoverage: "Nessuna durata misurata per ora",
        minimum: "Il tempo misurato del compressore è un minimo, non la durata dell’intero episodio.",
        evidence: "Si contano solo le misure confermate. La durata delle fasi non è il tempo di funzionamento del compressore.",
        phases: ["Solo pompa di calore", "Pompa di calore + caldaia", "Solo caldaia", "Sbrinamento", "Fase sconosciuta o misura mancante"],
      },
      title: "Riepilogo giornaliero", subtitle: "Cicli · durata · qualità · eventi",
      tab_today: "Oggi", tab_overview: "Panoramica", tab_quality: "Qualità",
      tab_cycles: "Cicli", tab_duration: "Durata", tab_events: "Eventi",
      days: "giorni", d: "g", heating: "Riscaldamento", dhw: "Acqua calda", cooling: "Raffrescamento",
      running: "In funzione", idle: "Compressore spento", cycle_unknown: "Stato del compressore sconosciuto", since: "da", run_for: "in funzione da",
      live_score: "Punteggio live", cycles_today: "Cicli di oggi", starts_today: "Avvii di oggi",
      runtime_today: "Funzionamento oggi", cop_today: "COP di oggi", quality_today: "Qualità di oggi",
      buh_today: "Resistenza ausiliaria", defrost_today: "Sbrinamenti",
      defrost_counts: "Fonte: {native} · Rilevati da DCM: {computed}",
      defrost_regressed: "Il contatore è diminuito oggi. Il totale del giorno è temporaneamente sconosciuto.",
      alerts_today: "Avvisi di oggi", no_alerts: "Nessun avviso oggi", alerts_unavailable: "Avvisi di oggi non disponibili",
      alert_original: "Testo originale, allora non salvato nella tua lingua.",
      first_run: "Il primo ciclo è ancora in corso. La qualità e i valori per ciclo compaiono quando termina.",
      sv_line: "Intera pompa di calore rispetto al riferimento: {parts}.", sv_day: "{day} {v}", sv_less: "{p} % ({k} kWh in meno)", sv_more: "{p} % ({k} kWh in più)", sv_month: "questo mese {p} %",
      no_data: "Ancora nessun dato giornaliero. I valori compaiono dopo la prima giornata completa.",
      not_found: "Entità di Daikin Cycle ML non trovate. L'integrazione è configurata?",
      quality_now: "I giorni più vecchi sono convertiti alla regola di valutazione attuale, così tutti i giorni sono confrontabili.",
      carry_help: "Chiaro = prosegue: quel giorno la pompa di calore lavorava in un ciclo iniziato il giorno prima o non ancora finito. Esempio 1+2: 1 ciclo finito partito quel giorno, 2 che proseguono. Un ciclo che prosegue conta una volta sola, nel giorno in cui è partito, quando è finito.",
      avg_cycle: "Ciclo medio", longest_cycle: "Ciclo più lungo", still: "Ancora in corso", whole: "Cicli interi avviati in questo giorno",
      cycle_help: "Ogni blocco è un ciclo con la sua durata in quel giorno; in alto c'è il totale. Un ciclo oltre la mezzanotte è su entrambi i giorni: tocca il giorno di avvio per la durata intera. Il ciclo medio e il più lungo riguardano cicli interi.",
      carry: "Prosegue", started: "avviati", green: "Quota verde oggi", green_of: "{g} di {h} kWh", starts_unit: "contatore della pompa di calore",
      quality_mixed: "Le regole di valutazione sono cambiate. I punteggi calcolati con regole diverse non vengono confrontati.",
      quality: "Qualità", avg_quality: "Qualità media", cycles: "Cicli", runtime: "Funzionamento",
      avg_run: "Segmento medio", longest: "Segmento più lungo", best_day: "Giorno migliore", worst_day: "Giorno peggiore",
      run_segment_help: "Un ciclo a cavallo della mezzanotte è diviso per giorno. Questi valori riguardano i segmenti, non i cicli interi.",
      mode_split: "Funzionamento per modalità", trends: "Tendenze", per_day: "al giorno",
      good_days: "Giorni buoni", mid_days: "Giorni medi", low_days: "Giorni scarsi",
      total: "Totale", avg_day: "Media/giorno", max_day: "Giorno max",
      buh_min: "Resistenza ausiliaria (min)", defrost_events: "Sbrinamenti osservati", per_cycle: "per ciclo",
      quality_chart: "Qualità per giorno", cycles_chart: "Cicli per giorno",
      duration_chart: "Funzionamento per giorno", events_chart: "Eventi per giorno",
      good: "Buono ≥70", mid: "Medio 40–70", low: "Scarso <40", avg: "media",
      tap_day: "Tocca un giorno per i dettagli", close: "Chiudi",
      day_open: "compresi i cicli che proseguono", carried: "ciclo di un giorno precedente",
      h_quality: "Qualità = punteggio medio dei cicli avviati quel giorno (0–100). La media conta ogni ciclo una volta. Un giorno coperto solo da un ciclo iniziato prima mostra il punteggio di quel ciclo come punto vuoto, fuori dalla media.",
      h_cycles: "Un ciclo è un funzionamento continuo del compressore. Molti cicli brevi costano efficienza e usura.",
      h_duration: "Funzionamento per giorno e per modalità. I cicli a cavallo della mezzanotte contano su entrambi i giorni.",
      h_events: "Minuti di resistenza ausiliaria e sbrinamenti per giorno. Pochi è bene.",
      h_today: "Valori di oggi in tempo reale. La giornata riparte a mezzanotte.",
      sev_info: "info", sev_warning: "avviso", sev_critical: "critico",
      ago: "fa", today: "oggi", yesterday: "ieri", show_all: "Mostra tutto", show_less: "Mostra meno",
    },
  };

  /* ------------------------------------------------------------------ */
  /* pure helpers (exported for tests on window.DaikinDailySummaryCard)  */
  /* ------------------------------------------------------------------ */

  const esc = (s) => String(s === undefined || s === null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

  const num = (v) => {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
    const s = String(v);
    if (s === "unknown" || s === "unavailable" || s === "None") return null;
    const x = parseFloat(s);
    return isFinite(x) ? x : null;
  };


  const durationSeconds = (entity) => {
    const n = num(entity?.state), unit = entity?.attributes?.unit_of_measurement ?? "s";
    const seconds = n * { __proto__: null, "μs": 0.000001, ms: 0.001, s: 1, min: 60, h: 3600, d: 86400, w: 604800 }[unit];
    return n !== null && seconds >= 0 && Number.isFinite(seconds) ? seconds : null;
  };
  function pickLang(hass, config, csAttrs) {
    const ov = String((config && config.language) || "").toLowerCase();
    if (LANGS.includes(ov)) return ov;
    const ha = String((hass && ((hass.locale && hass.locale.language) || hass.language)) || "")
      .toLowerCase().slice(0, 2);
    if (LANGS.includes(ha)) return ha;
    const cl = String((csAttrs && csAttrs.configured_language) || "").toLowerCase();
    return LANGS.includes(cl) ? cl : "en";
  }

  /* role -> entity_id. Registry first (translation_key, any language,
     optional device_id), then the object-id suffix fallback. */
  function resolveEntities(hass, config) {
    const out = {};
    const states = (hass && hass.states) || {};
    const ents = (hass && hass.entities) || {};
    /* several heat pumps (one entry each): without device_id every role comes
       from the same device, the first one found, never a mix */
    let dev = config && config.device_id;
    if (!dev) {
      const first = Object.keys(ents).find((id) => ents[id] && ents[id].platform === DOMAIN && ents[id].device_id && states[id]);
      dev = first ? ents[first].device_id : null;
    }
    let prefix = null;
    for (const role of Object.keys(SUFFIX)) {
      let found = null;
      for (const id of Object.keys(ents)) {
        const e = ents[id];
        if (!e || e.disabled_by || e.platform !== DOMAIN || e.translation_key !== role) continue;
        if (id.indexOf("sensor.") !== 0 || !states[id]) continue;
        if (dev && e.device_id !== dev) continue;
        found = id; break;
      }
      if (!found && !dev) {
        const ids = Object.keys(states).filter((i) => i.indexOf("sensor.") === 0 && !ents[i]?.disabled_by);
        for (const sfx of SUFFIX[role]) {
          found = (prefix && ids.find((i) => i === "sensor." + prefix + "_" + sfx))
            || (prefix ? null : ids.find((i) => i.indexOf(DOMAIN) !== -1 && i.endsWith("_" + sfx)) || ids.find((i) => i.endsWith("_" + sfx))) || null;
          if (found) { if (!prefix) prefix = found.slice("sensor.".length, found.length - sfx.length - 1); break; }
        }
      }
      out[role] = found;
    }
    return out;
  }

  // A run flag is dated by the heating run start, not by the defrost start.
  const observedDefrostCount = (v) => Number.isSafeInteger(v) && v >= 0 ? v : null;

  /* per-day rows (one per day + mode) -> one object per day */
  function buildDays(attrs) {
    const rows = Array.isArray(attrs && attrs.days) ? attrs.days : [];
    const ev = (attrs && attrs.events_by_day) || {};
    const by = new Map();
    const dayRow = (day, eventsOnly) => ({
      day, eventsOnly, cycles: 0, runs: 0, dur_min: 0, dur_max: 0,
      q_sum: 0, q_w: 0, quality: null, q_run: null, q_versions: new Set(), run_versions: new Set(), converted: false, buh: 0,
      buh_min: null, defrost_events: null,
      modes: { heating: null, dhw: null, cooling: null },
    });
    for (const r of rows) {
      if (!r || !r.day) continue;
      if (!by.has(r.day)) by.set(r.day, dayRow(r.day, false));
      const d = by.get(r.day);
      const cyc = num(r.cycles) || 0;
      const runs = num(r.runs) !== null ? num(r.runs) : cyc;
      const dur = num(r.dur_min) || 0;
      d.cycles += cyc; d.runs += runs; d.dur_min += dur;
      d.dur_max = Math.max(d.dur_max, num(r.dur_max) || 0);
      d.buh += num(r.buh) || 0;
      /* #1574: the day under the current scoring rule, when DCM could convert it */
      const qNow = num(r.quality_now), q = qNow ?? num(r.quality_avg);
      if (q !== null) {
        const w = Math.max(1, cyc);
        d.q_sum += q * w; d.q_w += w;
        d.q_versions.add(qNow !== null ? 3 : num(r.quality_version) ?? 2);
        d.converted ||= qNow !== null;
      }
      /* #648: a day only a run from an earlier day covered: that run's score */
      const qrNow = num(r.quality_run_now), qr = qrNow ?? num(r.quality_run);
      if (qr !== null) {
        if (d.q_run === null || qr < d.q_run) d.q_run = qr;
        d.run_versions.add(qrNow !== null ? 3 : num(r.quality_run_version) ?? 2);
        d.converted ||= qrNow !== null;
      }
      const m = MODES.includes(r.mode) ? r.mode : null;
      if (m) d.modes[m] = { cycles: cyc, runs, dur_min: dur, quality: q, dur_max: num(r.dur_max) || 0,
        full: Array.isArray(r.run_mins) ? r.run_mins.map(nonnegative).filter((v) => v !== null) : null,
        parts: Array.isArray(r.part_mins) ? r.part_mins.map(nonnegative).filter((v) => v !== null) : null, open: r.part_open === true };
    }
    // Recorder can have real events on a day without any cycle data.
    for (const [day, e] of Object.entries(ev)) {
      if (!by.has(day) && /^\d{4}-\d{2}-\d{2}$/.test(day)
          && (nonnegative(e?.buh_min) > 0 || observedDefrostCount(e?.defrost_events) > 0)) {
        by.set(day, dayRow(day, true));
      }
    }
    return Array.from(by.values()).map((d) => {
      d.quality = d.q_w > 0 ? d.q_sum / d.q_w : null;
      if (d.quality !== null) d.q_run = null;
      const versions = d.quality !== null ? d.q_versions : d.run_versions;
      d.quality_version = versions.size > 1 ? 0 : (versions.values().next().value ?? null);
      d.avg_run = d.runs > 0 ? d.dur_min / d.runs : null;
      const e = ev[d.day];
      if (e) {
        d.buh_min = d.eventsOnly ? nonnegative(e.buh_min) : num(e.buh_min);
        d.defrost_events = observedDefrostCount(e.defrost_events);
      }
      return d;
    }).sort((a, b) => (a.day < b.day ? -1 : 1));
  }

  /* period statistics over the window (#436: quality = all cycles) */
  function periodStats(days) {
    const s = {
      days: days.filter((d) => !d.eventsOnly).length, cycles: 0, runs: 0, minutes: 0, q_sum: 0, q_w: 0,
      buh_min: 0, buh_days: 0, defrosts: 0, longest: 0, buh_known: false, defrost_known: false, defrost_complete: days.length > 0,
      mode_min: { heating: 0, dhw: 0, cooling: 0 }, mode_cycles: { heating: 0, dhw: 0, cooling: 0 },
      good: 0, mid: 0, low: 0, best: null, worst: null, quality_mixed: false,
      converted: days.some((d) => d.converted), full: null,
    };
    /* #1574: whole cycles, when every day row brings them */
    const parts = days.flatMap((d) => MODES.map((k) => d.modes[k]).filter(Boolean));
    if (parts.length && parts.every((p) => p.full)) {
      const all = parts.flatMap((p) => p.full);
      s.full = { avg: all.length ? all.reduce((a, v) => a + v, 0) / all.length : null, longest: all.length ? Math.max(...all) : null };
    }
    for (const d of days) {
      s.cycles += d.cycles; s.runs += d.runs; s.minutes += d.dur_min;
      s.q_sum += d.q_sum; s.q_w += d.q_w;
      s.buh_known ||= !d.eventsOnly || d.buh_min !== null;
      s.defrost_known ||= d.defrost_events !== null;
      s.defrost_complete &&= d.defrost_events !== null;
      s.buh_min += d.buh_min || 0;
      if ((d.buh_min || 0) > 0 || d.buh > 0) s.buh_days += 1;
      s.defrosts += d.defrost_events ?? 0; s.longest = Math.max(s.longest, d.dur_max);
      for (const m of MODES) {
        if (d.modes[m]) { s.mode_min[m] += d.modes[m].dur_min; s.mode_cycles[m] += d.modes[m].cycles; }
      }
      if (d.quality !== null) {
        if (d.quality >= 70) s.good++; else if (d.quality >= 40) s.mid++; else s.low++;
        if (!s.best || d.quality > s.best.quality) s.best = d;
        if (!s.worst || d.quality < s.worst.quality) s.worst = d;
      }
    }
    const versions = new Set(days.map((d) => d.quality_version).filter((v) => v != null));
    s.quality_mixed = versions.size > 1 || versions.has(0);
    if (s.quality_mixed) {
      s.best = null; s.worst = null;
    }
    if (s.best && s.worst && s.best.day === s.worst.day) s.worst = null;
    s.quality = !s.quality_mixed && s.q_w > 0 ? s.q_sum / s.q_w : null;
    s.avg_run = s.runs > 0 ? s.minutes / s.runs : null;
    s.cycles_per_day = s.days > 0 ? s.cycles / s.days : null;
    return s;
  }

  const qColor = (q) => (q === null || q === undefined ? "var(--secondary-text-color)"
    : q >= 70 ? C.good : q >= 40 ? C.mid : C.low);

  /* ------------------------------------------------------------------ */
  /* formatting                                                          */
  /* ------------------------------------------------------------------ */

  function runClock(lang, timeZone, now) {
    const dateOpts = { year:"numeric", month:"2-digit", day:"2-digit" };
    const format = (opts) => new Intl.DateTimeFormat(lang, { timeZone, ...opts });
    let dayKey;
    try { dayKey = format(dateOpts); }
    catch { timeZone = undefined; dayKey = format(dateOpts); }
    const day = (ms) => dayKey.format(ms);
    const today = day(now), weekday = format({ weekday:"short" });
    const dateName = format({ month:"short", day:"numeric" });
    const timeOpts = { hour:"2-digit", minute:"2-digit", hourCycle:"h23" };
    const minute = format(timeOpts);
    let exact, offsetClock;
    try { offsetClock = format({ ...timeOpts, timeZoneName:"shortOffset" }); }
    catch { offsetClock = null; }
    const offset = (ms) => offsetClock?.formatToParts(ms).find((p) => p.type === "timeZoneName")?.value;
    const crossesOffsets = (a, b) => offset(a) !== offset(b);
    const datePrefix = (ms, show) => show ? dateName.format(ms) + " " : "";
    const time = (ms, precise, distinguish) => {
      const shown = precise ? (exact ||= format({ ...timeOpts, second:"2-digit" })) : minute;
      return shown.format(ms) + (distinguish ? " " + offset(ms) : "");
    };
    return {
      since: (ms) => (day(ms) === today ? "" : weekday.format(ms) + " ")
        + time(ms, false, crossesOffsets(ms, now)),
      range: (part) => {
        const a = part.start * 1000, b = part.end * 1000;
        const startDay = day(a), crossesDay = startDay !== day(b), distinguish = crossesOffsets(a, b);
        const precise = part.start % 60 !== 0 || part.end % 60 !== 0;
        return datePrefix(a, crossesDay || startDay !== today) + time(a, precise, distinguish)
          + "–" + datePrefix(b, crossesDay) + time(b, precise, distinguish);
      },
    };
  }

  function makeFmt(lang) {
    const nf1 = new Intl.NumberFormat(lang, { maximumFractionDigits: 1, minimumFractionDigits: 1 });
    const nf0 = new Intl.NumberFormat(lang, { maximumFractionDigits: 0 });
    const wd = new Intl.DateTimeFormat(lang, { weekday: "short" });
    const dm = new Intl.DateTimeFormat(lang, { day: "numeric", month: "short" });
    const hm = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const date = (day) => { const p = String(day).split("-").map(Number); return new Date(p[0], p[1] - 1, p[2]); };
    return {
      lang,
      n0: (v) => (v === null || v === undefined || !isFinite(v) ? "—" : nf0.format(v)),
      n1: (v) => (v === null || v === undefined || !isFinite(v) ? "—" : nf1.format(v)),
      pct: (v) => (v === null || v === undefined || !isFinite(v) ? "—" : nf0.format(v) + " %"),
      dur: (min) => {
        if (min === null || min === undefined || !isFinite(min)) return "—";
        const rounded = Math.round(min);
        if (rounded < 60) return nf0.format(rounded) + " min";
        const h = Math.floor(rounded / 60), m = rounded % 60;
        return h + " h" + (m ? " " + String(m).padStart(2, "0") : "");
      },
      hours: (min) => (min === null || !isFinite(min) ? "—" : nf1.format(min / 60) + " h"),
      wd: (day) => wd.format(date(day)),
      dm: (day) => dm.format(date(day)),
      time: (ts) => hm.format(new Date(ts)),
      date,
    };
  }

  /* ------------------------------------------------------------------ */
  /* SVG charts                                                          */
  /* ------------------------------------------------------------------ */

  /* #466: drawn at the card's own width (setChartWidth) so text and bars
     keep their size on a wide desktop card; 360 under Node / before layout. */
  let W = 360;
  function setChartWidth(px) {
    const w = Math.round(Number(px));
    W = isFinite(w) && w > 0 ? Math.max(300, Math.min(1400, w)) : 360;
    return W;
  }
  const chartH = (h) => Math.round(h * Math.min(1.5, Math.max(1, W / 360)));

  function chartFrame(h, yMax, ticks, fmtTick) {
    const top = 14, bottom = h - 26, left = 30, right = W - 6;
    const y = (v) => bottom - (v / yMax) * (bottom - top);
    let s = "";
    const seen = new Set();
    for (const t of ticks) {
      /* #435: a maximum of 1 gave the labels 0 / 1 / 1 (0.5 rounded) */
      const lab = fmtTick(t);
      if (seen.has(lab)) continue;
      seen.add(lab);
      s += `<line x1="${left}" x2="${right}" y1="${y(t)}" y2="${y(t)}" class="grid"/>`
        + `<text x="${left - 4}" y="${y(t) + 3}" class="tick" text-anchor="end">${esc(lab)}</text>`;
    }
    return { s, top, bottom, left, right, y };
  }

  function niceMax(v) {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }

  function xAxis(days, f, fr, sel) {
    const n = days.length, slot = (fr.right - fr.left) / Math.max(1, n);
    const every = n > 16 ? 3 : n > 9 ? 2 : 1;
    let s = "";
    days.forEach((d, i) => {
      if (i % every !== 0 && i !== n - 1) return;
      const x = fr.left + slot * (i + 0.5);
      s += `<text x="${x}" y="${fr.bottom + 11}" class="xl${sel === d.day ? " sel" : ""}" text-anchor="middle">${esc(f.wd(d.day))}</text>`
        + `<text x="${x}" y="${fr.bottom + 21}" class="xs" text-anchor="middle">${esc(f.date(d.day).getDate())}</text>`;
    });
    return { s, slot };
  }

  /* stacked bars: series = [{key, color, get(d)}] */
  function barChart(days, series, opts, f, sel) {
    const h = chartH(170);
    const totals = days.map((d) => series.reduce((a, se) => a + (se.get(d) || 0), 0));
    const top = Math.max(1, ...totals), yMax = niceMax(top);
    /* #1574: no half steps under a whole number ("13h" stood at 12.5) */
    const fr = chartFrame(h, yMax, Number.isInteger(yMax / 2) ? [0, yMax / 2, yMax] : [0, yMax], opts.tick);
    const ax = xAxis(days, f, fr, sel);
    const bw = Math.max(4, Math.min(26, ax.slot * 0.62));
    let bars = "";
    days.forEach((d, i) => {
      const x = fr.left + ax.slot * (i + 0.5) - bw / 2;
      let acc = 0;
      for (const se of series) {
        const v = se.get(d) || 0;
        if (v <= 0) continue;
        const y0 = fr.y(acc), y1 = fr.y(acc + v);
        bars += `<rect x="${x}" y="${y1}" width="${bw}" height="${Math.max(0.5, y0 - y1)}" rx="2" fill="${se.color}"${se.light ? ' opacity="0.35"' : ""}/>`;
        acc += v;
      }
      if (opts.label && totals[i] > 0 && days.length <= 15) {
        bars += `<text x="${x + bw / 2}" y="${fr.y(totals[i]) - 3}" class="val" text-anchor="middle">${esc(opts.label(totals[i], d))}</text>`;
      }
      bars += `<rect x="${fr.left + ax.slot * i}" y="${fr.top}" width="${ax.slot}" height="${fr.bottom - fr.top}" class="hit${sel === d.day ? " on" : ""}" data-day="${esc(d.day)}"/>`;
    });
    let avg = "";
    if (opts.avg !== null && opts.avg !== undefined && opts.avg > 0) {
      avg = `<line x1="${fr.left}" x2="${fr.right}" y1="${fr.y(opts.avg)}" y2="${fr.y(opts.avg)}" class="avgline"/>`;
    }
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img">${fr.s}${bars}${avg}${ax.s}</svg>`;
  }

  function qualityChart(days, avg, f, sel, mixed) {
    const h = chartH(170);
    const qs = days.map((d) => (d.quality !== null ? d.quality : d.q_run)).filter((q) => q !== null);
    const lo = qs.length && Math.min(...qs) >= 70 ? 50 : qs.length && Math.min(...qs) >= 40 ? 20 : 0;
    const base = chartFrame(h, 100 - lo, [], String);
    const fr = Object.assign({}, base, { y: (v) => base.y(Math.max(0, v - lo)) });
    fr.s = [lo, 40, 70, 100].filter((t) => t >= lo).map((t) => `<line x1="${fr.left}" x2="${fr.right}" y1="${fr.y(t)}" y2="${fr.y(t)}" class="grid"/>`
      + `<text x="${fr.left - 4}" y="${fr.y(t) + 3}" class="tick" text-anchor="end">${t}</text>`).join("");
    const ax = xAxis(days, f, fr, sel);
    const band = (a, b, col) => `<rect x="${fr.left}" y="${fr.y(b)}" width="${fr.right - fr.left}" height="${fr.y(a) - fr.y(b)}" fill="${col}" opacity="0.08"/>`;
    let s = band(70, 100, C.good) + (lo < 70 ? band(Math.max(lo, 40), 70, C.mid) : "") + (lo < 40 ? band(lo, 40, C.low) : "");
    const pts = [];
    days.forEach((d, i) => {
      const q = d.quality !== null ? d.quality : d.q_run;
      if (q !== null) pts.push({ d, q, run: d.quality === null, x: fr.left + ax.slot * (i + 0.5), y: fr.y(q) });
    });
    if (avg !== null) s += `<line x1="${fr.left}" x2="${fr.right}" y1="${fr.y(avg)}" y2="${fr.y(avg)}" class="avgline"/>`;
    /* #1574: a line for every stretch scored under one rule */
    const parts = [];
    for (const p of pts) {
      const part = parts[parts.length - 1], v = p.d.quality_version;
      if (part && (!mixed || (v !== 0 && v === part[part.length - 1].d.quality_version))) part.push(p); else parts.push([p]);
    }
    for (const part of parts) {
      if (part.length > 1) s += `<polyline points="${part.map((p) => p.x + "," + p.y).join(" ")}" class="qline"/>`;
    }
    pts.forEach((p, i) => {
      const last = i === pts.length - 1;
      s += p.run
        ? `<circle cx="${p.x}" cy="${p.y}" r="3.5" fill="none" stroke="${qColor(p.q)}" stroke-width="1.5" stroke-dasharray="2 2" opacity="0.8"/>`
        : `<circle cx="${p.x}" cy="${p.y}" r="${last ? 5 : 4}" fill="var(--card-background-color, #fff)" stroke="${qColor(p.q)}" stroke-width="2.5"/>`;
      if (days.length <= 15 && !p.run) s += `<text x="${p.x}" y="${p.y - 8}" class="val" text-anchor="middle" fill="${qColor(p.q)}">${esc(f.n0(p.q))}</text>`;
    });
    days.forEach((d, i) => {
      s += `<rect x="${fr.left + ax.slot * i}" y="${fr.top}" width="${ax.slot}" height="${fr.bottom - fr.top}" class="hit${sel === d.day ? " on" : ""}" data-day="${esc(d.day)}"/>`;
    });
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img">${fr.s}${s}${ax.s}</svg>`;
  }

  function spark(values, color) {
    const v = values.filter((x) => x !== null && isFinite(x));
    if (v.length < 2) return "";
    const max = Math.max(...v), min = Math.min(0, ...v), w = 100, h = 28;
    const pts = values.map((x, i) => (x === null || !isFinite(x) ? null
      : (i / (values.length - 1)) * w + "," + (h - 2 - ((x - min) / Math.max(1e-9, max - min)) * (h - 4)))).filter(Boolean);
    return `<svg viewBox="0 0 ${w} ${h}" class="spark" preserveAspectRatio="none"><polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
  }

  /* #466: a trend with its numbers: the last day in bold, the range under it */
  function sparkCell(label, values, color, fmt) {
    const v = values.filter((x) => x !== null && isFinite(x));
    const last = v.length ? v[v.length - 1] : null;
    const range = v.length > 1 ? fmt(Math.min(...v)) + " – " + fmt(Math.max(...v)) : "";
    return `<div><span class="tl">${esc(label)}</span>`
      + `<span class="sv" style="color:color-mix(in srgb, ${color} 45%, var(--primary-text-color, #202020))">${esc(last === null ? "—" : fmt(last))}</span>`
      + spark(values, color) + (range ? `<span class="sr">${esc(range)}</span>` : "") + `</div>`;
  }

  /* ------------------------------------------------------------------ */
  /* view model + rendering                                              */
  /* ------------------------------------------------------------------ */

  const nonnegative = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null;

  function localDay(now, timeZone) {
    // Match Home Assistant's calendar day even when the browser is elsewhere.
    try {
      const fmt = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" });
      const parts = Object.fromEntries(fmt.formatToParts(now).map(({ type, value }) => [type, value]));
      return `${parts.year}-${parts.month}-${parts.day}`;
    } catch { return ""; }
  }

  function hybridSessions(rows, nowS) {
    if (!Array.isArray(rows)) return null;
    const valid = [];
    for (const row of rows) {
      const start = nonnegative(row?.start_ts), end = nonnegative(row?.end_ts);
      if (start === null || end === null || start <= 0 || end <= start || end > nowS) continue;
      const measured = [];
      let invalid = !Array.isArray(row.segments);
      for (const seg of invalid ? [] : row.segments) {
        const a = nonnegative(seg?.start_ts), b = nonnegative(seg?.end_ts);
        const phase = HYBRID_PHASES.indexOf(seg?.phase);
        if (a === null || b === null || a < start || b > end || b <= a || phase < 0 || phase === HYBRID_PHASES.length - 1) {
          invalid = true; break;
        }
        measured.push({ start: a, end: b, phase });
      }
      measured.sort((a, b) => a.start - b.start);
      const parts = [];
      const unknown = HYBRID_PHASES.length - 1;
      let at = start;
      for (const part of measured) {
        if (part.start < at) { invalid = true; break; }
        if (part.start > at) parts.push({ start: at, end: part.start, phase: unknown });
        parts.push(part);
        at = part.end;
      }
      if (at < end && parts.length) parts.push({ start: at, end, phase: unknown });
      const lastObservedActive = row.active === true && row.unknown_end !== true;
      const stale = lastObservedActive && nowS - end > 90;
      valid.push({ start, end, lastObservedActive, unknownStart: row.unknown_start === true,
        unknownEnd: row.unknown_end === true || stale, parts: invalid ? [] : parts });
    }
    // Sort by actual timestamp, not localized label; never draw duplicate coverage.
    valid.sort((a, b) => a.start - b.start || b.end - a.end);
    const ordered = [];
    for (const session of valid) {
      if (!ordered.length || session.start >= ordered.at(-1).end) ordered.push(session);
    }
    return ordered;
  }

  function hybridToday(payload, now, timeZone) {
    if (payload?.enabled !== true) return null;
    const validDay = typeof payload.day === "string" && payload.day === localDay(now, timeZone);
    const observed = validDay ? nonnegative(payload.observed_s) : null;
    const starts = validDay ? nonnegative(payload.compressor_starts) : null;
    const phases = HYBRID_PHASES.map((key) => validDay ? nonnegative(payload.phases?.[key]) : null);
    return {
      observed, phases,
      compressor_s: validDay ? nonnegative(payload.compressor_s) : null,
      starts: Number.isInteger(starts) ? starts : null,
      sessions: validDay ? hybridSessions(payload.sessions, now / 1000) : Array.isArray(payload.sessions) ? [] : null,
      boilerEvidence: validDay ? payload.boiler_evidence : null,
      timeZone,
    };
  }

  function defrostCounts(entity) {
    if (entity?.state === "unknown" && entity.attributes?.reason_unknown === "defrost_counter_regressed") {
      return { value: null, regressed: true };
    }
    const value = num(entity?.state);
    const { native_count: native, computed_count: computed } = entity?.attributes || {};
    // The entity's preferred state is unchanged; stale attributes on an
    // unavailable entity and missing counts must not be read as live zeroes.
    const distinct = value !== null && Number.isInteger(native) && native >= 0
      && Number.isInteger(computed) && computed >= 0 && native !== computed;
    return distinct ? { value, native, computed } : { value };
  }

  function buildModel(hass, config, now) {
    const ids = resolveEntities(hass, config);
    const offline = hass.connected === false;
    const raw = (role) => (ids[role] && hass.states[ids[role]]) || null;
    // Keep archived days and model identity readable during transport loss,
    // but do not present cached daily counters or retained unavailable attributes as live.
    const st = (role) => {
      const entity = raw(role);
      return entity?.state === "unavailable" || (offline && !["daily_summary_recent", "hp_specs", "cycle_state"].includes(role))
        ? null : entity;
    };
    const at = (role) => (st(role) && st(role).attributes) || {};
    const lang = pickLang(hass, config, at("cycle_state"));
    const ok = REQUIRED_ROLES.every((r) => ids[r]);
    const summary = at("daily_summary_recent");
    const allDays = ok ? buildDays(summary) : [];
    const win = WINDOWS.includes(Number(config.window)) ? Number(config.window) : 7;
    const specs = at("hp_specs");
    const cur = st("current_cycle");
    const curA = at("current_cycle");
    const running = MODES.includes(cur?.state);
    const cycleUnknown = !running && !["idle", "off"].includes(cur?.state);
    const alertsA = at("alerts_today");
    const stamp = now || Date.now();
    const timeZone = hass?.config?.time_zone;
    const hybrid = offline ? null : hybridToday(summary.hybrid_activity, stamp, timeZone);
    const last = at("last_cycle");
    const lastEnd = nonnegative(last.end_ts);
    const lastEpisode = hybrid && last.mode === "heating" && lastEnd !== null && lastEnd <= stamp / 1000
      ? nonnegative(last.duration_min) : null;
    return {
      ids, ok, lang, win, allDays, now: stamp, timeZone,
      model: specs.model ? String(specs.model).toUpperCase() : "",
      meta: [specs.family, num(specs.kw) ? num(specs.kw) + " kW" : "", specs.refrigerant]
        .filter((x) => x && String(x) !== "None").join(" · "),
      today: {
        running, cycleUnknown, mode: running ? cur.state : null, hybrid, lastEpisode,
        duration_min: num(curA.duration_min), started_at: num(curA.started_at),
        live_score: num(at("quality_today").live_score),
        quality: num(st("quality_today") && st("quality_today").state),
        /* #1574: without the pulses of a mode change, like the day table */
        cycles: cyclesToday(st("cycles_today")),
        starts: num(st("compressor_starts_today") && st("compressor_starts_today").state),
        starts_unit: at("compressor_starts_today").source === "native",
        green: greenToday(at("solar"), stamp, timeZone),
        runtime_s: durationSeconds(st("runtime_compressor_today")),
        cop: num(st("cop_combined_today") && st("cop_combined_today").state),
        buh_s: durationSeconds(st("runtime_buh_today")),
        buh_out_s: num(at("runtime_buh_today").outside_defrost_s),
        defrost_s: durationSeconds(st("defrost_duration_today")),
        defrosts: defrostCounts(st("defrost_count_today")),
        defrostLearning: at("defrost_count_today").defrost_learning,
        last_cycle_known: num(st("last_cycle") && st("last_cycle").state) !== null,
        alerts: Array.isArray(alertsA.alerts) ? alertsA.alerts : [],
        alertsUnavailable: offline || raw("alerts_today")?.state === "unavailable",
        sv: svToday(at("savings")),
      },
    };
  }

  /* #639 PR3: the last judged day against the frozen baseline (today is
     judged once it is finalised) and the month */
  function svToday(a) {
    if (!a || !a.baseline) return null;
    const days = (Array.isArray(a.days) ? a.days : []).filter((d) => d && !d.reason && num(d.saved_pct) !== null && num(d.saved_kwh) !== null);
    const month = (a.periods || {}).month || null;
    const last = days.length ? days[days.length - 1] : null;
    const monthPct = month && month.days ? num(month.saved_pct) : null;   /* always shown, ≈ while it is uncertain (#1885) */
    if (!last && monthPct === null) return null;
    return { day: last ? last.day : null, pct: last ? num(last.saved_pct) : null, kwh: last ? num(last.saved_kwh) : null,
      month: monthPct, sure: !!(month && month.shown) };
  }

  function cyclesToday(entity) {
    const all = num(entity?.state), real = num(entity?.attributes?.non_transient_cycles_today);
    return all === null || real === null ? all : Math.min(all, real);
  }

  /* #1574: how much of today's heat pump electricity was solar, straight or from the home battery */
  function greenToday(a, now, timeZone) {
    const ts = num(a.ts), d = a.today;
    if (ts === null || !d || localDay(ts * 1000, timeZone) !== localDay(now, timeZone)) return null;
    const kwh = nonnegative(d.green_kwh), hp = nonnegative(d.hp_kwh);
    return kwh === null || hp === null ? null : { pct: nonnegative(d.green_pct), kwh, hp };
  }

  /* title line of an alert message ("🧠 Daikin Cycle ML — ML anomaly detected") */
  /* #1579: a stored message is in the notification language, the card shows its
     own. The same titles as the messages (engine/alert_texts_*). */
  const ALERT_TITLES = {
    en: {
      blueprint_hunting: "Blueprint keeps reversing itself",
      blueprint_manual_change: "Changed by hand while a blueprint controls it",
      buh_excessive: "Backup heater used often",
      cop_degradation: "COP lower than last week",
      cop_low: "Low day COP",
      cop_physically_impossible: "Impossible COP value",
      cop_vs_datasheet_low: "COP below datasheet",
      db_retention_warning: "Database cleanup not running",
      defrost_excessive: "Many defrosts",
      dhw_pendulum: "Hot water reheats often",
      energy_daily_anomaly: "High electricity use today",
      high_cycle_rate: "Very many starts this hour",
      kmeans_retrain_stale: "Learning paused",
      missing_attributes: "Values missing from the heat pump source",
      ml_anomaly: "Unusual behaviour",
      pendulum_daily: "Many runs today",
      pendulum_hourly: "Many starts this hour",
      setpoint_osc: "Water target keeps changing",
      short_cycling: "Short cycling",
      short_cycling_pattern: "Repeated short runs",
      short_off: "Short pause between runs",
      short_run: "Short run",
      source_stale: "No data from ESPAltherma",
      stooklijn_advies: "Heating curve advice",
    },
    pl: {
      blueprint_hunting: "Automatyzacja wielokrotnie cofa własne zmiany",
      blueprint_manual_change: "Ręczna zmiana nastawy sterowanej przez automatyzację",
      buh_excessive: "Częsta praca grzałki wspomagającej",
      cop_degradation: "COP niższy niż w zeszłym tygodniu",
      cop_low: "Niski dzienny COP",
      cop_physically_impossible: "Niemożliwa wartość COP",
      cop_vs_datasheet_low: "COP poniżej wartości z karty katalogowej",
      db_retention_warning: "Czyszczenie bazy danych nie działa",
      defrost_excessive: "Częste odszranianie",
      dhw_pendulum: "Częste podgrzewanie CWU",
      energy_daily_anomaly: "Wysokie zużycie prądu dzisiaj",
      high_cycle_rate: "Bardzo dużo uruchomień w tej godzinie",
      kmeans_retrain_stale: "Uczenie wstrzymane",
      missing_attributes: "Brak wartości w źródle danych pompy ciepła",
      ml_anomaly: "Nietypowe zachowanie",
      pendulum_daily: "Dużo cykli dzisiaj",
      pendulum_hourly: "Dużo uruchomień w tej godzinie",
      setpoint_osc: "Częste zmiany zadanej temperatury zasilania",
      short_cycling_pattern: "Powtarzające się krótkie cykle",
      short_off: "Krótki postój między cyklami",
      short_run: "Krótki cykl",
      source_stale: "Brak danych z ESPAltherma",
      stooklijn_advies: "Zalecenie dla krzywej grzewczej",
    },
    nl: {
      blueprint_hunting: "Blueprint draait zichzelf steeds terug",
      blueprint_manual_change: "Handmatig gewijzigd terwijl een blueprint regelt",
      buh_excessive: "Elektrische bijverwarming vaak gebruikt",
      cop_degradation: "COP lager dan vorige week",
      cop_low: "Lage dag-COP",
      cop_physically_impossible: "Onmogelijke COP-waarde",
      cop_vs_datasheet_low: "COP onder de datasheet",
      db_retention_warning: "Database wordt niet opgeruimd",
      defrost_excessive: "Veel ontdooiingen",
      dhw_pendulum: "Boiler warmt vaak op",
      energy_daily_anomaly: "Hoog stroomverbruik vandaag",
      high_cycle_rate: "Zeer veel starts dit uur",
      kmeans_retrain_stale: "Leren gepauzeerd",
      missing_attributes: "Waarden ontbreken bij de bron",
      ml_anomaly: "Ongewoon gedrag",
      pendulum_daily: "Veel runs vandaag",
      pendulum_hourly: "Veel starts dit uur",
      setpoint_osc: "Gewenste aanvoertemperatuur wisselt steeds",
      short_cycling: "Pendelen",
      short_cycling_pattern: "Herhaalde korte runs",
      short_off: "Korte pauze tussen runs",
      short_run: "Korte run",
      source_stale: "Geen data van ESPAltherma",
      stooklijn_advies: "Stooklijn-advies",
    },
    fr: {
      blueprint_hunting: "Le blueprint annule sans cesse ses changements",
      blueprint_manual_change: "Modifié à la main pendant qu'un blueprint pilote",
      buh_excessive: "Appoint électrique souvent utilisé",
      cop_degradation: "COP plus bas que la semaine dernière",
      cop_low: "COP du jour bas",
      cop_physically_impossible: "Valeur de COP impossible",
      cop_vs_datasheet_low: "COP inférieur à la fiche technique",
      db_retention_warning: "Nettoyage de la base inactif",
      defrost_excessive: "Beaucoup de dégivrages",
      dhw_pendulum: "Le ballon d'ECS se réchauffe souvent",
      energy_daily_anomaly: "Consommation élevée aujourd'hui",
      high_cycle_rate: "Très nombreux démarrages cette heure",
      kmeans_retrain_stale: "Apprentissage en pause",
      missing_attributes: "Valeurs manquantes de la source",
      ml_anomaly: "Comportement inhabituel",
      pendulum_daily: "Beaucoup de cycles aujourd'hui",
      pendulum_hourly: "Beaucoup de démarrages cette heure",
      setpoint_osc: "La consigne de départ change sans cesse",
      short_cycling: "Fonctionnement en cycles courts",
      short_cycling_pattern: "Cycles courts répétés",
      short_off: "Pause courte entre deux cycles",
      short_run: "Cycle court",
      source_stale: "Plus de données d'ESPAltherma",
      stooklijn_advies: "Conseil de loi d'eau",
    },
    it: {
      blueprint_hunting: "Il blueprint annulla di continuo le sue modifiche",
      blueprint_manual_change: "Modificato a mano mentre un blueprint controlla",
      buh_excessive: "Resistenza ausiliaria usata spesso",
      cop_degradation: "COP più basso della settimana scorsa",
      cop_low: "COP di oggi basso",
      cop_physically_impossible: "Valore di COP impossibile",
      cop_vs_datasheet_low: "COP inferiore alla scheda tecnica",
      db_retention_warning: "Pulizia del database non attiva",
      defrost_excessive: "Molti sbrinamenti",
      dhw_pendulum: "Il serbatoio dell'acqua calda si riscalda spesso",
      energy_daily_anomaly: "Consumo elevato oggi",
      high_cycle_rate: "Moltissimi avvii in quest'ora",
      kmeans_retrain_stale: "Apprendimento in pausa",
      missing_attributes: "Valori mancanti dalla sorgente",
      ml_anomaly: "Comportamento insolito",
      pendulum_daily: "Molti cicli oggi",
      pendulum_hourly: "Molti avvii in quest'ora",
      setpoint_osc: "Il setpoint di mandata cambia continuamente",
      short_cycling: "Cicli brevi",
      short_cycling_pattern: "Cicli brevi ripetuti",
      short_off: "Pausa breve tra due cicli",
      short_run: "Ciclo breve",
      source_stale: "Nessun dato da ESPAltherma",
      stooklijn_advies: "Consiglio curva climatica",
    },
    de: {
      blueprint_hunting: "Blueprint macht sich ständig rückgängig",
      blueprint_manual_change: "Von Hand geändert, während ein Blueprint steuert",
      buh_excessive: "Heizstab oft in Betrieb",
      cop_degradation: "COP niedriger als letzte Woche",
      cop_low: "Niedriger Tages-COP",
      cop_physically_impossible: "Unmöglicher COP-Wert",
      cop_vs_datasheet_low: "COP unter Datenblatt",
      db_retention_warning: "Datenbankbereinigung läuft nicht",
      defrost_excessive: "Viele Abtauungen",
      dhw_pendulum: "Warmwasser wird oft nachgeheizt",
      energy_daily_anomaly: "Hoher Stromverbrauch heute",
      high_cycle_rate: "Sehr viele Starts in dieser Stunde",
      kmeans_retrain_stale: "Lernen pausiert",
      missing_attributes: "Werte fehlen in der Wärmepumpenquelle",
      ml_anomaly: "Ungewöhnliches Verhalten",
      pendulum_daily: "Viele Takte heute",
      pendulum_hourly: "Viele Starts in dieser Stunde",
      setpoint_osc: "Vorlaufsollwert ändert sich ständig",
      short_cycling: "Takten",
      short_cycling_pattern: "Wiederholte kurze Läufe",
      short_off: "Kurze Pause zwischen Läufen",
      short_run: "Kurzer Lauf",
      source_stale: "Keine Daten von ESPAltherma",
      stooklijn_advies: "Heizkurvenempfehlung",
    },
  };
  const firstTitle = (message) => {
    const first = String(message || "").split("\n")[0], i = first.indexOf("—");
    return (i >= 0 ? first.slice(i + 1) : first).trim();
  };
  const ownText = (a, lang) => (a && a.texts && typeof a.texts[lang] === "string" ? a.texts[lang] : null);
  /* true when the text can only be shown as it was written, in another language */
  function alertOriginal(a, lang) {
    if (ownText(a, lang) !== null || !alertBody(a)) return false;
    const title = firstTitle(a.message);
    return !Object.entries(ALERT_TITLES).some(([l, all]) => l === lang && all[a.type] === title);
  }
  function alertTitle(a, lang) {
    const own = (ALERT_TITLES[lang] || {})[a?.type];
    if (own) return own;
    const t = firstTitle(ownText(a, lang) ?? (a && a.message));
    return t || String((a && a.type) || "").replace(/_/g, " ");
  }

  /* body of an alert message: without the title and separator lines */
  function alertBody(a, lang) {
    return String(ownText(a, lang) ?? ((a && a.message) || "")).split("\n").slice(1)
      .filter((l) => !/^[\s━─=\-_]+$/.test(l)).join("\n").trim();
  }

  function tile(label, value, color, sub) {
    return `<div class="tile"><div class="tl">${esc(label)}</div>`
      + `<div class="tv"${color ? ` style="color:color-mix(in srgb, ${color} 45%, var(--primary-text-color, #202020))"` : ""}>${esc(value)}</div>`
      + (sub ? `<div class="ts">${esc(sub)}</div>` : "") + `</div>`;
  }

  function legend(items) {
    return `<div class="legend">${items.map((it) => `<span><i style="background:${it.c}"></i>${esc(it.l)}</span>`).join("")}</div>`;
  }

  function dayDetail(d, t, f) {
    if (!d) return "";
    let modes = "";
    for (const m of MODES) {
      const md = d.modes[m];
      if (!md || (md.cycles === 0 && md.dur_min === 0)) continue;
      modes += `<div class="mrow"><span>${MODE_ICON[m]} ${esc(t[m])}</span>`
        + `<span>${esc(f.n0(md.cycles))}${carriedRuns(md) ? "+" + esc(f.n0(carriedRuns(md))) : ""} × · ${esc(f.dur(md.dur_min))}</span>`
        + `<span style="color:color-mix(in srgb, ${qColor(md.quality)} 45%, var(--primary-text-color, #202020))">${esc(md.quality === null ? "—" : f.n0(md.quality))}</span></div>`;
    }
    const whole = MODES.flatMap((k) => ((d.modes[k] || {}).full || []).map((min) => MODE_ICON[k] + " " + f.dur(min)));
    if (whole.length) modes += `<div class="mrow"><span>${esc(t.whole)}</span><span>${esc(whole.join(" · "))}</span></div>`;
    const open = d.runs > d.cycles;
    return `<div class="detail" role="dialog"><div class="dh"><b>${esc(f.wd(d.day))} ${esc(f.dm(d.day))}</b>`
      + `<button class="x" data-act="close" aria-label="${esc(t.close)}">✕</button></div>`
      + `<div class="tiles">`
      + (d.eventsOnly ? "" :
        (d.quality === null && d.q_run !== null
          ? tile(t.quality, f.n0(d.q_run), qColor(d.q_run), t.carried)
          : tile(t.quality, d.quality === null ? "—" : f.n0(d.quality), qColor(d.quality)))
        + tile(t.cycles, f.n0(d.cycles))
        + tile(t.runtime, f.dur(d.dur_min))
        + tile(t.avg_run, f.dur(d.avg_run), null, open ? t.day_open : "")
        + tile(t.longest, f.dur(d.dur_max)))
      + (d.eventsOnly && d.buh_min === null ? "" : tile(t.buh_min,
        d.buh_min === null ? f.n0(d.buh) + " ×" : f.n0(d.buh_min), (d.buh_min || d.buh) ? C.buh : null))
      + (d.eventsOnly && d.defrost_events === null ? "" :
        tile(t.defrost_events, f.n0(d.defrost_events), d.defrost_events ? C.defrost : null))
      + `</div>${modes ? `<div class="modes">${modes}</div>` : ""}</div>`;
  }

  function svLine(sv, t, f, now, lang, timeZone) {
    const fill = (tpl, p) => String(tpl).replace(/\{(\w+)\}/g, (x, k) => (p[k] === undefined ? x : p[k]));
    const signed = (v) => (v >= 0 ? "−" : "+") + f.n1(Math.abs(v));
    const parts = [];
    if (sv.day) {
      // Yesterday on Home Assistant's calendar, not the browser's.
      const today = localDay(now, timeZone);
      const d = new Date(today ? Date.parse(today + "T00:00:00Z") - 86400000 : now - 86400000);
      const y = today ? d.toISOString().slice(0, 10)
        : d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
      const [yy, mo, dd] = sv.day.split("-").map(Number);
      const day = sv.day === y ? t.yesterday : new Date(yy, mo - 1, dd).toLocaleDateString(lang, { day: "numeric", month: "short" });
      parts.push(fill(t.sv_day, { day, v: fill(sv.pct >= 0 ? t.sv_less : t.sv_more, { p: signed(sv.pct), k: f.n1(Math.abs(sv.kwh)) }) }));
    }
    if (sv.month !== null) parts.push(fill(t.sv_month, { p: (sv.sure ? "" : "≈ ") + signed(sv.month) }));
    return `<div class="note" data-sv-today="1">📉 ${esc(fill(t.sv_line, { parts: parts.join(", ") }))}</div>`;
  }

  function hybridDuration(seconds, f) {
    if (seconds === null) return "—";
    return seconds > 0 && seconds < 60 ? "<1 min" : f.dur(seconds / 60);
  }

  function renderHybridSessions(h, t, f, ui, clock) {
    if (h.sessions === null) return "";
    const msg = t.sessions, labels = t.hybrid.phases;
    const longest = h.sessions.reduce((a, session) => Math.max(a, session.end - session.start), 1);
    const legendPhases = new Set();
    const rows = h.sessions.map((session) => {
      const duration = session.end - session.start;
      const open = ui.openHybrid?.has(String(session.start)) ? " open" : "";
      const band = session.parts.map((part) => {
        legendPhases.add(part.phase);
        return `<i class="hybrid-phase p${part.phase}" style="width:${100 * (part.end - part.start) / duration}%"></i>`;
      }).join("");
      const detail = session.parts.map((part) =>
        `<li data-session-phase="${HYBRID_PHASES[part.phase]}"><i aria-hidden="true" class="hybrid-phase p${part.phase}"></i>`
        + `<span>${esc(labels[part.phase])}</span><span>${esc(clock.range(part))}</span><b>${esc(hybridDuration(part.end - part.start, f))}</b></li>`
      ).join("");
      const bar = band ? `<span class="session-track" aria-hidden="true"><span style="width:${100 * duration / longest}%">${band}</span></span>` : "";
      const notes = [session.lastObservedActive ? msg.active : "", session.unknownStart ? msg.unknownStart : "",
        session.unknownEnd ? msg.unknownEnd : ""].filter(Boolean).join(" · ");
      return `<details class="hybrid-session" data-hybrid-session="${session.start}"${open}><summary>`
        + `<span class="session-line"><b>${esc(clock.range(session))}</b><span>${esc(msg.elapsed)}: ${esc(hybridDuration(duration, f))}</span></span>`
        + (notes ? `<span class="muted session-active">${esc(notes)}</span>` : "")
        + bar + "</summary>"
        + (detail ? `<ol class="session-detail">${detail}</ol>` : `<p class="muted">${esc(msg.noPhases)}</p>`) + "</details>";
    }).join("");
    const key = labels.map((label, i) => legendPhases.has(i)
      ? `<li><i aria-hidden="true" class="hybrid-phase p${i}"></i>${esc(label)}</li>` : "").join("");
    const evidence = h.boilerEvidence === "bridge_status" ? msg.bridge : h.boilerEvidence === "demand_proxy" ? msg.proxy : "";
    return `<section class="hybrid-sessions" aria-label="${esc(msg.title)}"><div class="sect">${esc(msg.title)}</div>`
      + (rows ? `<p class="muted session-basis">${esc(msg.basis)}${evidence ? " " + esc(evidence) : ""}</p>`
        + (key ? `<ul class="session-key">${key}</ul>` : "") + rows : `<p class="muted">${esc(h.boilerEvidence === "bridge_status" && h.phases.at(-1) > 0 ? msg.unconfirmed : msg.empty)}</p>`) + "</section>";
  }

  function renderHybrid(td, t, f, ui, clock) {
    const h = td.hybrid, msg = t.hybrid;
    const classified = h.observed > 0;
    const knownTimes = h.phases.map((v) => v || 0);
    const span = Math.max(1, (h.observed || 0) + knownTimes.at(-1), knownTimes.reduce((a, b) => a + b, 0));
    const phases = msg.phases.map((label, i) => {
      const value = classified || knownTimes[i] > 0 ? h.phases[i] : null;
      const bar = value > 0 ? `<span class="hybrid-track" aria-hidden="true"><i style="width:${100 * value / span}%"></i></span>` : "";
      return `<li data-hybrid-phase="${HYBRID_PHASES[i]}"><span>${esc(label)}</span><b>${esc(hybridDuration(value, f))}</b>${bar}</li>`;
    }).join("");
    return `<section class="hybrid-activity" aria-label="${esc(msg.title)}"><div class="sect">${esc(msg.title)}</div>`
      + `<div class="tiles hybrid-counters">${tile(msg.compressorTime, hybridDuration(h.compressor_s, f))}`
      + tile(msg.compressorStarts, f.n0(h.starts)) + `</div>`
      + (h.boilerEvidence === "bridge_status" && h.compressor_s !== null && knownTimes.at(-1) > 0
        ? `<p class="muted hybrid-coverage">${esc(msg.minimum)}</p>` : "")
      + `<p class="muted hybrid-coverage">${esc(classified ? msg.coverage.replace("{time}", hybridDuration(h.observed, f)) : msg.noCoverage)}</p>`
      + `<ul class="hybrid-phases">${phases}</ul><p class="muted hybrid-evidence">${esc(msg.evidence)}</p></section>`
      + renderHybridSessions(h, t, f, ui, clock);
  }

  function renderDefrostTile(defrosts, t, f) {
    if (defrosts.regressed) return tile(t.defrost_today, f.n0(defrosts.value), null, t.defrost_regressed);
    if (defrosts.native === undefined) {
      return tile(t.defrost_today, f.n0(defrosts.value), defrosts.value ? C.defrost : null);
    }
    const native = f.n0(defrosts.native), computed = f.n0(defrosts.computed);
    return tile(t.defrost_today, native + " / " + computed, C.defrost,
      t.defrost_counts.replace("{native}", native).replace("{computed}", computed));
  }

  const findings = {
    en: ["Why today?", "Check when the backup heater ran against hot water and outdoor temperature.", "Compare the two counts shown above. Do not add them together.", "Compare the length of completed runs on similar days in Duration.", "Compare defrosts in Events on equally cold and humid days."],
    pl: ["Dlaczego dzisiaj?", "Porównaj czas pracy grzałki z przygotowaniem CWU i temperaturą zewnętrzną.", "Porównaj obie liczby podane powyżej. Nie dodawaj ich do siebie.", "Porównaj długość zakończonych cykli w podobne dni na karcie Czas pracy.", "Porównaj odszraniania na karcie Zdarzenia w równie zimne i wilgotne dni."],
    nl: ["Waarom vandaag?", "Vergelijk de bijverwarming met warmwatergebruik en buitentemperatuur.", "Vergelijk de twee tellingen hierboven. Tel ze niet op.", "Vergelijk de duur van afgeronde cycli op vergelijkbare dagen bij Duur.", "Vergelijk ontdooiingen bij Events op even koude en vochtige dagen."],
    fr: ["Pourquoi aujourd’hui ?", "Comparez les périodes d’appoint à l’eau chaude et à la température extérieure.", "Comparez les deux comptages ci-dessus sans les additionner.", "Comparez la durée des cycles terminés sur des jours similaires dans Durée.", "Comparez les dégivrages dans Événements par temps aussi froid et humide."],
    it: ["Perché oggi?", "Confronta l’uso della resistenza con l’acqua calda e la temperatura esterna.", "Confronta i due conteggi qui sopra senza sommarli.", "Confronta la durata dei cicli conclusi in giorni simili in Durata.", "Confronta gli sbrinamenti in Eventi in giorni altrettanto freddi e umidi."],
    de: ["Warum heute?", "Vergleiche den Heizstabeinsatz mit Warmwasser und Außentemperatur.", "Vergleiche die beiden Zählungen oben. Zähle sie nicht zusammen.", "Vergleiche die Laufzeiten abgeschlossener Takte an ähnlichen Tagen unter Dauer.", "Vergleiche Abtauungen unter Ereignisse an ähnlich kalten und feuchten Tagen."],
  };

  function dailyFindings(m, t, f) {
    const td = m.today, d = td.defrosts, words = findings[m.lang] || findings.en;
    const rows = [];
    const add = (label, value, index) => rows.push(`<li data-daily-finding><b>${esc(label)} · ${esc(value)}</b> ${esc(words[index])}</li>`);
    /* #1875: normal defrosts and the heater inside them need no look, as in the Efficiency card (defrost_watch_pct) */
    const often = !(td.defrost_s !== null && td.runtime_s > 0) || td.defrost_s / td.runtime_s > 0.1;
    if ((td.buh_out_s ?? td.buh_s) > 0) add(t.buh_today, f.dur(td.buh_s / 60), 1);
    if (d.native !== undefined) add(t.defrost_today, f.n0(d.native) + " / " + f.n0(d.computed), 2);
    // Match the quality scale. Do not diagnose short cycling from the score alone.
    if (td.quality !== null && td.quality >= 0 && td.quality < 40 && td.cycles > 0 && !td.hybrid)
      add(t.quality_today, f.n0(td.quality), 3);
    if (d.native === undefined && d.value > 0 && often) add(t.defrost_today, f.n0(d.value), 4);
    return rows.length ? `<details class="note"><summary>${esc(words[0])} · ${rows.length}</summary><ul>${rows.join("")}</ul></details>` : "";
  }

  function renderToday(m, t, f, ui) {
    const td = m.today;
    const clock = td.started_at || td.hybrid?.sessions?.length ? runClock(m.lang, m.timeZone, m.now) : null;
    let s = "";
    const runFor = td.running && td.started_at ? Math.max(0, (m.now / 1000 - td.started_at) / 60) : td.duration_min;
    const hybridHeating = td.hybrid && td.running && td.mode === "heating";
    const liveTitle = td.running
      ? (hybridHeating ? t.hybrid.episode : t.running + " · " + (t[td.mode] || td.mode))
      : (td.cycleUnknown ? t.cycle_unknown : td.hybrid ? t.hybrid.idle : t.idle);
    s += `<div class="banner ${td.running ? "on" : ""}">`
      + `<span class="dot"></span><b>${td.running ? esc(MODE_ICON[td.mode] || "") + " " : ""}${esc(liveTitle)}</b>`
      + (td.running && runFor !== null ? `<span class="muted">${hybridHeating ? "" : esc(t.run_for) + " "}${esc(f.dur(runFor))}${td.started_at ? " · " + esc(t.since) + " " + esc(clock.since(td.started_at * 1000)) : ""}</span>` : "")
      + (td.running && td.live_score !== null ? `<span class="pill" style="background:${qColor(td.live_score)}">${esc(t.live_score)} ${esc(f.n0(td.live_score))}</span>` : "")
      + `</div>`;
    if (td.running && !td.last_cycle_known && (td.cycles || 0) === 0) s += `<div class="note">ℹ️ ${esc(t.first_run)}</div>`;
    if (td.hybrid) {
      if (td.lastEpisode !== null) s += `<div class="muted hybrid-last">${esc(t.hybrid.lastEpisode)}: <b>${esc(f.dur(td.lastEpisode))}</b></div>`;
      s += renderHybrid(td, t, f, ui, clock);
    }
    s += `<div class="tiles">`
      + tile(t.cycles_today, f.n0(td.cycles))
      + (td.hybrid ? "" : tile(t.starts_today, f.n0(td.starts), null, td.starts_unit && td.starts !== td.cycles ? t.starts_unit : "")
        + tile(t.runtime_today, td.runtime_s === null ? "—" : f.dur(td.runtime_s / 60)))
      + tile(t.cop_today, td.cop === null ? "—" : f.n1(td.cop))
      + (td.green ? tile(t.green, td.green.pct === null ? "—" : f.n0(td.green.pct) + " %", null,
        t.green_of.replace("{g}", f.n1(td.green.kwh)).replace("{h}", f.n1(td.green.hp))) : "")
      + tile(t.quality_today, td.quality === null ? "—" : f.n0(td.quality), qColor(td.quality))
      + tile(t.buh_today, td.buh_s === null ? "—" : f.dur(td.buh_s / 60), td.buh_s ? C.buh : null)
      + renderDefrostTile(td.defrosts, t, f)
      + `</div>`;
    s += dailyFindings(m, t, f);
    s += window.DcmDefrostLearning?.render(td.defrostLearning, m.lang, m.now / 1000, m.timeZone) || "";
    if (td.sv) s += svLine(td.sv, t, f, m.now, m.lang, m.timeZone);
    s += `<div class="sect">${esc(t.alerts_today)}${td.alerts.length ? ` · ${td.alerts.length}` : ""}</div>`;
    if (td.alertsUnavailable) {
      s += `<div class="note" role="status">${esc(t.alerts_unavailable)}</div>`;
    } else if (!td.alerts.length) {
      s += `<div class="note ok">✅ ${esc(t.no_alerts)}</div>`;
    } else {
      const shown = ui.allAlerts ? td.alerts : td.alerts.slice(0, ALERTS_SHOWN);
      shown.forEach((a, i) => {
        const sev = String(a.severity || "info");
        const col = C[sev] || C.info;
        const open = ui.alert === i;
        s += `<div class="alert" style="border-left-color:${col}" data-act="alert" data-i="${i}" tabindex="0" role="button" aria-expanded="${open}">`
          + `<div class="ah"><span>${esc(alertTitle(a, m.lang))}</span><span class="muted">${esc(String(a.time || "").slice(11, 16))}`
          + `${(num(a.count) || 0) > 1 ? " · " + esc(a.count) + "×" : ""} · <b style="color:color-mix(in srgb, ${col} 45%, var(--primary-text-color, #202020))">${esc(t["sev_" + sev] || sev)}</b></span></div>`
          + (open ? `<pre class="msg">${esc(alertBody(a, m.lang))}</pre>` + (alertOriginal(a, m.lang) ? `<div class="ts">${esc(t.alert_original)}</div>` : "") : "")
          + `</div>`;
      });
      if (td.alerts.length > ALERTS_SHOWN) {
        s += `<button class="more" data-act="more">${esc(ui.allAlerts ? t.show_less : t.show_all + " (" + td.alerts.length + ")")}</button>`;
      }
    }
    return s;
  }

  function renderOverview(days, ps, m, t, f, ui) {
    let s = `<div class="tiles">`
      + tile(t.avg_quality, ps.quality === null ? "—" : f.n0(ps.quality), qColor(ps.quality))
      + tile(t.cycles, ps.days ? f.n0(ps.cycles) : "—", null, ps.days ? f.n1(ps.cycles_per_day) + " " + t.per_day : "")
      + tile(t.runtime, f.hours(ps.days ? ps.minutes : null))
      + avgTile(ps, t, f)
      + tile(t.buh_min, f.n0(ps.buh_known ? ps.buh_min : null), ps.buh_min ? C.buh : null)
      + tile(t.defrost_events, f.n0(ps.defrost_known ? ps.defrosts : null), ps.defrosts ? C.defrost : null)
      + `</div>`;
    const tot = MODES.reduce((a, k) => a + ps.mode_min[k], 0);
    if (tot > 0) {
      s += `<div class="sect">${esc(t.mode_split)}</div><div class="split">`
        + MODES.filter((k) => ps.mode_min[k] > 0).map((k) => `<span style="flex:${ps.mode_min[k]};background:${C[k]}" title="${esc(t[k])}"></span>`).join("")
        + `</div>` + legend(MODES.filter((k) => ps.mode_min[k] > 0).map((k) => ({
          c: C[k], l: `${t[k]} ${Math.round((ps.mode_min[k] / tot) * 100)} % · ${ps.mode_cycles[k]}×`,
        })));
    }
    const bw = (lab, d, col) => (d ? `<div class="bw" data-day="${esc(d.day)}" role="button" tabindex="0" style="border-color:${col}">`
      + `<div class="tl" style="color:color-mix(in srgb, ${col} 45%, var(--primary-text-color, #202020))">${esc(lab)}</div><div><b>${esc(f.wd(d.day))} ${esc(f.dm(d.day))}</b></div>`
      + `<div class="tv" style="color:color-mix(in srgb, ${qColor(d.quality)} 45%, var(--primary-text-color, #202020))">${esc(f.n0(d.quality))}</div>`
      + `<div class="ts">${esc(f.n0(d.cycles))} × · ${esc(f.hours(d.dur_min))}</div></div>` : "");
    if (ps.quality_mixed) s += `<div class="muted">${esc(t.quality_mixed)}</div>`;
    if (ps.best) s += `<div class="bwrow">${bw("🏆 " + t.best_day, ps.best, C.good)}${bw("⚠️ " + t.worst_day, ps.worst, C.low)}</div>`;
    s += `<div class="sect">${esc(t.trends)}</div><div class="sparks">`
      + sparkCell(t.quality, ps.quality_mixed ? [] : days.map((d) => d.quality), C.good, f.n0)
      + sparkCell(t.cycles, days.map((d) => d.cycles), C.heating, f.n0)
      + sparkCell(t.runtime, days.map((d) => d.dur_min / 60), C.cooling, (h) => f.hours(h * 60))
      + `</div>`;
    return s;
  }

  function renderQuality(days, ps, t, f, ui) {
    return `<div class="sect">${esc(t.quality_chart)} <span class="muted">· ${esc(t.avg)} ${esc(ps.quality === null ? "—" : f.n0(ps.quality))}</span></div>`
      + (ps.quality_mixed ? `<div class="muted">${esc(t.quality_mixed)}</div>` : ps.converted ? `<div class="muted">${esc(t.quality_now)}</div>` : "")
      + qualityChart(days, ps.quality, f, ui.day, ps.quality_mixed)
      + legend([{ c: C.good, l: t.good }, { c: C.mid, l: t.mid }, { c: C.low, l: t.low }, { c: C.avg, l: t.avg }]
        .concat(days.some((d) => d.q_run !== null) ? [{ c: "transparent", l: "◌ " + t.carried }] : []))
      + `<div class="tiles">`
      + tile(t.avg_quality, ps.quality === null ? "—" : f.n0(ps.quality), qColor(ps.quality))
      + (ps.quality_mixed ? "" : tile(t.good_days, f.n0(ps.good), C.good) + tile(t.mid_days, f.n0(ps.mid), C.mid) + tile(t.low_days, f.n0(ps.low), C.low))
      + `</div>`;
  }

  const avgTile = (ps, t, f) => (ps.full ? tile(t.avg_cycle, f.dur(ps.full.avg)) : tile(t.avg_run, f.dur(ps.avg_run)));

  /* runs on the day that did not start and end counting there: from the day before, or still going */
  const carriedRuns = (md) => (md ? Math.max(0, md.runs - md.cycles) : 0);

  function renderCycles(days, ps, t, f, ui) {
    const carried = (d) => MODES.reduce((a, k) => a + carriedRuns(d.modes[k]), 0);
    const maxDay = days.reduce((a, d) => Math.max(a, d.cycles), 0);
    const present = MODES.filter((k) => days.some((d) => d.modes[k] && d.modes[k].runs > 0));
    return `<div class="sect">${esc(t.cycles_chart)}</div>`
      + barChart(days, MODES.flatMap((k) => [
        { key: k, color: C[k], get: (d) => (d.modes[k] ? d.modes[k].cycles : 0) },
        { key: k + "_on", color: C[k], light: true, get: (d) => carriedRuns(d.modes[k]) }]),
        { tick: (v) => f.n0(v), label: (v, d) => f.n0(d.cycles) + (carried(d) ? "+" + f.n0(carried(d)) : ""), avg: ps.cycles_per_day }, f, ui.day)
      + legend(present.flatMap((k) => [{ c: C[k], l: t[k] }].concat(days.some((d) => carriedRuns(d.modes[k]))
        ? [{ c: C[k] + "59", l: `${t[k]} (${t.carry.toLowerCase()})` }] : [])).concat([{ c: C.avg, l: t.avg }]))
      + (days.some(carried) ? `<div class="note" data-carry>${esc(t.carry_help)}</div>` : "")
      + `<div class="tiles">` + tile(t.total, f.n0(ps.cycles), null, t.started) + tile(t.avg_day, f.n1(ps.cycles_per_day))
      + tile(t.max_day, f.n0(maxDay)) + avgTile(ps, t, f) + `</div>`;
  }

  /* one block per run with its time on the day; the total above. Without that list: one block per mode */
  function runBars(days, f, avg, sel) {
    const h = chartH(250), tops = days.map((d) => d.dur_min / 60), top = Math.max(1, ...tops);
    const yMax = [2, 4, 6, 12, 24].find((v) => v >= top) || niceMax(top);
    const fr = chartFrame(h, yMax, [0, yMax / 2, yMax], (v) => f.n0(v) + "h"), ax = xAxis(days, f, fr, sel);
    const bw = Math.max(5, Math.min(44, ax.slot * 0.72)), short = (min) => { const m = Math.round(min); return m < 60 ? m + "m" : Math.floor(m / 60) + "h" + String(m % 60).padStart(2, "0"); };
    let s = "";
    days.forEach((d, i) => {
      const x = fr.left + ax.slot * (i + 0.5);
      let acc = 0;
      for (const k of MODES) {
        const md = d.modes[k];
        const list = !md || !(md.dur_min > 0) ? [] : md.parts && md.parts.length ? md.parts : [md.dur_min];
        list.forEach((min, j) => {
          const y1 = fr.y(acc + min / 60), px = fr.y(acc) - y1, live = md.open && j === list.length - 1;
          s += `<rect x="${x - bw / 2}" y="${y1}" width="${bw}" height="${Math.max(0.5, px - (px > 3 ? 1.2 : 0))}" rx="2" fill="${C[k]}"${live ? ' opacity="0.35"' : ""} data-run="${live ? "live" : k}"/>`;
          if (bw >= 28 && px >= 7.4) s += `<text x="${x}" y="${y1 + px / 2 + 2.4}" class="inbar${live ? " live" : k === "heating" ? "" : " dark"}" text-anchor="middle">${esc(short(min))}</text>`;
          acc += min / 60;
        });
      }
      if (acc > 0 && ax.slot >= 20) s += `<text x="${x}" y="${fr.y(acc) - 3}" class="val" text-anchor="middle">${esc(bw >= 28 ? short(d.dur_min) : f.n1(d.dur_min / 60))}</text>`;
      s += `<rect x="${fr.left + ax.slot * i}" y="${fr.top}" width="${ax.slot}" height="${fr.bottom - fr.top}" class="hit${sel === d.day ? " on" : ""}" data-day="${esc(d.day)}"/>`;
    });
    if (avg > 0) s += `<line x1="${fr.left}" x2="${fr.right}" y1="${fr.y(avg)}" y2="${fr.y(avg)}" class="avgline"/>`;
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img">${fr.s}${s}${ax.s}</svg>`;
  }

  function renderDuration(days, ps, t, f, ui) {
    const present = MODES.filter((k) => ps.mode_min[k] > 0), live = MODES.find((k) => days.some((d) => d.modes[k] && d.modes[k].open));
    return `<div class="sect">${esc(t.duration_chart)}</div>`
      + runBars(days, f, ps.days ? ps.minutes / 60 / ps.days : null, ui.day)
      + legend(present.map((k) => ({ c: C[k], l: t[k] })).concat(live ? [{ c: C[live] + "59", l: t.still }] : [], [{ c: C.avg, l: t.avg }]))
      + (ps.full ? `<div class="note">${esc(t.cycle_help)}</div>` : "")
      + `<div class="tiles">` + tile(t.total, f.hours(ps.minutes)) + tile(t.avg_day, f.hours(ps.days ? ps.minutes / ps.days : null))
      + avgTile(ps, t, f) + (ps.full ? tile(t.longest_cycle, f.dur(ps.full.longest)) : tile(t.longest, f.dur(ps.longest))) + `</div>`;
  }

  function renderEvents(days, ps, t, f, ui) {
    const defrostPerCycle = ps.defrost_complete && ps.cycles > 0 && !days.some((d) => d.eventsOnly && d.defrost_events > 0)
      ? f.n1(ps.defrosts / ps.cycles) : "—";
    return `<div class="sect">${esc(t.events_chart)}</div>`
      + barChart(days, [
        { key: "defrost", color: C.defrost, get: (d) => d.defrost_events },
      ], { tick: (v) => f.n0(v), label: (v) => f.n0(v), avg: null }, f, ui.day)
      + legend([{ c: C.defrost, l: t.defrost_events }])
      + barChart(days, [
        { key: "buh", color: C.buh, get: (d) => d.buh_min || 0 },
      ], { tick: (v) => f.n0(v), label: (v) => f.n0(v), avg: null }, f, ui.day)
      + legend([{ c: C.buh, l: t.buh_min }])
      + `<div class="tiles">` + tile(t.defrost_events, f.n0(ps.defrost_known ? ps.defrosts : null), ps.defrosts ? C.defrost : null, defrostPerCycle === "—" ? "" : defrostPerCycle + " " + t.per_cycle)
      + tile(t.buh_min, f.n0(ps.buh_known ? ps.buh_min : null), ps.buh_min ? C.buh : null, f.n0(ps.buh_days) + " " + t.days) + `</div>`;
  }

  function render(m, config, ui) {
    const t = I18N[m.lang];
    const f = makeFmt(m.lang);
    const title = config.title || t.title;
    const tabs = (Array.isArray(config.tabs) && config.tabs.length ? config.tabs : TABS).filter((x) => TABS.includes(x));
    const tab = tabs.includes(ui.tab) ? ui.tab : tabs[0];
    const calendar = '<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
      + 'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4h14a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm2-2v4m10-4v4M3 9h18m-13 5h3m3 0h3m-9 3h3"/></svg>';
    const sliders = '<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
      + 'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M5 3v18m7-18v18m7-18v18M2 9h6m1 6h6m1-8h6"/></svg>';
    const subtitle = ["Daikin Cycle ML", m.model, m.meta].filter(Boolean).join(" · ");
    const setup = window.DcmSetup?.I18N?.[m.lang]?.setup;
    const head = `<div class="head" data-ds-header><div class="ic" aria-hidden="true">${calendar}</div><div class="hm">`
      + `<div class="ht" title="${esc(title)}">${esc(title)}</div><div class="hs" title="${esc(t.subtitle)}">${esc(subtitle)}</div></div>`
      + (setup && m.ok ? `<button class="head-setup" type="button" data-act="setup" data-card-settings aria-label="${esc(setup)}" title="${esc(setup)}" aria-expanded="false">${sliders}</button>` : "")
      + "</div>";
    if (!m.ok) return head + `<div class="body"><div class="note warn">⚠️ ${esc(t.not_found)}</div></div>`;
    const days = m.allDays.slice(-ui.win);
    const ps = periodStats(days);
    const cycleDays = days.filter((d) => !d.eventsOnly);
    const shownDays = tab === "events" || tab === "overview" ? days : cycleDays;
    const showWin = tab !== "today";
    let s = head + `<div class="tabs n${tabs.length}" role="tablist" aria-label="${esc(t.title)}">`
      + tabs.map((k) => `<button type="button" role="tab" id="ds-tab-${k}" aria-controls="ds-panel"`
        + ` class="tab${k === tab ? " on" : ""}" aria-selected="${k === tab}" tabindex="${k === tab ? 0 : -1}"`
        + ` data-act="tab" data-tab="${k}">${esc(t["tab_" + k])}</button>`).join("")
      + `</div><div class="body" id="ds-panel" role="tabpanel" aria-labelledby="ds-tab-${tab}" tabindex="0">`;
    if (showWin) {
      s += `<div class="wins">` + WINDOWS.map((w) => `<button class="win${w === ui.win ? " on" : ""}" data-act="win" data-win="${w}">${w} ${esc(t.d)}</button>`).join("")
        + `<span class="muted">${days.length ? esc(f.dm(days[0].day)) + " → " + esc(f.dm(days[days.length - 1].day)) : ""}</span></div>`;
    }
    if (tab === "today") s += renderToday(m, t, f, ui);
    else if (!shownDays.length) s += `<div class="note">ℹ️ ${esc(t.no_data)}</div>`;
    else if (tab === "overview") s += renderOverview(cycleDays, ps, m, t, f, ui);
    else if (tab === "quality") s += renderQuality(cycleDays, ps, t, f, ui);
    else if (tab === "cycles") s += renderCycles(cycleDays, ps, t, f, ui);
    else if (tab === "duration") s += renderDuration(cycleDays, ps, t, f, ui);
    else if (tab === "events") s += renderEvents(days, ps, t, f, ui);
    const selectedDay = showWin && shownDays.find((d) => d.day === ui.day);
    if (showWin && shownDays.length) {
      s += dayDetail(selectedDay || null, t, f);
      if (!ui.day && tab !== "overview") s += `<div class="hint">👆 ${esc(t.tap_day)}</div>`;
    }
    if (config.show_help !== false) {
      const help = [t["h_" + tab]];
      if (cycleDays.length && ((selectedDay && !selectedDay.eventsOnly) || (!ps.full && ["overview", "cycles", "duration"].includes(tab)))) help.push(t.run_segment_help);
      if (help.some(Boolean)) s += `<div class="help">💡 ${esc(help.filter(Boolean).join(" "))}</div>`;
    }
    return s + `</div>`;
  }

  const STYLE = `
    :host { display: block; }
    ha-card { display: block; overflow: hidden; }
    .head { display:flex; gap:12px; align-items:center; padding:14px 14px 12px; }
    .ic { width:42px; height:42px; border-radius:12px; background:#08779e; color:white; display:grid; place-items:center; flex:none; }
    .hm { min-width:0; flex:1; }
    .ht { font-size:1.25em; font-weight:800; letter-spacing:-.025em; color:var(--primary-text-color);
      white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .hs { font-size:.8em; line-height:1.25; font-weight:500; color:var(--secondary-text-color); overflow-wrap:anywhere; margin-top:2px; }
    .head-setup { display:grid; place-items:center; min-width:44px; min-height:44px; flex:none; cursor:pointer;
      color:var(--primary-text-color); background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:9px; }
    .head-setup:focus-visible { outline:2px solid var(--dcm-accent, #0097e0); outline-offset:1px; }
    ha-card { container-type: inline-size; }
    .tabs { display: grid; grid-template-columns: repeat(6, 1fr); gap: 2px 4px; padding: 8px 8px 0;
      border-bottom: 1px solid var(--divider-color); }
    .tabs.n5 { grid-template-columns: repeat(5, 1fr); } .tabs.n4 { grid-template-columns: repeat(4, 1fr); }
    .tabs.n3 { grid-template-columns: repeat(3, 1fr); } .tabs.n2 { grid-template-columns: repeat(2, 1fr); }
    .tabs.n1 { grid-template-columns: 1fr; }
    @container (max-width: 540px) {
      .tabs, .tabs.n5, .tabs.n4 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
      .tabs .tab { padding-inline: 3px; }
    }
    @container (max-width: 17em) {
      .tabs, .tabs.n5, .tabs.n4, .tabs.n3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .tab { min-width: 0; overflow: hidden; text-overflow: ellipsis; border: 0; background: none; padding: 8px 10px; cursor: pointer; font: inherit;
      font-size: .86em; font-weight: 700; color: var(--secondary-text-color); border-bottom: 3px solid transparent;
      border-radius: 8px 8px 0 0; min-height: 40px; }
    .tab.on { color: var(--primary-text-color); border-bottom-color: var(--dcm-accent, #0097E0);
      background: var(--secondary-background-color); }
    .tab:focus-visible, .win:focus-visible, .alert:focus-visible, .bw:focus-visible, #ds-panel:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); }
    .body { padding: 12px 14px 14px; }
    .wins { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
    .win { border: 1px solid var(--divider-color); background: none; border-radius: 14px; padding: 4px 12px;
      cursor: pointer; font: inherit; font-size: .82em; font-weight: 700; color: var(--secondary-text-color); min-height: 30px; }
    .win.on { background: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); border-color: var(--dcm-action-background, color-mix(in srgb, var(--dcm-accent, #0097E0) 65%, #000)); color: #fff; }
    .muted { color: var(--secondary-text-color); font-size: .82em; font-weight: 500; }
    .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(126px, 100%), 1fr)); gap: 8px; margin: 8px 0; }
    .tile { background: var(--secondary-background-color); border-radius: 10px; padding: 8px 10px; min-width: 0; }
    .tl { font-size: .7em; font-weight: 700; text-transform: uppercase; letter-spacing: .3px; color: var(--secondary-text-color);
      overflow-wrap: anywhere; hyphens: auto; line-height: 1.25; }
    .tv { font-size: 1.3em; font-weight: 800; color: var(--primary-text-color); font-variant-numeric: tabular-nums; }
    .ts { font-size: .72em; color: var(--secondary-text-color); }
    .sect { font-weight: 800; margin: 12px 0 4px; color: var(--primary-text-color); font-size: .92em; }
    .chart { width: 100%; height: auto; display: block; touch-action: pan-y; }
    .chart .grid { stroke: var(--divider-color); stroke-width: 1; }
    .chart .tick, .chart .xs { font-size: 8px; fill: var(--secondary-text-color); }
    .chart .xl { font-size: 9px; font-weight: 700; fill: var(--primary-text-color); }
    .chart .xl.sel { fill: var(--dcm-accent, #0097E0); }
    .chart .inbar { font-size: 8.5px; font-weight: 700; fill: #fff; pointer-events: none; } .chart .inbar.dark { fill: #111; } .chart .inbar.live { fill: var(--primary-text-color); }
    .chart .val { font-size: 8.5px; font-weight: 800; fill: var(--primary-text-color);
      paint-order: stroke; stroke: var(--card-background-color, #fff); stroke-width: 3px; stroke-linejoin: round; }
    .chart .avgline { stroke: ${C.avg}; stroke-width: 1.5; stroke-dasharray: 4 3; }
    .chart .qline { fill: none; stroke: var(--dcm-accent, #0097E0); stroke-width: 2.5; stroke-linejoin: round; }
    .chart .hit { fill: transparent; cursor: pointer; }
    .chart .hit.on { fill: var(--dcm-accent, #0097E0); fill-opacity: .1; }
    .legend { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: .78em; color: var(--secondary-text-color); margin: 2px 0 6px; }
    .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
    .split { display: flex; height: 14px; border-radius: 7px; overflow: hidden; gap: 2px; }
    .bwrow { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 8px; }
    .bw { border: 2px solid; border-radius: 10px; padding: 8px 10px; cursor: pointer; color: var(--primary-text-color); }
    .sparks { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
    .sparks > div { background: var(--secondary-background-color); border-radius: 10px; padding: 6px 8px; }
    .spark { width: 100%; height: 28px; display: block; }
    .sparks .sv { display: block; font-size: 1.15em; font-weight: 800; line-height: 1.2; }
    .sparks .sr { display: block; font-size: .72em; color: var(--secondary-text-color); }
    .banner { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; padding: 10px 12px; border-radius: 10px;
      background: var(--secondary-background-color); color: var(--primary-text-color); }
    .banner .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--disabled-text-color, #9e9e9e); }
    .banner.on .dot { background: ${C.good}; box-shadow: 0 0 0 0 ${C.good}; animation: pulse 2s infinite; }
    @keyframes pulse { 0% { box-shadow: 0 0 0 0 rgba(67,160,71,.6); } 70% { box-shadow: 0 0 0 8px rgba(67,160,71,0); } 100% { box-shadow: 0 0 0 0 rgba(67,160,71,0); } }
    .pill { color: #fff; border-radius: 10px; padding: 2px 8px; font-size: .8em; font-weight: 800; margin-left: auto; }
    .note { padding: 10px 12px; border-radius: 10px; background: var(--secondary-background-color);
      color: var(--primary-text-color); font-size: .88em; margin: 8px 0; }
    .note.warn { border-left: 4px solid ${C.critical}; }
    .note.ok { border-left: 4px solid ${C.good}; }
    .alert { border-left: 4px solid; background: var(--secondary-background-color); border-radius: 8px;
      padding: 8px 10px; margin: 6px 0; cursor: pointer; color: var(--primary-text-color); }
    .ah { display: flex; justify-content: space-between; gap: 8px; font-weight: 700; font-size: .88em; }
    .msg { white-space: pre-wrap; font-family: var(--code-font-family, monospace); font-size: .78em; margin: 6px 0 0;
      color: var(--secondary-text-color); }
    .detail { margin-top: 10px; border: 1px solid var(--divider-color); border-radius: 12px; padding: 8px 10px;
      background: var(--card-background-color); }
    .dh { display: flex; justify-content: space-between; align-items: center; color: var(--primary-text-color); }
    .x { border: 0; background: none; cursor: pointer; font-size: 1em; color: var(--secondary-text-color); min-width: 32px; min-height: 32px; }
    .modes { border-top: 1px dashed var(--divider-color); padding-top: 6px; }
    .mrow { display: grid; grid-template-columns: 1.4fr 1.4fr .5fr; gap: 6px; font-size: .86em; padding: 2px 0; color: var(--primary-text-color); }
    .mrow span:last-child { text-align: right; font-weight: 800; }
    .more { border: 0; background: none; color: var(--dcm-text-accent, color-mix(in srgb, var(--dcm-accent, #0097E0) 45%, var(--primary-text-color, #202020))); font: inherit; font-weight: 700;
      font-size: .86em; cursor: pointer; padding: 6px 0; min-height: 32px; }
    .hybrid-last { margin: 8px 0; }
    .hybrid-activity { border: 1px solid var(--divider-color); border-radius: 12px; margin: 10px 0;
      padding: 10px; min-width: 0; color: var(--primary-text-color); }
    .hybrid-activity .sect { margin-top: 0; }
    .hybrid-counters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .hybrid-coverage, .hybrid-evidence { margin: 8px 0 3px; }
    .hybrid-phases { display: grid; gap: 6px; list-style: none; padding: 0; margin: 8px 0 0; }
    .hybrid-phases li { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 2px 6px;
      color: var(--primary-text-color); font-size: .82em; overflow-wrap: anywhere; }
    .hybrid-phases b { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .hybrid-track { display: block; grid-column: 1 / -1; height: 4px; background: var(--divider-color); border-radius: 3px; overflow: hidden; }
    .hybrid-track i { display: block; height: 100%; background: var(--dcm-accent, #0097E0); border-radius: inherit; }
    [data-hybrid-phase="unknown_s"] .hybrid-track i { background: var(--secondary-text-color); }
    .hybrid-sessions { margin: 10px 0; min-width: 0; color: var(--primary-text-color); }
    .session-basis { margin: 2px 0 6px; }
    .session-key { display: flex; flex-wrap: wrap; gap: 4px 10px; padding: 0; margin: 6px 0; list-style: none;
      color: var(--secondary-text-color); font-size: .75em; }
    .session-key li { display: flex; align-items: center; gap: 4px; }
    .hybrid-session { padding: 6px 8px; border-radius: 8px; margin: 6px 0; background: var(--secondary-background-color); }
    .hybrid-session summary { cursor: pointer; font-size: .87em; }
    .hybrid-session summary:focus-visible { outline: 2px solid var(--dcm-accent, #0097E0); outline-offset: 3px; }
    .session-line { display: inline-flex; align-items: baseline; gap: 2px 8px; flex-wrap: wrap; }
    .session-line > span { color: var(--secondary-text-color); white-space: normal; }
    .session-active { display: block; margin-top: 3px; }
    .session-track { display: block; height: 10px; background: var(--divider-color); border-radius: 5px; overflow: hidden; margin: 5px 0 1px; }
    .session-track > span { display: flex; height: 100%; }
    .hybrid-phase { display: block; height: 8px; width: 8px; flex-shrink: 0; border-radius: 2px; }
    .session-track .hybrid-phase { height: 100%; border-radius: 0; }
    .hybrid-phase.p0 { background: #238aca; } .hybrid-phase.p1 { background: #8d68d6; }
    .hybrid-phase.p2 { background: #e3953a; } .hybrid-phase.p3 { background: #44acaa; }
    .hybrid-phase.p4 { background: repeating-linear-gradient(130deg,var(--divider-color) 0 2px,var(--secondary-text-color) 2px 4px); }
    .session-detail { display: grid; list-style: none; margin: 8px 0 0; padding: 0; gap: 4px; font-size: .78em; }
    .session-detail li { display: grid; grid-template-columns: auto minmax(3em, 1fr) minmax(0, auto) auto; gap: 4px;
      align-items: baseline; border-top: 1px solid var(--divider-color); padding-top: 4px; }
    .session-detail span { overflow-wrap: anywhere; }
    .session-detail b { white-space: nowrap; text-align: right; }
    .hint, .help { font-size: .78em; color: var(--secondary-text-color); margin-top: 8px; }
  `;

  /* ------------------------------------------------------------------ */
  /* the card                                                            */
  /* ------------------------------------------------------------------ */

  class DaikinDailySummaryCard extends HTMLElement {
    static getConfigElement() { return document.createElement(EDITOR_TAG); }

    static getStubConfig() { return { default_tab: "today", window: 7 }; }

    setConfig(config) {
      if (!config || typeof config !== "object") throw new Error("Invalid configuration");
      if (config.default_tab && !TABS.includes(config.default_tab)) {
        throw new Error("default_tab must be one of: " + TABS.join(", "));
      }
      this._config = Object.assign({}, config);
      const win = Number(config.window);
      this._ui = { tab: config.default_tab || "today", win: WINDOWS.includes(win) ? win : 7, day: null, alert: null, allAlerts: false };
      this._sig = null;
      this._draw();
    }

    set hass(hass) {
      this._hass = hass;
      this._draw(); this._setup?.refreshPermissions?.(); this._diagDraw?.refreshScope();
    }

    get hass() { return this._hass; }

    getCardSize() { return 9; }

    getGridOptions() { return { columns: 12, min_columns: 6, rows: "auto" }; }

    connectedCallback() {
      if (!this._timer) this._timer = setInterval(() => { this._sig = null; this._draw(); }, 60000);
      if (!this._ro && typeof ResizeObserver === "function") {
        this._ro = new ResizeObserver(() => { if (this._chartWidth() !== this._w) { this._sig = null; this._draw(); } });
        this._ro.observe(this);
      }
    }

    disconnectedCallback() {
      if (this._timer) { clearInterval(this._timer); this._timer = null; }
      if (this._ro) { this._ro.disconnect(); this._ro = null; }
    }

    _chartWidth() {
      const w = this.getBoundingClientRect ? this.getBoundingClientRect().width : 0;
      return w > 0 ? Math.round((w - 24) / 20) * 20 : 360;
    }

    _signature() {
      const ids = resolveEntities(this._hass, this._config);
      const parts = Object.values(ids).map((id) => {
        const st = id && this._hass.states[id];
        return st ? id + "@" + (st.last_updated || st.last_changed || st.state) : "-";
      });
      return parts.join("|") + "#" + (dcmDiagEntry(this._hass, ids) || "") + "#" + (this._hass.connected === false) + "#" + JSON.stringify(this._ui) + "#" + ((this._hass.locale && this._hass.locale.language) || this._hass.language || "");
    }

    _draw() {
      if (!this._config || !this._hass) return;
      const sig = this._signature();
      if (sig === this._sig) return;
      this._sig = sig;
      if (!this.shadowRoot) {
        this.attachShadow({ mode: "open" });
        this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div id="root"></div></ha-card>`;
        const diagBox = document.createElement("div");
        diagBox.hidden = true; // Settings owns the export controls, including during lazy setup.
        this.shadowRoot.querySelector("ha-card").appendChild(diagBox);
        this._diagDraw = dcmDiag(this, diagBox, () => this._diagInfo || { lang: "en", ids: {} });
        this._diagBox = diagBox;
        /* #588: the Setup tab (dcm-setup.js) mounts on the next redraw once loaded */
        if (window.addEventListener) window.addEventListener("dcm-setup-ready", () => { this._sig = null; this._draw(); }, { once: true });
        this.shadowRoot.addEventListener("click", (ev) => this._onClick(ev));
        this.shadowRoot.addEventListener("keydown", (ev) => {
          if (this._onTabKey(ev)) return;
          if ((ev.key === "Enter" || ev.key === " ") && ev.target && ev.target.getAttribute && ev.target.getAttribute("role") === "button") {
            ev.preventDefault(); this._onClick(ev);
          }
        });
      }
      this._w = this._chartWidth();
      setChartWidth(this._w);
      const m = buildModel(this._hass, this._config, Date.now());
      const root = this.shadowRoot.getElementById("root");
    root.setAttribute("lang", m.lang);
    const openHybrid = new Set(Array.from(root.querySelectorAll("details[data-hybrid-session][open]"), (el) => el.dataset.hybridSession));
    dcmPatch(root, render(m, this._config, { ...this._ui, openHybrid }));
    this._diagInfo = { lang: m.lang, ids: resolveEntities(this._hass, this._config) };
    this._diagDraw();
    if (!this._setup && window.DcmSetup) {
      this._setup = window.DcmSetup.mount(this, { card: "daily_summary", version: CARD_VERSION, host: this.shadowRoot.querySelector("ha-card"),
        root, diagBox: this._diagBox, headerSettings: true, info: () => this._diagInfo, entry: dcmDiagEntry });
    }
    if (this._setup) this._setup.draw();
    }

    _onTabKey(ev) {
      const current = ev.target;
      const list = current?.closest?.('[role="tablist"]');
      if (!list || current.getAttribute("role") !== "tab"
          || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key)
          || ev.altKey || ev.ctrlKey || ev.metaKey) return false;
      const tabs = Array.from(list.querySelectorAll('[role="tab"]'));
      const i = tabs.indexOf(current);
      if (i < 0) return false;
      const next = ev.key === "Home" ? 0 : ev.key === "End" ? tabs.length - 1
        : (i + (ev.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      ev.preventDefault();
      const tab = tabs[next].dataset.tab;
      if (tab !== current.dataset.tab) {
        this._ui.tab = tab;
        this._ui.day = null;
        this._draw();
        this.shadowRoot.getElementById("ds-tab-" + tab)?.focus();
      }
      return true;
    }

    _onClick(ev) {
      const path = ev.composedPath ? ev.composedPath() : [ev.target];
      for (const el of path) {
        if (!el || !el.getAttribute) continue;
        const act = el.getAttribute("data-act");
        const day = el.getAttribute("data-day");
        if (act === "setup") { this._setup?.toggle?.(); return; }
        if (act === "tab") { this._ui.tab = el.getAttribute("data-tab"); this._ui.day = null; return this._draw(); }
        if (act === "win") { this._ui.win = Number(el.getAttribute("data-win")); this._ui.day = null; return this._draw(); }
        if (act === "close") { this._ui.day = null; return this._draw(); }
        if (act === "more") { this._ui.allAlerts = !this._ui.allAlerts; return this._draw(); }
        if (act === "alert") {
          const i = Number(el.getAttribute("data-i"));
          this._ui.alert = this._ui.alert === i ? null : i; return this._draw();
        }
        if (day) {
          if (el.classList && el.classList.contains("bw")) { this._ui.tab = "quality"; this._ui.day = day; return this._draw(); }
          this._ui.day = this._ui.day === day ? null : day; return this._draw();
        }
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* visual editor                                                       */
  /* ------------------------------------------------------------------ */

  const EDITOR_LABELS = {
    device_id: "Heat pump (when you have several)", title: "Title",
    default_tab: "Tab shown first", window: "Days shown", tabs: "Tabs",
    language: "Language", show_help: "Show explanations",
  };

  class DaikinDailySummaryCardEditor extends HTMLElement {
    setConfig(config) { this._config = Object.assign({}, config); this._render(); }

    set hass(hass) { this._hass = hass; this._render(); }

    _schema() {
      const lang = window.DcmSetup?.editorLanguage?.(this) || "en";
      const opt = (v, l) => ({ value: v, label: window.DcmSetup?.editorOption?.(lang, l) || l });
      return [
        { name: "device_id", selector: { device: { integration: DOMAIN } } },
        { name: "title", selector: { text: {} } },
        { name: "default_tab", selector: { select: { mode: "dropdown", options: TABS.map((k) => opt(k, (I18N[lang] || I18N.en)["tab_" + k])) } } },
        { name: "window", selector: { select: { mode: "dropdown", options: WINDOWS.map((w) => opt(String(w), w + (lang === "pl" ? " dni" : lang === "de" ? " Tage" : " days"))) } } },
        { name: "tabs", selector: { select: { multiple: true, options: TABS.map((k) => opt(k, (I18N[lang] || I18N.en)["tab_" + k])) } } },
        { name: "language", selector: { select: { mode: "dropdown", options: [opt("", "Auto (Home Assistant)"), opt("en", "English"), opt("nl", "Nederlands"), opt("fr", "Français"), opt("it", "Italiano"), opt("de", "Deutsch"), opt("pl", "Polski")] } } },
        { name: "show_help", selector: { boolean: {} } },
      ];
    }

    _render() {
      if (!this._config || !this._hass) return;
      if (!this._form) {
        this._form = document.createElement("ha-form");
        this._form.computeLabel = (s) => window.DcmSetup?.editorLabel?.(window.DcmSetup.editorLanguage(this), s.name) || EDITOR_LABELS[s.name] || s.name;
        this._form.addEventListener("value-changed", (ev) => {
          const cfg = Object.assign({}, ev.detail.value);
          if (cfg.window !== undefined && cfg.window !== "") cfg.window = Number(cfg.window);
          for (const k of Object.keys(cfg)) if (cfg[k] === "" || cfg[k] === undefined) delete cfg[k];
          if (Array.isArray(cfg.tabs) && !cfg.tabs.length) delete cfg.tabs;
          this._config = cfg;
          this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: cfg }, bubbles: true, composed: true }));
        });
        this.appendChild(this._form);
      }
      this._form.hass = this._hass;
      this._form.schema = this._schema();
      const data = Object.assign({ show_help: true }, this._config);
      if (data.window !== undefined) data.window = String(data.window);
      this._form.data = data;
    }
  }

  if (!customElements.get(TAG)) customElements.define(TAG, DaikinDailySummaryCard);
  if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, DaikinDailySummaryCardEditor);

  window.customCards = window.customCards || [];
  if (!window.customCards.some((c) => c.type === TAG)) {
    window.customCards.push({
      type: TAG,
      name: "Daikin Cycle ML · Daily summary",
      description: "Today's run and alerts, quality, cycles, runtime and events per day (no extra cards needed).",
      preview: true,
      documentationURL: "https://github.com/elRadix/daikin_cycle_ml/tree/main/dashboard/cards/daikin-daily-summary-card",
    });
  }

  /* pure helpers for tests and other cards */
  window.DaikinDailySummaryCard = {
    version: CARD_VERSION, SUFFIX, TABS, I18N,
    resolveEntities, buildDays, periodStats, buildModel, render, pickLang, alertTitle, alertBody, alertOriginal, esc, setChartWidth,
  };

  if (!window.__dcmSummaryCardLogged) {
    window.__dcmSummaryCardLogged = true;
    console.info(`%c DAIKIN-DAILY-SUMMARY-CARD %c ${CARD_VERSION} `,
      "color:#fff;background:#0097E0;font-weight:700", "color:#0097E0;background:#fff;font-weight:700");
  }
})();
