/* Planner inputs and learning evidence: presentation only, never control authorization. */
(() => {
  "use strict";
  const P = window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {};
  const COPY = {
    en: ["Planner health check", "Data for planning, not permission to control your heat pump.",
      "Weather forecast", "Import tariff", "Solar forecast", "Room temperature", "Room target", "Heat-loss model", "Heat storage",
      "Available", "Incomplete", "Missing", "Outdated", "Learning", "Saved forecast", "Not configured", "Waiting for data",
      "Heating plan", "Price-based planning", "Optional: solar optimization", "Source not confirmed",
      "Verified forecast slots: {n} of {total}", "Last forecast update: {time}", "Last HA report: {time}", "Fixed tariff", "Home profile", "Configured target",
      "Qualifying nights: {n} / {total}", "Qualifying night count not reported", "Do not switch off the heat pump to train the model.",
      "Check the weather entity in Planner Settings.", "Check the import tariff and currency in Planner Settings.",
      "Check the solar forecast in Home Assistant → Settings → Dashboards → Energy.",
      "Choose the room temperature sensor in Planner Settings.", "Check the desired room temperature in DCM Configure.",
      "Check room history and the building profile in DCM Configure.", "Learning needs normal operation and usable room history.",
      "Source settings", "Home Assistant → Settings → Devices & services → Daikin Cycle ML → Configure",
      "Last plan snapshot: {time}", "No plan snapshot yet. Source health is not yet known.", "Check the integration and its data sources.",
      "Current tariff known; hourly coverage not proven", "Room history unavailable", "Available checks: {ok} · Need attention: {attention} · Saved forecasts: {cached}", "Temperature or unit is not independently verified.", "Source reading does not match the latest plan snapshot.", "Not recently confirmed", "No recent report. An unchanged value may not be sent again; this does not prove a sensor fault or a fresh measurement.", "Local setting: no periodic report required.", "Waiting for a new report: {n}"],
    nl: ["Planner-gezondheidscheck", "Gegevens voor planning, geen toestemming om de warmtepomp te sturen.",
      "Weersverwachting", "Afnametarief", "Zonneprognose", "Kamertemperatuur", "Gewenste kamertemperatuur", "Warmteverliesmodel", "Warmteopslag",
      "Beschikbaar", "Onvolledig", "Ontbreekt", "Verouderd", "Leert nog", "Opgeslagen prognose", "Niet ingesteld", "Wacht op gegevens",
      "Verwarmingsplan", "Prijsafhankelijke planning", "Optioneel: zonne-optimalisatie", "Bron niet bevestigd",
      "Gecontroleerde prognosevakken: {n} van {total}", "Laatste prognose-update: {time}", "Laatste HA-rapportage: {time}", "Vast tarief", "Woningprofiel", "Ingesteld setpoint",
      "Geschikte nachten: {n} / {total}", "Aantal geschikte nachten niet gerapporteerd", "Zet de warmtepomp niet uit om het model te trainen.",
      "Controleer de weerentiteit in de Planner-instellingen.", "Controleer het afnametarief en de valuta in de Planner-instellingen.",
      "Controleer de zonneprognose via Home Assistant → Instellingen → Dashboards → Energie.",
      "Kies de kamersensor in de Planner-instellingen.", "Controleer de gewenste kamertemperatuur bij DCM Configureren.",
      "Controleer de kamergeschiedenis en het woningprofiel bij DCM Configureren.", "Het model leert bij normaal gebruik en bruikbare kamergeschiedenis.",
      "Broninstellingen", "Home Assistant → Instellingen → Apparaten & diensten → Daikin Cycle ML → Configureren",
      "Laatste planmoment: {time}", "Nog geen planmoment. De toestand van de bronnen is nog onbekend.", "Controleer de integratie en gegevensbronnen.",
      "Huidig tarief bekend; uurdekking niet bewezen", "Kamergeschiedenis ontbreekt", "Beschikbare controles: {ok} · Aandacht nodig: {attention} · Opgeslagen prognoses: {cached}", "Temperatuur of eenheid is niet onafhankelijk bevestigd.", "Bronmeting komt niet overeen met het laatste planmoment.", "Niet recent bevestigd", "Geen recente rapportage. Een ongewijzigde waarde wordt mogelijk niet opnieuw verzonden; dit bewijst geen sensorstoring of verse meting.", "Lokale instelling: geen periodieke rapportage nodig.", "Wachten op nieuwe rapportage: {n}"],
    fr: ["Bilan de santé du planificateur", "Données de planification, pas une autorisation de piloter la pompe à chaleur.",
      "Prévisions météo", "Tarif d’achat", "Prévisions solaires", "Température intérieure", "Consigne intérieure", "Modèle de déperditions", "Stockage thermique",
      "Disponible", "Incomplet", "Manquant", "Périmé", "En apprentissage", "Prévision enregistrée", "Non configuré", "En attente de données",
      "Plan de chauffage", "Planification tarifaire", "Facultatif : optimisation solaire", "Source non confirmée",
      "Créneaux de prévision vérifiés : {n} sur {total}", "Dernière mise à jour : {time}", "Dernier rapport HA : {time}", "Tarif fixe", "Profil du logement", "Consigne configurée",
      "Nuits admissibles : {n} / {total}", "Nombre de nuits admissibles non fourni", "N’arrêtez pas la pompe à chaleur pour entraîner le modèle.",
      "Vérifiez l’entité météo dans les réglages du planificateur.", "Vérifiez le tarif d’achat et la devise dans les réglages du planificateur.",
      "Vérifiez les prévisions solaires dans Home Assistant → Paramètres → Tableaux de bord → Énergie.",
      "Choisissez la sonde intérieure dans les réglages du planificateur.", "Vérifiez la température souhaitée dans la configuration DCM.",
      "Vérifiez l’historique intérieur et le profil du logement dans la configuration DCM.", "L’apprentissage nécessite un usage normal et un historique intérieur exploitable.",
      "Réglages des sources", "Home Assistant → Paramètres → Appareils et services → Daikin Cycle ML → Configurer",
      "Dernier instantané du plan : {time}", "Aucun instantané du plan. L’état des sources reste inconnu.", "Vérifiez l’intégration et ses sources de données.",
      "Tarif actuel connu ; couverture horaire non prouvée", "Historique intérieur indisponible", "Contrôles disponibles : {ok} · À vérifier : {attention} · Prévisions enregistrées : {cached}", "La température ou son unité n’est pas vérifiée indépendamment.", "La mesure ne correspond pas au dernier instantané du plan.", "Non confirmé récemment", "Aucun rapport récent. Une valeur inchangée peut ne pas être renvoyée ; cela ne prouve ni une panne de sonde ni une mesure récente.", "Réglage local : aucun rapport périodique nécessaire.", "En attente d’un nouveau rapport : {n}"],
    de: ["Planer-Gesundheitscheck", "Daten für die Planung, keine Freigabe zur Steuerung der Wärmepumpe.",
      "Wettervorhersage", "Bezugspreis", "Solarprognose", "Raumtemperatur", "Raumsollwert", "Wärmeverlustmodell", "Wärmespeicher",
      "Verfügbar", "Unvollständig", "Fehlt", "Veraltet", "Lernt noch", "Gespeicherte Prognose", "Nicht eingerichtet", "Wartet auf Daten",
      "Heizplan", "Preisabhängige Planung", "Optional: Solaroptimierung", "Quelle nicht bestätigt",
      "Geprüfte Prognoseintervalle: {n} von {total}", "Letzte Prognoseaktualisierung: {time}", "Letzte HA-Meldung: {time}", "Festtarif", "Wohnungsprofil", "Eingestellter Sollwert",
      "Geeignete Nächte: {n} / {total}", "Anzahl geeigneter Nächte nicht gemeldet", "Schalte die Wärmepumpe zum Lernen des Modells nicht aus.",
      "Prüfe die Wetterentität in den Planer-Einstellungen.", "Prüfe Bezugspreis und Währung in den Planer-Einstellungen.",
      "Prüfe die Solarprognose unter Home Assistant → Einstellungen → Dashboards → Energie.",
      "Wähle den Raumsensor in den Planer-Einstellungen.", "Prüfe den gewünschten Raumsollwert in der DCM-Konfiguration.",
      "Prüfe Raumverlauf und Gebäudedaten in der DCM-Konfiguration.", "Das Lernen braucht normalen Betrieb und einen nutzbaren Raumverlauf.",
      "Quelleneinstellungen", "Home Assistant → Einstellungen → Geräte & Dienste → Daikin Cycle ML → Konfigurieren",
      "Letzter Planstand: {time}", "Noch kein Planstand. Der Zustand der Quellen ist unbekannt.", "Prüfe die Integration und ihre Datenquellen.",
      "Aktueller Tarif bekannt; Stundenabdeckung nicht belegt", "Raumverlauf fehlt", "Verfügbare Prüfungen: {ok} · Prüfen: {attention} · Gespeicherte Prognosen: {cached}", "Temperatur oder Einheit ist nicht unabhängig bestätigt.", "Quellmessung stimmt nicht mit dem letzten Planstand überein.", "Nicht kürzlich bestätigt", "Keine neue Meldung. Ein unveränderter Wert wird möglicherweise nicht erneut gesendet; das beweist weder einen Sensorfehler noch eine frische Messung.", "Lokaler Sollwert: keine periodische Meldung nötig.", "Warte auf neue Meldung: {n}"],
    it: ["Controllo salute del Planner", "Dati per la pianificazione, non un’autorizzazione a controllare la pompa di calore.",
      "Previsioni meteo", "Tariffa di acquisto", "Previsioni solari", "Temperatura ambiente", "Temperatura desiderata", "Modello dispersioni", "Accumulo termico",
      "Disponibile", "Incompleto", "Mancante", "Obsoleto", "In apprendimento", "Previsione salvata", "Non configurato", "In attesa di dati",
      "Piano di riscaldamento", "Pianificazione tariffaria", "Facoltativo: ottimizzazione solare", "Fonte non confermata",
      "Intervalli verificati: {n} su {total}", "Ultimo aggiornamento: {time}", "Ultimo rapporto HA: {time}", "Tariffa fissa", "Profilo abitazione", "Setpoint configurato",
      "Notti idonee: {n} / {total}", "Numero di notti idonee non riportato", "Non spegnere la pompa di calore per addestrare il modello.",
      "Verifica l’entità meteo nelle impostazioni del Planner.", "Verifica tariffa e valuta nelle impostazioni del Planner.",
      "Verifica le previsioni solari in Home Assistant → Impostazioni → Dashboard → Energia.",
      "Scegli il sensore ambiente nelle impostazioni del Planner.", "Verifica la temperatura desiderata nella configurazione DCM.",
      "Verifica lo storico ambiente e il profilo abitazione nella configurazione DCM.", "L’apprendimento richiede un funzionamento normale e uno storico ambiente utilizzabile.",
      "Impostazioni delle fonti", "Home Assistant → Impostazioni → Dispositivi e servizi → Daikin Cycle ML → Configura",
      "Ultimo piano: {time}", "Nessun piano ancora disponibile. Lo stato delle fonti è sconosciuto.", "Verifica l’integrazione e le sue fonti di dati.",
      "Tariffa corrente nota; copertura oraria non dimostrata", "Storico ambiente non disponibile", "Controlli disponibili: {ok} · Da verificare: {attention} · Previsioni salvate: {cached}", "Temperatura o unità non verificata in modo indipendente.", "La lettura non corrisponde all’ultimo piano.", "Non confermato di recente", "Nessun rapporto recente. Un valore invariato potrebbe non essere trasmesso nuovamente; ciò non prova un guasto né una misura recente.", "Impostazione locale: nessun rapporto periodico necessario.", "In attesa di un nuovo rapporto: {n}"],
    pl: ["Kontrola stanu planera", "Dane do planowania, nie zgoda na sterowanie pompą ciepła.",
      "Prognoza pogody", "Cena zakupu prądu", "Prognoza słoneczna", "Temperatura pomieszczenia", "Temperatura zadana", "Model strat ciepła", "Pojemność cieplna",
      "Dostępne", "Niepełne", "Brak", "Nieaktualne", "Uczenie", "Zapisana prognoza", "Nieskonfigurowane", "Oczekiwanie na dane",
      "Plan ogrzewania", "Planowanie według cen", "Opcjonalnie: optymalizacja PV", "Źródło niepotwierdzone",
      "Zweryfikowane przedziały: {n} z {total}", "Ostatnia aktualizacja: {time}", "Ostatni raport HA: {time}", "Stała taryfa", "Profil domu", "Skonfigurowana nastawa",
      "Odpowiednie noce: {n} / {total}", "Nie podano liczby odpowiednich nocy", "Nie wyłączaj pompy ciepła w celu uczenia modelu.",
      "Sprawdź encję pogody w ustawieniach planera.", "Sprawdź taryfę zakupu i walutę w ustawieniach planera.",
      "Sprawdź prognozę PV w Home Assistant → Ustawienia → Panele → Energia.",
      "Wybierz czujnik pomieszczenia w ustawieniach planera.", "Sprawdź temperaturę zadaną w konfiguracji DCM.",
      "Sprawdź historię pomieszczenia i profil domu w konfiguracji DCM.", "Uczenie wymaga normalnej pracy i odpowiedniej historii pomieszczenia.",
      "Ustawienia źródeł", "Home Assistant → Ustawienia → Urządzenia i usługi → Daikin Cycle ML → Konfiguruj",
      "Ostatni stan planu: {time}", "Brak stanu planu. Stan źródeł jest jeszcze nieznany.", "Sprawdź integrację i jej źródła danych.",
      "Aktualna taryfa znana; brak potwierdzenia godzinowego", "Historia pomieszczenia niedostępna", "Dostępne kontrole: {ok} · Do sprawdzenia: {attention} · Zapisane prognozy: {cached}", "Temperatura lub jednostka niepotwierdzona niezależnie.", "Odczyt nie odpowiada ostatniemu stanowi planu.", "Brak niedawnego potwierdzenia", "Brak nowego raportu. Niezmieniona wartość może nie zostać wysłana ponownie; nie dowodzi to awarii ani świeżego pomiaru.", "Ustawienie lokalne: raport okresowy nie jest wymagany.", "Oczekiwanie na nowy raport: {n}"],
  };
  const labels = ["title", "scope", "weather", "price", "pv", "room", "target", "heat_loss", "storage",
    "available", "partial", "missing", "stale", "learning", "cached", "optional", "unknown",
    "heating", "tariff", "solar", "source_unknown", "coverage", "updated", "reported", "fixed", "profile", "configured",
    "nights", "nights_unknown", "no_stop", "weather_help", "price_help", "pv_help", "room_help", "target_help", "heat_loss_help", "storage_help",
    "settings", "configure", "snapshot", "no_snapshot", "check", "current_only", "history_missing", "summary", "invalid_temperature", "snapshot_mismatch", "unconfirmed", "unconfirmed_help", "local_setting", "unconfirmed_count"];
  const TEXT = Object.fromEntries(Object.entries(COPY).map(([lang, vals]) => [lang, Object.fromEntries(labels.map((label, i) => [label, vals[i]]))]));
  const finite = v => typeof v === "number" && Number.isFinite(v);
  const object = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
  const entity = v => typeof v === "string" && /^[a-z0-9_]+\.[a-z0-9_]+$/.test(v) ? v : null;
  const stamp = (value, now) => finite(value) && value > 0 && value <= now && value < 8640000000000 ? value : null;

  function model(m) {
    const a = object(m.planAttributes), source = object(a.planner_health);
    const now = m.waterClock, ts = stamp(a.ts, now), fresh = object(a.input_freshness);
    const hours = (a.end - a.start) / 3600;
    const hasPlan = ts !== null && finite(a.start) && finite(a.end) && Number.isSafeInteger(hours) && hours > 0 && hours <= 26;
    const stale = hasPlan && (m.hass?.connected === false || now - ts >= 3600 || now >= a.end || m.today?.stale === true);
    // Only canonical complete slots within the validated current/future timeline.
    // Reject duplicate and off-grid rows, old cached horizons and measured weather.
    const slots = new Set(hasPlan ? Array.from({length:hours}, (_, i) => a.start + i * 3600).filter(t => t + 3600 > now) : []);
    const expected = hasPlan ? slots.size : null;
    const count = (rows, predicate, through) => {
      const seen = new Set(), duplicate = new Set(), qualified = new Set();
      for (const r of Array.isArray(rows) ? rows : []) {
        if (!slots.has(r?.ts)) continue;
        if (seen.has(r.ts)) duplicate.add(r.ts);
        seen.add(r.ts);
        if (predicate(r) && (through === null || r.ts + 3600 <= through)) qualified.add(r.ts);
      }
      return [...qualified].filter(t => !duplicate.has(t)).length;
    };
    const coverage = (kind, rows, predicate, selected, report = null) => {
      const rec = object(fresh[kind]);
      const updated = stamp(rec.updated_ts, now), through = stamp(rec.covered_until_ts, 8640000000000);
      const cache = ["cached", "partial"].includes(rec.status);
      const expired = through !== null && through <= now && ["fresh", "cached", "partial"].includes(rec.status);
      let known = hasPlan ? count(rows, predicate, rec.status === "cached" ? through : null) : null;
      let status = "unknown";
      if (hasPlan) {
        if (stale || expired || rec.status === "stale") { status = "stale"; known = null; }
        else if (rec.status === "unavailable") { status = "missing"; known = null; }
        else if (known === 0) status = "missing";
        else if (cache && through === null) { status = "partial"; if (rec.status === "cached") known = null; }
        else if (known < expected || rec.status === "partial" || (through !== null && through < a.end)) status = "partial";
        else if (rec.status === "cached") status = "cached";
        else status = "available";
      }
      return { kind, status, selected, count: known, expected, updated, report: stamp(report, now),
        expires: !stale && through !== null && through > now ? through : null };
    };
    const ws = object(source.weather), ps = object(source.price), pv = object(source.pv);
    const rs = object(source.room), target = object(source.target), learning = object(source.learning);
    const weather = coverage("weather", a.t_out, r => r.src === "forecast" && finite(r.v), entity(ws.entity));
    const price = coverage("price", a.price, r => finite(r.v), entity(ps.entity), ps.reported_ts);
    price.fixed = ps.kind === "fixed";
    if (price.status === "missing" && finite(a.rolling?.price_now)
      && finite(m.today?.scalarExpiry) && now < m.today.scalarExpiry) {
      price.status = "partial"; price.currentOnly = true;
    }
    const solar = coverage("pv", a.solar, r => finite(r.kw) && r.kw >= 0,
      Array.isArray(pv.providers) ? pv.providers.filter(v => typeof v === "string" && /^[a-z0-9_]{1,100}$/.test(v)).slice(0, 8).join(", ") || null : null);
    if (pv.configured === false) { solar.status = "optional"; solar.count = null; solar.expires = null; }
    const observed = (kind, rec) => {
      const selected = entity(rec.entity), report = stamp(rec.reported_ts, now);
      const expires = stamp(rec.expires_ts, 8640000000000);
      const staticTarget = kind === "target" && !!selected?.startsWith("input_number.") && rec.static === true;
      const states = m.hass?.states, live = selected && states?.[selected];
      let reason = rec.reason;
      let status = !hasPlan ? "unknown" : stale ? "stale"
        : ["available", "partial", "missing", "stale", "unknown", "unconfirmed"].includes(rec.status) ? rec.status : "unknown";
      // HA's card hass.states is the current full visible state map, not an
      // event delta. A disappeared selected state is missing, even before a
      // new plan. In standalone models without HA, retain the snapshot only.
      let liveValue = null;
      if (hasPlan && !stale && selected && states) {
        if (!live || m.hass?.entities?.[selected]?.disabled_by || ["unavailable", "unknown"].includes(live.state)) {
          status = "missing"; reason = null;
        } else {
          const attrs = live.attributes || {}, climate = kind === "target" && selected.startsWith("climate.");
          const unit = climate ? (attrs.temperature_unit === undefined ? m.hass.config?.unit_system?.temperature : attrs.temperature_unit) : attrs.unit_of_measurement;
          const raw = climate ? attrs.temperature : live.state;
          const numeric = typeof raw === "number" ? raw : typeof raw === "string" && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(raw.trim()) ? Number(raw) : NaN;
          const c = unit === "°C" ? numeric : unit === "°F" ? (numeric - 32) * 5 / 9 : unit === "K" ? numeric - 273.15 : NaN;
          if (attrs.restored === true || !finite(c) || c < 5 || c > 35) {
            status = "missing"; reason = "invalid_temperature";
          } else liveValue = c;
        }
      }
      // A local setting need not get a new report until it is changed. Its
      // unchanged value must still match the saved plan. A live measurement
      // changing normally is not a mismatch with a past plan snapshot.
      if (status === "available" && staticTarget) {
        if (report === null || !finite(rec.static_value_c) || rec.static_value_c < 5 || rec.static_value_c > 35) status = "unknown";
        else if (typeof m.hass?.entities?.[selected]?.platform === "string" && m.hass.entities[selected].platform !== "input_number") {
          status = "partial"; reason = "snapshot_mismatch";
        } else if (liveValue !== null && Math.abs(liveValue - rec.static_value_c) > 1e-6) {
          status = "partial"; reason = "snapshot_mismatch";
        }
      } else if (status === "available" && (selected || kind === "room")) {
        if (report === null || expires === null || expires <= report) status = "unknown";
        else if (now >= expires) status = "unconfirmed";
      }
      if (status === "unconfirmed" && (report === null || !selected)) status = "unknown";
      return { kind, status, selected, report, static: staticTarget,
        expires: status === "available" && selected && !staticTarget ? expires : null, reason };
    };
    const room = observed("room", rs);
    const goal = observed("target", target);
    if (!goal.selected && target.origin === "profile") goal.profile = true;
    else if (!goal.selected && target.origin === "entity") goal.configured = true;
    if (goal.status === "missing" && !goal.selected) goal.selected = entity(target.configured_entity);
    const learned = (kind, ready) => ({kind, status: !hasPlan ? "unknown" : stale ? "stale"
      : ready === true ? "available" : ready === false ? "learning" : "unknown"});
    const heatLoss = learned("heat_loss", learning.heat_loss_ready);
    const storage = learned("storage", learning.capacity_ready);
    storage.nights = Number.isSafeInteger(learning.nights) && learning.nights >= 0 ? learning.nights : null;
    storage.required = Number.isSafeInteger(learning.required_nights) && learning.required_nights > 0 ? learning.required_nights : null;
    if (learning.room_history === false && storage.status === "learning") storage.historyMissing = true;
    const rows = [weather, price, solar, room, goal, heatLoss, storage];
    const deadlines = rows.map(r => r.expires).filter(v => finite(v) && v > now);
    if (hasPlan && !stale) deadlines.push(Math.min(a.end, ts + 3600));
    return { ts: hasPlan ? ts : null, rows, nextExpiry: deadlines.length ? Math.min(...deadlines) : null };
  }

  function render(m) {
    const T = TEXT[m.lang] || TEXT.en, M = P.model, esc = M.esc, h = model(m);
    const when = v => {
      const opts = {day:"numeric", month:"short", hour:"2-digit", minute:"2-digit", hourCycle:"h23", timeZoneName:"shortOffset"};
      try { return new Intl.DateTimeFormat(m.lang, {...opts, timeZone:m.hass?.config?.time_zone}).format(v * 1000); }
      catch (_) { return new Intl.DateTimeFormat("en", opts).format(v * 1000); }
    };
    const good = row => ["available", "cached", "optional"].includes(row.status);
    const html = h.rows.map(r => {
      const scope = r.kind === "pv" ? T.solar : r.kind === "price" ? T.tariff : T.heating;
      const lines = [];
      if (r.selected || r.fixed || r.profile || r.configured) lines.push(r.selected || (r.fixed ? T.fixed : r.profile ? T.profile : T.configured));
      else if (["weather","price","pv","room","target"].includes(r.kind) && r.status !== "optional") lines.push(T.source_unknown);
      if (r.count !== null && r.count !== undefined && r.expected > 0) lines.push(M.fill(T.coverage, {n:r.count,total:r.expected}));
      if (r.updated !== null && r.updated !== undefined) lines.push(M.fill(T.updated,{time:when(r.updated)}));
      else if (r.report !== null && r.report !== undefined) lines.push(M.fill(T.reported,{time:when(r.report)}));
      if (r.currentOnly) lines.push(T.current_only);
      if (r.static) lines.push(T.local_setting);
      if (r.status === "unconfirmed") lines.push(T.unconfirmed_help);
      if (["invalid_temperature", "snapshot_mismatch"].includes(r.reason)) lines.push(T[r.reason]);
      if (r.kind === "storage") {
        lines.push(r.nights !== null && r.required !== null ? M.fill(T.nights,{n:r.nights,total:r.required}) : T.nights_unknown);
        if (r.historyMissing) lines.push(T.history_missing);
        if (!good(r)) lines.push(T.no_stop);
      }
      if (r.status !== "unconfirmed" && (!good(r) || r.status === "optional")) lines.push(T[r.kind + "_help"]);
      return `<div class="ph-row" data-health-kind="${r.kind}" data-health-status="${r.status}"><div class="ph-line"><b>${esc(T[r.kind])}</b><span class="ph-state ph-${r.status}">${esc(T[r.status])}</span></div><small>${esc(scope)}</small>${lines.map(text => `<div class="ph-detail">${esc(text)}</div>`).join("")}</div>`;
    }).join("");
    // Count input checks, not observations; PV is optional for the heating plan.
    const required = h.rows.filter(r => r.kind !== "pv");
    const counts = {ok:required.filter(r => r.status === "available").length,
      attention:required.filter(r => !good(r) && r.status !== "unconfirmed").length, cached:required.filter(r => r.status === "cached").length,
      unconfirmed:required.filter(r => r.status === "unconfirmed").length};
    const summary = M.fill(T.summary,counts) + (counts.unconfirmed ? " · " + M.fill(T.unconfirmed_count, {n:counts.unconfirmed}) : "");
    const open = typeof m.healthOpen === "boolean" ? m.healthOpen : h.ts === null || required.some(r => ["missing", "stale"].includes(r.status));
    return `<section class="planner-health" aria-label="${esc(T.title)}" data-planner-health><style>
      .planner-health{margin:0 0 14px;padding:12px;border:1px solid var(--divider-color,#dce7f0);border-radius:12px;min-width:0}
      .ph-summary{cursor:pointer;min-height:44px;overflow-wrap:anywhere;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}.ph-summary strong{font-size:1.04em}.ph-summary>.ph-sub{flex:1 1 190px;margin:0}.ph-sub{display:block}.ph-sub{font-size:.86em;color:var(--secondary-text-color);margin:0 0 8px;overflow-wrap:anywhere}
      .ph-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,210px),1fr));gap:7px;min-width:0}
      .ph-row{padding:9px;border-radius:8px;background:var(--secondary-background-color,rgba(120,140,160,.08));min-width:0;font-size:.88em;overflow-wrap:anywhere}
      .ph-line{display:flex;align-items:flex-start;justify-content:space-between;gap:6px;flex-wrap:wrap}
      .ph-row small,.ph-detail{display:block;color:var(--secondary-text-color);font-size:.79rem;line-height:1.35;margin-top:3px}
      .ph-state{font-size:.78rem;font-weight:600;border:1px solid currentColor;border-radius:6px;padding:1px 5px}
      .ph-available{color:var(--dp-gi,#0a5a1c)}.ph-partial,.ph-stale,.ph-learning,.ph-cached{color:#845000}
      :host(.dp-dark) :is(.ph-partial,.ph-stale,.ph-learning,.ph-cached){color:#f6d183}
      .ph-missing{color:#98251c}:host(.dp-dark) .ph-missing{color:#ffb4ab}.ph-optional,.ph-unknown,.ph-unconfirmed{color:var(--secondary-text-color)}
      .ph-actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;min-width:0}
      .ph-actions button{min-height:44px;max-width:100%;white-space:normal;text-align:left}
      </style><details data-planner-health-disclosure${open ? " open" : ""}><summary class="ph-summary"><strong>${esc(T.title)}</strong><span class="ph-sub">${esc(h.ts === null ? T.no_snapshot : summary)}</span></summary><p class="ph-sub">${esc(T.scope)}</p><p class="ph-sub">${esc(h.ts === null ? T.no_snapshot : M.fill(T.snapshot,{time:when(h.ts)}))}</p>
      <div class="ph-grid">${html}</div><div class="ph-actions">${m.settingsAvailable === true ? `<button class="btn" type="button" data-tab="settings">${esc(T.settings)}</button>` : ""}<span class="ph-sub">${esc(T.configure)}</span></div></details></section>`;
  }
  P.health = { model, render, text:TEXT };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
