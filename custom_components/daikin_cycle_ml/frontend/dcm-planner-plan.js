/* DCM Planner day view: one time axis, with distinct forecasts and actuals. */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const TEXT = {
    en: ["Plan today", "Plan tomorrow", "Today", "Tomorrow", "Hourly weather unavailable", "Outdoor temperature", "PV forecast", "Electricity price", "Heating", "Hot water", "Actions and schedule", "Time", "Action", "Why", "Status", "Next proposal", "Lowest rate", "Expected PV peak", "Forecast", "Measured", "Rain chance", "No action or schedule available", "Earlier proposal", "Daikin schedule", "Proposal", "Forecast source", "Now", "Weather outlook unavailable", "More planning details", "Awaiting approval"],
    pl: ["Plan na dziś", "Plan na jutro", "Dzisiaj", "Jutro", "Godzinowa prognoza pogody niedostępna", "Temperatura zewnętrzna", "Prognoza PV", "Cena prądu", "Ogrzewanie", "Ciepła woda", "Działania i harmonogram", "Godzina", "Działanie", "Dlaczego", "Stan", "Następna propozycja", "Najniższa cena", "Spodziewany szczyt PV", "Prognoza", "Zmierzone", "Szansa na deszcz", "Brak działań lub harmonogramu", "Wcześniejsza propozycja", "Harmonogram Daikin", "Propozycja", "Źródło prognozy", "Teraz", "Prognoza pogody niedostępna", "Więcej szczegółów planowania", "Oczekuje na zgodę"],
    nl: ["Planning vandaag", "Planning morgen", "Vandaag", "Morgen", "Geen uurdata", "Buitentemperatuur", "PV verwacht", "Stroomprijs", "Verwarming", "Warm water", "Acties en schema", "Tijd", "Actie", "Waarom", "Status", "Volgend voorstel", "Laagste tarief", "Zonnepiek verwacht", "Verwacht", "Gemeten", "Regenkans", "Geen acties of schema beschikbaar", "Eerder voorstel", "Daikin-schema", "Voorstel", "Weerbron", "Nu", "Geen dagverwachting beschikbaar", "Meer planningsdetails", "Toestemming nodig"],
    fr: ["Plan du jour", "Plan de demain", "Aujourd’hui", "Demain", "Prévisions horaires indisponibles", "Température extérieure", "PV prévu", "Prix de l’électricité", "Chauffage", "Eau chaude", "Actions et programme", "Heure", "Action", "Pourquoi", "Statut", "Prochaine proposition", "Tarif le plus bas", "Pic PV prévu", "Prévision", "Mesuré", "Risque de pluie", "Aucune action ni programmation disponible", "Proposition antérieure", "Programme Daikin", "Proposition", "Source météo", "Maintenant", "Prévision quotidienne indisponible", "Autres détails de planification", "En attente d’autorisation"],
    it: ["Piano di oggi", "Piano di domani", "Oggi", "Domani", "Previsioni orarie non disponibili", "Temperatura esterna", "FV previsto", "Prezzo dell’elettricità", "Riscaldamento", "Acqua calda", "Azioni e programma", "Ora", "Azione", "Motivo", "Stato", "Prossima proposta", "Tariffa più bassa", "Picco FV previsto", "Previsione", "Misurato", "Probabilità di pioggia", "Nessuna azione o programmazione disponibile", "Proposta precedente", "Programma Daikin", "Proposta", "Fonte meteo", "Ora", "Previsione giornaliera non disponibile", "Altri dettagli del piano", "In attesa di autorizzazione"],
    de: ["Plan für heute", "Plan für morgen", "Heute", "Morgen", "Stündliche Vorhersage nicht verfügbar", "Außentemperatur", "Erwarteter PV-Ertrag", "Strompreis", "Heizung", "Warmwasser", "Aktionen und Zeitplan", "Uhrzeit", "Aktion", "Grund", "Status", "Nächster Vorschlag", "Niedrigster Tarif", "Erwartete PV-Spitze", "Vorhersage", "Gemessen", "Regenwahrscheinlichkeit", "Keine Aktion oder Planung verfügbar", "Früherer Vorschlag", "Daikin-Zeitplan", "Vorschlag", "Wetterquelle", "Jetzt", "Tagesvorhersage nicht verfügbar", "Weitere Plandetails", "Wartet auf Freigabe"],
  };
  const MM = ["sunny", "clear-night", "partlycloudy", "cloudy", "rainy", "pouring", "snowy", "fog", "windy", "lightning", "hail", "exceptional", "lightning-rainy", "snowy-rainy", "windy-variant"];
  const CONDITION = {
    en: ["Sunny", "Clear", "Partly cloudy", "Cloudy", "Rain", "Heavy rain", "Snow", "Fog", "Windy", "Thunder", "Hail", "Severe weather", "Thunder and rain", "Snow and rain", "Windy and cloudy"],
    pl: ["Słonecznie", "Bezchmurnie", "Częściowe zachmurzenie", "Pochmurno", "Deszcz", "Ulewny deszcz", "Śnieg", "Mgła", "Wietrznie", "Burza", "Grad", "Groźna pogoda", "Burza z deszczem", "Śnieg z deszczem", "Wietrznie i pochmurno"],
    nl: ["Zonnig", "Helder", "Halfbewolkt", "Bewolkt", "Regen", "Zware regen", "Sneeuw", "Mist", "Wind", "Onweer", "Hagel", "Extreem weer", "Onweer en regen", "Sneeuw en regen", "Wind en bewolking"],
    fr: ["Ensoleillé", "Dégagé", "Partiellement nuageux", "Nuageux", "Pluie", "Forte pluie", "Neige", "Brouillard", "Vent", "Orage", "Grêle", "Temps violent", "Orage et pluie", "Neige et pluie", "Vent et nuages"],
    it: ["Soleggiato", "Sereno", "Parzialmente nuvoloso", "Nuvoloso", "Pioggia", "Pioggia intensa", "Neve", "Nebbia", "Ventoso", "Temporale", "Grandine", "Meteo estremo", "Temporale e pioggia", "Neve e pioggia", "Vento e nuvole"],
    de: ["Sonnig", "Klar", "Teilweise bewölkt", "Bewölkt", "Regen", "Starkregen", "Schnee", "Nebel", "Windig", "Gewitter", "Hagel", "Extremwetter", "Gewitter mit Regen", "Schneeregen", "Wind und Wolken"],
  };
  const KIND = { preheat: "#68add8", coast: "#edae60", solar_boost: "#49a581", dhw_reheat: "#80bad5", scheduled: "#a589d8" };
  const fmt = (v, d, m) => P.model.fmt(v, d, m.lang);
  const number = (v) => typeof v === "number" && Number.isFinite(v) ? v : null;
  const temp = (v, u) => v === null || !["°C", "°F"].includes(u) ? null : u === "°F" ? (v - 32) * 5 / 9 : v;
  const COPY = Object.fromEntries(Object.entries(TEXT).map(([lang, rows]) => [lang,
    Object.fromEntries(["titleToday", "titleTomorrow", "today", "tomorrow", "noHourly", "outside", "pv", "price", "heating", "hotWater",
      "actions", "time", "action", "why", "status", "next", "lowPrice", "pvPeak", "forecast", "measured",
      "rain", "noActions", "earlier", "schedule", "proposal", "weatherSource", "now", "noDaily", "more", "ask"].map((key, index) => [key, rows[index]]))]));
  const value = (m, key) => (COPY[m.lang] || COPY.en)[key];
  const ROLLING_COPY = {
    en: ["Fixed rate", "Published prices", "Current rate", "Future prices unavailable", "Some hours are missing", "Prices through", "Heating estimate through", "Heating estimate unavailable: no price for the first hour.", "Heating estimate unavailable: not enough verified data for the coming hours."],
    pl: ["Stała cena", "Opublikowane ceny", "Obecna cena", "Przyszłe ceny niedostępne", "Brakuje niektórych godzin", "Ceny do", "Szacunek ogrzewania do", "Szacunek ogrzewania niedostępny: brak ceny dla pierwszej godziny.", "Szacunek ogrzewania niedostępny: za mało zweryfikowanych danych na najbliższe godziny."],
    nl: ["Vast tarief", "Gepubliceerde prijzen", "Huidig tarief", "Toekomstige prijzen niet beschikbaar", "Niet alle uren zijn beschikbaar", "Prijzen tot", "Verwarmingsraming tot", "Geen verwarmingsraming: er is geen prijs voor het eerste uur.", "Geen verwarmingsraming: onvoldoende betrouwbare gegevens voor de komende uren."],
    fr: ["Tarif fixe", "Prix publiés", "Tarif actuel", "Prix futurs indisponibles", "Il manque des heures", "Prix jusqu’à", "Estimation du chauffage jusqu’à", "Estimation du chauffage indisponible : pas de prix pour la première heure.", "Estimation du chauffage indisponible : données fiables insuffisantes pour les prochaines heures."],
    it: ["Tariffa fissa", "Prezzi pubblicati", "Tariffa attuale", "Prezzi futuri non disponibili", "Mancano alcune ore", "Prezzi fino alle", "Stima del riscaldamento fino alle", "Stima del riscaldamento non disponibile: manca il prezzo della prima ora.", "Stima del riscaldamento non disponibile: mancano dati affidabili per le prossime ore."],
    de: ["Festpreis", "Veröffentlichte Preise", "Aktueller Tarif", "Künftige Preise nicht verfügbar", "Für einige Stunden fehlen Preise", "Preise bis", "Heizprognose bis", "Keine Heizprognose: Für die erste Stunde fehlt der Preis.", "Keine Heizprognose: Für die nächsten Stunden fehlen verlässliche Daten."],
  };
  const PARTIAL_COPY = {
    en: "No hourly estimate for the partial interval",
    pl: "Brak szacunku dla niepełnej godziny",
    nl: "Geen uurraming voor het onvolledige uur",
    fr: "Pas d’estimation horaire pour l’intervalle partiel",
    it: "Nessuna stima oraria per l’intervallo parziale",
    de: "Keine Stundenprognose für den Teilzeitraum",
  };
  const conditionName = (m, c) => (CONDITION[m.lang] || CONDITION.en)[MM.indexOf(c)] || "";

  function normalize(rows, unit) {
    const found = new Map(), duplicate = new Set();
    for (const row of Array.isArray(rows) ? rows.slice(0, 256) : []) {
      if (!row || typeof row.datetime !== "string" || !/(?:Z|[+-]\d\d:\d\d)$/i.test(row.datetime)) continue;
      const ts = Date.parse(row.datetime) / 1000;
      if (!Number.isFinite(ts)) continue;
      if (found.has(ts)) { duplicate.add(ts); continue; }
      const rain = number(row.precipitation_probability);
      found.set(ts, { ts, temperature: temp(number(row.temperature), unit), low: temp(number(row.templow), unit),
        condition: MM.includes(row.condition) ? row.condition : null, rain: rain !== null && rain >= 0 && rain <= 100 ? rain : null });
    }
    return [...found.values()].filter((row) => !duplicate.has(row.ts)).sort((a, b) => a.ts - b.ts);
  }

  // Retry an individual failed feed, not the whole provider. Repeated card
  // redraws (including Today/Plan navigation) share one finite retry budget.
  const RETRY_DELAYS = [1000, 4000, 16000];
  const PERMANENT_ERRORS = new Set(["forecast_not_supported", "unauthorized", "invalid_format", "unknown_command"]);

  function release(card) {
    const prior = card._planWeather;
    card._planWeather = null;
    for (const timer of prior?.timers || []) clearTimeout(timer);
    for (const unsub of prior?.unsubs || []) Promise.resolve().then(() => unsub()).catch(() => {});
  }

  function sync(card, m, attrs) {
    const h = card._hass, entity = attrs.weather_entity, state = h?.states?.[entity], connection = h?.connection;
    const valid = card.isConnected && !card.preview && h.connected !== false && m.status === "ok"
      && ["plan", "today"].includes(m.tab) && typeof entity === "string" && /^weather\.[a-z0-9_]+$/.test(entity)
      && state && !["unknown", "unavailable"].includes(state.state) && typeof connection?.subscribeMessage === "function";
    const unit = state?.attributes?.temperature_unit ?? h?.config?.unit_system?.temperature;
    const identity = valid && JSON.stringify([m.ids.plan, entity, h.user?.id, unit, state.attributes?.supported_features]);
    if (!identity || card._planWeather?.identity !== identity || card._planWeather.connection !== connection) release(card);
    if (!identity) return null;
    let current = card._planWeather;
    if (!current) {
      current = card._planWeather = { connection, identity, timers: new Set(), unsubs: [], hourly: [], daily: [] };
      const features = number(state.attributes?.supported_features);
      for (const [type, bit] of [["daily", 1], ["hourly", 2]]) {
        if (features !== null && !(features & bit)) continue;
        const subscribe = (attempt) => {
          if (card._planWeather !== current) return;
          let active = true;
          const handle = (event) => {
            if (!active || card._planWeather !== current) return;
            current[type] = normalize(event?.type === type ? event.forecast : null, unit);
            card._draw(true);
          };
          Promise.resolve().then(() => {
            if (card._planWeather !== current) return null;
            return connection.subscribeMessage(handle, { type: "weather/subscribe_forecast", entity_id: entity, forecast_type: type });
          }).then((unsub) => {
            if (typeof unsub !== "function") return;
            if (card._planWeather !== current) return unsub();
            current.unsubs.push(unsub);
          }).catch((error) => {
            active = false;
            if (card._planWeather !== current || PERMANENT_ERRORS.has(error?.code) || attempt >= RETRY_DELAYS.length) return;
            const timer = setTimeout(() => {
              current.timers.delete(timer);
              subscribe(attempt + 1);
            }, RETRY_DELAYS[attempt]);
            current.timers.add(timer);
          });
        };
        subscribe(0);
      }
    }
    const start = number(attrs.start), end = number(attrs.end), next = number(attrs.outlook?.end);
    if (start === null || end === null || m.waterClock < start || m.waterClock >= end) return null;
    // Daily forecast timestamps are civil-day starts. Accept only values in
    // the local day span, not the UTC date from the provider's string.
    const dailyIn = (from, to) => from === null || to === null ? null : current.daily.find((r) => r.ts >= from && r.ts < to) || null;
    const label = typeof state.attributes?.friendly_name === "string" ? state.attributes.friendly_name : entity;
    return { today: dailyIn(start, end), tomorrow: dailyIn(end, next), hourly: current.hourly, label };
  }

  function prepare(m, attrs, ui) {
    const available = !m.today?.stale && m.waterClock < attrs.end && attrs.outlook?.start === attrs.end && attrs.outlook.end > attrs.end;
    const roll = attrs.rolling;
    m.canRoll = !m.today?.stale && roll?.start === attrs.now && roll?.end - roll?.start === 86400
      && roll?.price?.length === 24 && m.waterClock >= roll.start && m.waterClock - roll.start <= 1800;
    const day = ui?.planDay === "rolling" && m.canRoll ? "rolling" : ui?.planDay === "tomorrow" && available
      ? "tomorrow" : "today";
    m.planForecastDay = day;
    m.defrostLearning = day === "rolling" ? roll?.defrost_learning : attrs.defrost_learning;
    m.defrostReview = day === "rolling" ? roll?.defrost_review : day === "today" ? attrs.defrost_review : null;
    m.defrostOutlook = day === "today" && Array.isArray(attrs.defrost_outlook) ? attrs.defrost_outlook : [];
    m.estimates = day === "today" ? attrs.estimates : null;
    m.planComfort = day === "today" ? attrs.house : null;
    m.planTimeline = day === "tomorrow" ? P.model.timeline(attrs.outlook)
      : { ...m.tl, now: Math.max(m.tl.now ?? m.waterClock, m.waterClock) };
    m.rollingWindows = [];
    m.rollingDisplay = null;
    if (day === "tomorrow" && m.tab === "plan") {
      const outlook = P.model.inputFreshness({pv: attrs.outlook?.input_freshness?.pv}, m.hass, m.lang, m.waterClock);
      m.inputFreshness = [...(m.inputFreshness || []).filter((row) => row.kind !== "pv"), ...outlook];
    }
    if (day === "rolling") {
      m.planTimeline = P.model.timeline(roll);
      if (m.tab === "plan" && roll.input_freshness) {
        m.inputFreshness = P.model.inputFreshness(roll.input_freshness, m.hass, m.lang, m.waterClock);
      }
      const estimateEnd = number(roll.heating_estimate_end);
      m.rollingDisplay = {priceKind: roll.price_kind, current: P.model.currentPrice(attrs, m.waterClock, m.hass.connected !== false)?.value ?? null,
        estimateEnd: estimateEnd !== null && estimateEnd > roll.start && estimateEnd <= roll.end ? estimateEnd : null};
      m.defrostOutlook = roll.defrost_outlook || [];
      m.estimates = roll.estimates;
      m.planComfort = roll.house;
      const planned = (roll.actions || []).map(a => P.model.actionView(a, m.T, m.hhmm, m.cash,
        m.waterClock, m.lang, roll.house?.band_k, roll.price_kind, m.planTimeline.price)).filter(a => a.planned);
      m.rollingWindows = P.views.planModel({...m, planned, tl:m.planTimeline}, roll);
    }
    m.planHours = m.planTimeline.price.map((r) => ({ i: r.i, ts: r.ts, label: m.hhmm(r.ts) }));
    const keptView = !ui?.planDay || ui.planDay === day;
    m.planHour = !keptView || ui?.hour === null || ui?.hour === undefined ? null : m.planHours[ui.hour] || null;
    m.planOutlook = available;
  }

  function scheduleRows(m, rows, current) {
    // Match actual instants to the equipment's HA-local weekly schedule.
    // Sample aligned quarter-hours, not the off-hour rolling bucket boundaries.
    // Checking the resulting wall time skips spring gaps and distinguishes
    // both actual occurrences of a repeated autumn hour.
    let clock;
    try {
      clock = new Intl.DateTimeFormat("en-US", {weekday: "long", hourCycle: "h23",
        hour: "2-digit", minute: "2-digit", timeZone: m.hass.config?.time_zone});
    } catch { return; }
    const local = (ts) => Object.fromEntries(clock.formatToParts(ts * 1000).map(({type, value}) => [type, value]));
    const {start, end} = m.planTimeline;
    for (let t = Math.floor(start / 900) * 900; t < end; t += 900) {
      const wall = local(t), minute = 60 * Number(wall.hour) + Number(wall.minute);
      const entries = current.days?.[wall.weekday.toLowerCase()];
      for (const entry of Array.isArray(entries) ? entries.slice(0, 24) : []) {
        if (!entry || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(entry.time)
            || !(Number.isFinite(entry.action) || (typeof entry.action === "string" && entry.action.trim()))) continue;
        const target = 60 * Number(entry.time.slice(0, 2)) + Number(entry.time.slice(3));
        if (target < minute || target >= minute + 15) continue;
        // The end of a hot-water period is not hot water.
        if (typeof entry.action === "string" && /^(?:turn_)?off$/i.test(entry.action.trim())) continue;
        const ts = t + (target - minute) * 60;
        if (ts < start || ts >= end) continue;
        const check = local(ts);
        if (check.weekday === wall.weekday && check.hour + ":" + check.minute === entry.time) {
          rows.set(ts, {kind: "scheduled", start: ts, end: null});
        }
      }
    }
  }

  function schedules(m) {
    const tl = m.planTimeline, exact = m.waterComfort?.normal;
    const sch = m.water?.data?.schedule, current = sch?.current;
    const valid = current && current.enabled !== false && !sch.error && Number.isFinite(sch.ts)
      && sch.ts <= m.waterClock && m.waterClock - sch.ts < 21600;
    const rows = new Map();
    if (valid) scheduleRows(m, rows, current);
    // A scheduled setpoint confirms the time, not how long the pump runs.
    const addExact = (start, end) => {
      if (start !== null && start < tl.end && (start >= tl.start || (end !== null && end > tl.start))) {
        rows.set(start, {kind: "scheduled", start, end: end !== null && end > start ? end : null});
      }
    };
    addExact(number(exact?.start), number(exact?.end));
    if (m.planForecastDay === "rolling" && m.waterComfort?.normalWindow) {
      addExact(m.waterComfort.normalWindow.start, m.waterComfort.normalWindow.end);
    }
    return rows;
  }

  function slots(m) {
    const windows = m.planForecastDay === "rolling" ? m.rollingWindows : m.planForecastDay === "today" && !m.today?.stale ? m.plan || [] : [];
    const native = schedules(m);
    // A genuine reschedule remains a separate proposal. A forecast that
    // merely repeats a confirmed native start is represented only once.
    const rows = windows.map((p) => ({...p, p, status: P.views.planStatus(m, p)}))
      .filter((r) => !(native.has(r.start) && r.kind === "dhw_reheat" && r.raw?.moved === false));
    const extra = [...native.values()].map((s) => ({...s, status: "scheduled", p: null}));
    // A pending approval is a separate dated record from the selected Control
    // sensor; it neither upgrades a recommendation nor proves execution.
    const pending = (m.advice || []).filter((r) => r.status === "open" && r.ask === true
      && typeof r.action === "string" && r.action.length > 0
      && Number.isFinite(r.slot_ts) && r.slot_ts >= Math.max(m.waterClock, m.planTimeline.start)
      && r.slot_ts < m.planTimeline.end && Number.isFinite(r.expires_ts) && r.expires_ts > m.waterClock)
      .map((r) => ({ kind: "ask", status: "ask", start: r.slot_ts, end: null, action: r.action, why: r.why }));
    return rows.concat(extra, pending).map(r => ({...r, inputsExpired: actionInputsExpired(m,r)})).sort((a, b) => a.start - b.start);
  }

  function tempRows(m) {
    const weather = new Map((m.planWeather?.hourly || []).map((r) => [r.ts, r]));
    const out = new Map(m.planTimeline.t_out.map((r) => [r.ts, r]));
    return m.planHours.map((h) => {
      const row = out.get(h.ts), provider = weather.get(h.ts), measured = row?.src === "measured" && row.v !== null;
      const v = measured ? row.v : provider?.temperature ?? (row?.src === "forecast" ? row.v : null) ?? null;
      return { ...h, v, src: measured ? "measured" : "forecast", provider };
    });
  }

  function svg(m, temps, rows) {
    const E = P.model.esc, tl = m.planTimeline, h = m.planHours, W = m.narrow ? 390 : 745, L = m.narrow ? 74 : 106, R = W - 11, H = 260;
    const step = (R - L) * 3600 / (tl.end - tl.start), x = (ts) => L + (R - L) * tl.x(ts);
    const line = (xa, ya, xb, yb, cls) => `<line class="${cls}" x1="${xa}" y1="${ya}" x2="${xb}" y2="${yb}"/>`;
    const rect = (xa, ya, w, ht, cls, fill = "") => `<rect class="${cls}" x="${xa}" y="${ya}" width="${w}" height="${ht}" rx="2"${fill ? ' fill="' + fill + '"' : ""}/>`;
    const label = (xa, ya, str, cls, anchor = "") => `<text class="${cls}" x="${xa}" y="${ya}"${anchor ? ' text-anchor="' + anchor + '"' : ""}>${E(str)}</text>`;
    const graph = [[9, 67, value(m, "price"), priceUnit(m)], [80, 126, "PV", "kW"],
      [139, 188, m.narrow ? m.T.lanes.t_out : value(m, "outside"), "°C"],
      [198, 215, value(m, "heating"), ""], [222, 239, value(m, "hotWater"), ""]];
    const caption = m.planForecastDay === "rolling" ? "24 h" : value(m, m.planForecastDay === "today" ? "titleToday" : "titleTomorrow");
    let s = `<svg class="plan-plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="${E(caption)}">`;
    for (const [top, bottom, k, units] of graph) {
      s += rect(L, top, R - L, bottom - top, "plan-lane") + label(0, top + 11, k, "plan-ln");
      if (units) s += label(0, top + 23, units, "plan-unit");
    }
    if (m.planHour) s += rect(x(m.planHour.ts), 9, step, 230, "plan-picked");
    const counts = new Map(), seen = new Map();
    for (const hour of h) counts.set(hour.label, (counts.get(hour.label) || 0) + 1);
    for (const row of h) {
      const nth = (seen.get(row.label) || 0) + 1;
      seen.set(row.label, nth);
      if (row.i && row.i % (m.narrow ? 6 : 3)) continue;
      const lx = x(row.ts);
      s += line(lx, 9, lx, 239, "plan-grid") + label(lx, 254, row.label + (counts.get(row.label) > 1 ? " (" + nth + ")" : ""), "plan-axis");
    }
    s += line(R, 9, R, 239, "plan-grid") + label(R, 254, m.hhmm(tl.end), "plan-axis", "end");
    const prices = tl.displayPrice.filter((r) => r.v !== null);
    const rate = (v) => priceValue(m, v);
    const p0 = Math.min(0, ...prices.map((r) => rate(r.v)));
    const p1 = Math.max(0, ...prices.map((r) => rate(r.v)));
    const py = (v) => 65 - (v - p0) / (p1 - p0 || 1) * 52;
    if (prices.length) {
      s += label(L - 4, 17, fmt(p1, 0, m), "plan-scale plan-price-scale", "end");
      if (p0 !== p1) s += label(L - 4, 68, fmt(p0, 0, m), "plan-scale plan-price-scale", "end");
    } else if (m.rollingDisplay) {
      const copy = ROLLING_COPY[m.lang] || ROLLING_COPY.en;
      s += label((L + R) / 2, 39, copy[3], "plan-axis", "middle");
    }
    if (p0 < 0 && p1 > 0) s += line(L, py(0), R, py(0), "plan-grid");
    for (const r of prices) {
      const y = py(rate(r.v)), base = py(0);
      s += rect(x(r.ts) + 0.6, Math.min(y, base), Math.max(1, step - 1.2), Math.max(0.7, Math.abs(y - base)), r.ts + 3600 <= tl.now ? "plan-rate earlier" : "plan-rate");
    }
    const pMax = Math.max(1, Math.ceil(tl.solarMax));
    const sy = (v) => 124 - v / pMax * 42;
    s += label(L - 4, 87, fmt(pMax, 0, m), "plan-scale", "end") + label(L - 4, 127, "0", "plan-scale", "end");
    const vals = temps.map((q) => q.v).filter((v) => v !== null);
    const t0 = vals.length ? Math.floor(Math.min(...vals) - 0.1) : 0;
    const t1 = vals.length ? Math.ceil(Math.max(...vals) + 0.1) : 1;
    const ty = (v) => 185 - (v - t0) / (t1 - t0) * 41;
    if (vals.length) s += label(L - 4, 146, fmt(t1, 0, m), "plan-scale", "end") + label(L - 4, 188, fmt(t0, 0, m), "plan-scale", "end");
    let missing = null, gap = null;
    for (const q of temps) {
      if (q.v !== null) { gap = null; continue; }
      if (!gap) gap = { from: q.i, n: 0 };
      gap.n++;
      if (!missing || missing.n <= gap.n) missing = gap;
    }
    if (missing && missing.n >= (m.narrow ? 11 : 7)) {
      s += label(L + (missing.from + missing.n / 2) * step, 167, value(m, "noHourly"), "plan-axis", "middle");
    }
    const trace = (points, y, cls, fill = false) => {
      let last = null, result = "";
      const y0 = y(0);
      for (const p of points) {
        if (p.v === null) { last = null; continue; }
        const xx = x(p.ts) + (p.atStart ? 0 : step / 2), yy = y(p.v);
        if (last && last.i + 1 === p.i) {
          if (fill) result += `<path class="plan-pv-fill" d="M${last.x} ${y0} L${last.x} ${last.y} L${xx} ${yy} L${xx} ${y0} Z"/>`;
          result += line(last.x, last.y, xx, yy, p.dashed || last.dashed ? cls + " forecast" : cls);
        }
        result += `<circle class="${cls}${p.dashed ? " forecast" : ""}" cx="${xx}" cy="${yy}" r="0.8"/>`;
        last = { i: p.i, x: xx, y: yy, dashed: p.dashed };
      }
      return result;
    };
    s += trace(tl.solar.map((r) => ({i: r.i, ts: r.ts, v: r.kw, dashed: true})), sy, "plan-pv", true);
    s += trace(temps.map((r) => ({i: r.i, ts: r.ts, v: r.v, dashed: r.src !== "measured", atStart: r.src !== "measured"})), ty, "plan-temperature");
    const bands = rows.filter((r) => r.kind !== "scheduled").concat(rows.filter((r) => r.kind === "scheduled"));
    for (const row of bands) {
      const xx = x(row.start), yy = ["scheduled", "dhw_reheat"].includes(row.kind) ? 225 : 201;
      if (row.kind === "scheduled" && row.end === null) {
        s += rect(Math.min(R - 5, Math.max(L, xx - 2)), yy, 5, 11, "plan-action plan-schedule-marker", KIND.scheduled);
        continue;
      }
      if (!(row.end > row.start)) continue;
      const ww = x(row.end) - xx;
      if (ww <= 0) continue;
      s += rect(xx, yy, ww, 11, row.kind === "scheduled" ? "plan-action plan-schedule-window" : "plan-action" + (row.inputsExpired ? " earlier" : ""), KIND[row.kind] || KIND.preheat);
      if (ww > 105) s += label(xx + ww / 2, yy + 8, row.kind === "scheduled" ? value(m, "schedule") : m.T.td.kind[row.kind], "plan-bar-label", "middle");
    }
    if (tl.now !== null && tl.now >= tl.start && tl.now < tl.end) {
      const xx = x(tl.now);
      s += line(xx, 6, xx, 240, "plan-now") + label(xx, 7, value(m, "now"), "plan-now-text", "end");
    }
    if (m.planHour) s += line(x(m.planHour.ts), 8, x(m.planHour.ts), 240, "plan-marker");
    for (const row of h) s += `<rect class="plan-hit hit" data-h="${row.i}" x="${x(row.ts)}" y="9" width="${step}" height="230"/>`;
    return s + "</svg>";
  }

  function priceUnit(m) { return m.hass.config?.currency === "EUR" ? "ct/kWh" : (m.hass.config?.currency || "") + "/kWh"; }
  function priceValue(m, v) { return m.hass.config?.currency === "EUR" ? v * 100 : v; }
  function rate(m, v) { return v === null ? "—" : fmt(priceValue(m, v), 2, m) + " " + priceUnit(m); }

  // Read-only explanations use the exact accepted solver intervals. No tariff
  // reranking, guessed COP, or historical outcome reconstruction in the card.
  const EXPLAIN = {
    en: ["Why this interval?", "Data unavailable", "Expected heating COP", "Modeled compressor power", "Alternative: hold the room target", "Expected room at interval end", "Comfort band", "Spare PV forecast", "No change proposed in this interval.", "The current data do not establish a heating decision for this interval.", "Past interval: this view does not prove which proposal was executed.", "No command is implied; estimates describe a model, not measured outcomes.", "No reason recorded", "Forecast accuracy", "Saved before the target day; evaluated against mature inferred hot-water draws, not tap measurements.", "Scored days", "Matched draws / detected draws", "Predicted draws", "Daily absolute energy error", "Pending days", "Missing days", "Prior source changes", "Not durably saved", "No matching prospective forecast and observation yet.", "No comparable recorded heating COP, electricity, cost or room-temperature forecast/outcome pair is available here yet.", "Steady heating estimate · advice only", "Estimated to maintain the room target using learned heat loss. Not a heat-storage model; solar gains are not included.", "Coverage", "Full remaining period", "Partial period", "Learned heat loss", "Assumed room target", "Measured-COP model", "Theoretical-COP model", "Native schedule takes priority; room comfort or the available heat may limit savings.", "Hot water takes priority over discretionary heating.", "Solar heating takes priority over another adjustment.", "Select an interval to see the reasons and alternatives."],
    nl: ["Waarom dit tijdvak?", "Geen gegevens", "Verwachte verwarmings-COP", "Berekend compressorvermogen", "Alternatief: kamertemperatuur aanhouden", "Verwachte kamer aan einde tijdvak", "Comfortbereik", "Verwachte vrije PV", "Geen wijziging voorgesteld in dit tijdvak.", "Met deze gegevens kan geen verwarmingsbeslissing voor dit tijdvak worden onderbouwd.", "Verstreken tijdvak: deze weergave bewijst niet welk voorstel is uitgevoerd.", "Geen commando: de ramingen komen uit een model en zijn geen gemeten resultaten.", "Geen reden vastgelegd", "Nauwkeurigheid voorspellingen", "Opgeslagen vóór de doeldag; getoetst aan uitgerijpte afgeleide warmwaterafnames, niet aan tapmetingen.", "Beoordeelde dagen", "Overeenkomende / gedetecteerde afnames", "Voorspelde afnames", "Absolute dagelijkse energiefout", "Dagen in afwachting", "Dagen met ontbrekende gegevens", "Eerdere bronwijzigingen", "Niet blijvend opgeslagen", "Nog geen bijpassende vooraf vastgelegde voorspelling en observatie.", "Nog geen vergelijkbaar vastgelegd prognose- en meetpaar voor verwarmings-COP, stroom, kosten of kamertemperatuur beschikbaar.", "Stationaire verwarmingsraming · alleen advies", "Raming om de kamer op doeltemperatuur te houden op basis van geleerd warmteverlies. Geen warmteopslagmodel; zonnewinst is niet meegerekend.", "Dekking", "Volledige resterende periode", "Gedeeltelijke periode", "Geleerd warmteverlies", "Aangenomen kamerdoel", "Model op basis van gemeten COP", "Theoretisch COP-model", "Het eigen schema heeft voorrang; comfort of beschikbaar warmtevermogen kan besparing beperken.", "Warm water heeft voorrang op extra ruimteverwarming.", "Solarverwarming heeft voorrang op een andere correctie.", "Selecteer een tijdvak voor de redenen en alternatieven."],
    fr: ["Pourquoi ce créneau ?", "Données indisponibles", "COP de chauffage prévu", "Puissance compresseur modélisée", "Alternative : maintenir la consigne", "Température intérieure prévue en fin de créneau", "Plage de confort", "Surplus PV prévu", "Aucun changement proposé sur ce créneau.", "Les données ne permettent pas de justifier une décision de chauffage sur ce créneau.", "Créneau passé : cette vue ne prouve pas quelle proposition a été exécutée.", "Aucune commande implicite : ces estimations sont modélisées, pas des résultats mesurés.", "Motif non enregistré", "Précision des prévisions", "Enregistrées avant le jour cible ; évaluées sur les puisages d’eau chaude déduits arrivés à maturité, non mesurés au robinet.", "Jours évalués", "Puisages correspondants / détectés", "Puisages prévus", "Erreur énergétique quotidienne absolue", "Jours en attente", "Jours sans données", "Anciens changements de source", "Non enregistrés durablement", "Pas encore de prévision enregistrée et d’observation correspondantes.", "Aucune paire comparable prévision/mesure enregistrée pour le COP de chauffage, l’électricité, les coûts ou la température intérieure n’est encore disponible ici.", "Estimation stationnaire du chauffage · conseil seulement", "Estimation pour maintenir la consigne d’après les déperditions apprises. Sans modèle de stockage thermique ni gains solaires.", "Couverture", "Période restante complète", "Période partielle", "Déperditions apprises", "Consigne intérieure supposée", "Modèle de COP mesuré", "Modèle de COP théorique", "Le programme natif est prioritaire ; le confort ou la chaleur disponible peuvent limiter les économies.", "L’eau chaude est prioritaire sur le chauffage facultatif.", "Le chauffage solaire est prioritaire sur une autre correction.", "Sélectionnez un créneau pour voir les motifs et alternatives."],
    it: ["Perché questo intervallo?", "Dati non disponibili", "COP riscaldamento previsto", "Potenza compressore modellata", "Alternativa: mantenere la temperatura obiettivo", "Temperatura interna prevista a fine intervallo", "Intervallo comfort", "Surplus FV previsto", "Nessuna modifica proposta in questo intervallo.", "I dati non consentono di giustificare una decisione di riscaldamento in questo intervallo.", "Intervallo passato: questa vista non prova quale proposta sia stata eseguita.", "Nessun comando implicito: le stime sono del modello, non risultati misurati.", "Motivo non registrato", "Precisione delle previsioni", "Salvate prima del giorno obiettivo; valutate su prelievi ACS dedotti maturi, non misurati al rubinetto.", "Giorni valutati", "Prelievi abbinati / rilevati", "Prelievi previsti", "Errore energetico giornaliero assoluto", "Giorni in attesa", "Giorni con dati mancanti", "Precedenti cambi di fonte", "Non salvati in modo persistente", "Non c’è ancora una previsione registrata con osservazione corrispondente.", "Non sono ancora disponibili qui coppie comparabili di previsioni e misure per COP riscaldamento, elettricità, costi o temperatura interna.", "Stima stazionaria del riscaldamento · solo consiglio", "Stima per mantenere l’obiettivo interno con la dispersione appresa. Senza modello di accumulo termico né apporti solari.", "Copertura", "Intero periodo restante", "Periodo parziale", "Dispersione termica appresa", "Obiettivo interno ipotizzato", "Modello da COP misurato", "Modello COP teorico", "Il programma nativo ha priorità; il comfort o la potenza termica disponibile possono limitare il risparmio.", "L’acqua calda ha priorità sul riscaldamento facoltativo.", "Il riscaldamento solare ha priorità su un’altra correzione.", "Seleziona un intervallo per vedere motivi e alternative."],
    de: ["Warum dieses Zeitfenster?", "Daten nicht verfügbar", "Erwarteter Heiz-COP", "Modellierte Verdichterleistung", "Alternative: Raumsollwert halten", "Erwartete Raumtemperatur am Ende", "Komfortbereich", "Erwarteter PV-Überschuss", "Keine Änderung für dieses Zeitfenster vorgeschlagen.", "Mit diesen Daten lässt sich keine Heizentscheidung für dieses Zeitfenster begründen.", "Vergangenes Zeitfenster: Diese Ansicht belegt nicht, welcher Vorschlag ausgeführt wurde.", "Kein Steuerbefehl: Die Schätzungen stammen aus einem Modell, nicht aus gemessenen Ergebnissen.", "Kein Grund hinterlegt", "Vorhersagegenauigkeit", "Vor dem Zieltag gespeichert; anhand ausgereifter abgeleiteter Warmwasserentnahmen bewertet, nicht anhand von Zapfmessungen.", "Bewertete Tage", "Zugeordnete / erkannte Entnahmen", "Vorhergesagte Entnahmen", "Absoluter täglicher Energiefehler", "Ausstehende Tage", "Tage ohne Daten", "Frühere Quellenwechsel", "Nicht dauerhaft gespeichert", "Noch keine passende gespeicherte Vorhersage und Beobachtung.", "Hier liegen noch keine vergleichbaren aufgezeichneten Vorhersage- und Messpaare für Heiz-COP, Strom, Kosten oder Raumtemperatur vor.", "Stationäre Heizschätzung · nur Empfehlung", "Schätzung zum Halten des Raumsollwerts anhand des erlernten Wärmeverlusts. Kein Wärmespeichermodell; solare Gewinne sind nicht enthalten.", "Abdeckung", "Gesamter verbleibender Zeitraum", "Teilzeitraum", "Erlernter Wärmeverlust", "Angenommener Raumsollwert", "Modell aus gemessenem COP", "Theoretisches COP-Modell", "Der native Zeitplan hat Vorrang; Komfort oder verfügbare Wärmeleistung können Einsparungen begrenzen.", "Warmwasser hat Vorrang vor zusätzlicher Raumheizung.", "Solarheizung hat Vorrang vor einer anderen Korrektur.", "Zeitfenster für Gründe und Alternativen auswählen."],
    pl: ["Dlaczego ten przedział?", "Brak danych", "Przewidywany COP ogrzewania", "Modelowana moc sprężarki", "Alternatywa: utrzymać temperaturę zadaną", "Temperatura pokojowa na koniec przedziału", "Zakres komfortu", "Prognozowana nadwyżka PV", "Brak propozycji zmiany w tym przedziale.", "Dane nie uzasadniają decyzji o ogrzewaniu w tym przedziale.", "Miniony przedział: ten widok nie potwierdza wykonania propozycji.", "Brak polecenia sterującego: szacunki pochodzą z modelu, nie z pomiarów.", "Brak zapisanego powodu", "Dokładność prognoz", "Zapisane przed dniem docelowym; ocenione względem dojrzałych wywnioskowanych poborów CWU, a nie pomiarów przy kranie.", "Ocenione dni", "Dopasowane / wykryte pobory", "Przewidziane pobory", "Bezwzględny dzienny błąd energii", "Dni oczekujące", "Dni bez danych", "Wcześniejsze zmiany źródła", "Niezapisane trwale", "Brak pasującej zapisanej prognozy i obserwacji.", "Nie ma jeszcze porównywalnych zapisanych par prognozy i pomiaru COP ogrzewania, prądu, kosztu lub temperatury pokojowej.", "Szacunek ogrzewania stacjonarnego · tylko zalecenie", "Szacunek utrzymania temperatury zadanej z wyuczonych strat ciepła. Bez modelu magazynowania ciepła i zysków słonecznych.", "Pokrycie", "Cały pozostały okres", "Część okresu", "Wyuczone straty ciepła", "Założona temperatura zadana", "Model z mierzonego COP", "Teoretyczny model COP", "Harmonogram urządzenia ma pierwszeństwo; komfort lub dostępna moc mogą ograniczać oszczędności.", "CWU ma pierwszeństwo przed dodatkowym ogrzewaniem.", "Ogrzewanie słoneczne ma pierwszeństwo przed inną korektą.", "Wybierz przedział, aby zobaczyć powody i alternatywy."],
  };
  const words = m => EXPLAIN[m.lang] || EXPLAIN.en;
  const asValue = (m, n, digits, unit = "") => Number.isFinite(n) ? (fmt(n, digits, m) + " " + unit).trim() : words(m)[1];
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const validCount = n => Number.isInteger(n) && n >= 0;
  const row = (label, text) => `<div><dt>${P.model.esc(label)}</dt><dd>${P.model.esc(text)}</dd></div>`;
  const chosenView = m => m.planForecastDay === "rolling" ? m.planAttributes?.rolling
    : m.planForecastDay === "tomorrow" ? m.planAttributes?.outlook : m.planAttributes;

  const EVIDENCE_COPY = {
    en: ["Inputs for this interval are missing or expired; an earlier proposal is not current advice.", "The model uses saved or partial forecasts; it is not a live meter reading."],
    nl: ["Gegevens voor dit tijdvak ontbreken of zijn verlopen; een eerder voorstel is geen actueel advies.", "Het model gebruikt opgeslagen of gedeeltelijke voorspellingen; het is geen live meting."],
    fr: ["Les données de ce créneau sont manquantes ou expirées ; une ancienne proposition n’est pas un conseil actuel.", "Le modèle utilise des prévisions enregistrées ou partielles ; ce n’est pas une mesure en direct."],
    it: ["I dati di questo intervallo mancano o sono scaduti; una proposta precedente non è un consiglio attuale.", "Il modello usa previsioni salvate o parziali; non è una misura in tempo reale."],
    de: ["Eingaben für dieses Zeitfenster fehlen oder sind abgelaufen; ein früherer Vorschlag ist keine aktuelle Empfehlung.", "Das Modell nutzt gespeicherte oder unvollständige Vorhersagen; es ist keine Live-Messung."],
    pl: ["Dane tego przedziału są niedostępne lub wygasły; wcześniejsza propozycja nie jest aktualnym zaleceniem.", "Model korzysta z zapisanych lub częściowych prognoz; to nie jest pomiar na żywo."],
  };
  const evidenceWords = m => EVIDENCE_COPY[m.lang] || EVIDENCE_COPY.en;

  function sourceExpired(m, kind, end) {
    const source = m.planTimeline.freshness?.[kind];
    if (!source || end <= m.waterClock) return false; // Historical quotes are not live inputs.
    const through = source.covered_until_ts;
    return ["unavailable", "stale"].includes(source.status)
      || (finite(through) && (through <= m.waterClock || through < end));
  }

  function actionInputsExpired(m, action) {
    if (["scheduled","ask"].includes(action.kind) || !finite(action.end) || action.end <= m.waterClock) return false;
    const needsPV = action.kind === "solar_boost" || m.planTimeline.solar.some(r => r.spare > 0 && r.ts < action.end && r.ts + 3600 > action.start);
    return sourceExpired(m,"weather",action.end) || sourceExpired(m,"price",action.end)
      || (needsPV && sourceExpired(m,"pv",action.end));
  }

  function intervalEvidence(m, selected, active) {
    const tl = m.planTimeline, ts = selected.ts, end = ts + 3600;
    const view = chosenView(m) || {}, house = m.planComfort;
    const past = end <= m.waterClock;
    const heatRows = (Array.isArray(view.hp_plan) ? view.hp_plan : []).filter(r => r?.ts === ts);
    const price = tl.displayPrice[selected.i], pv = tl.solar.find(r => r.ts === ts);
    const proposal = active.some(r => r.status === "proposal" || r.status === "forecast");
    const oldPrice = sourceExpired(m,"price",end), oldWeather = sourceExpired(m,"weather",end), oldPV = sourceExpired(m,"pv",end);
    const requiresPV = (finite(pv?.spare) && pv.spare > 0) || active.some(r => r.kind === "solar_boost");
    const blocked = !past && (active.some(r => r.inputsExpired) || oldPrice || oldWeather || (oldPV && requiresPV)
      || ((heatRows.length || proposal) && !finite(price?.v)));
    const retained = !past && !blocked && ["price","weather","pv"].some(kind => ["cached","partial"].includes(tl.freshness?.[kind]?.status));
    // Do not display a stale or dropped heating trajectory as an available
    // alternative; its power, COP and temperature share the same horizon.
    const heat = !past && !blocked && house?.ok === true && heatRows.length === 1 ? heatRows[0] : null;
    return {past, blocked, retained, oldPrice, oldWeather, oldPV, heat, price, pv};
  }

  function decisionDetails(m, selected, active, evidence) {
    const w = words(m), E = P.model.esc, tl = m.planTimeline, ts = selected.ts, view = chosenView(m) || {};
    const {past, blocked, retained, oldPrice, oldPV, heat, price: rateRow, pv} = evidence;
    const warnings = evidenceWords(m), house = m.planComfort;
    const roomRows = tl.room.filter(r => r.ts === ts + 3600);
    const room = heat && roomRows.length === 1 ? roomRows[0].v : null;
    const band = !past && !blocked && Number.isFinite(house?.target_c) && Array.isArray(house.band_k)
      && house.band_k.length === 2 && house.band_k.every(x => Number.isFinite(x) && x >= 0)
      ? `${fmt(house.target_c-house.band_k[0],1,m)}–${fmt(house.target_c+house.band_k[1],1,m)} °C` : w[1];
    const reason = past ? w[10] : blocked ? warnings[0] : house?.reason === "heating_schedule" ? w[34]
      : house?.reason === "hot_water_priority" ? w[35] : house?.reason === "solar_priority" ? w[36]
      : house?.reason === "infeasible" ? m.T.infeasible : !house && Object.hasOwn(m.T.house_waiting,view.house_waiting) ? m.T.house_waiting[view.house_waiting]
      : active.length ? "" : heat && finite(rateRow?.v) ? w[8] : w[9];
    const action = r => r.kind === "scheduled" ? value(m,"schedule") : r.kind === "ask" ? value(m,"ask") + ": " + r.action : m.T.td.kind[r.kind];
    const earlier = r => (past || blocked) && !["scheduled","ask"].includes(r.kind);
    const actionWhy = active.map(r => `<li><strong>${E((earlier(r) ? value(m,"earlier") + ": " : "") + action(r))}</strong> · ${E(r.kind === "scheduled" ? w[34] : r.status === "forecast" || past || blocked ? w[12] : r.why || w[12])}</li>`).join("");
    return `<section class="plan-decision" aria-live="polite" data-plan-decision><h4>${E(w[0])}</h4>`
      + (reason ? `<p>${E(reason)}</p>` : "") + (retained ? `<p class="muted">${E(warnings[1])}</p>` : "") + (actionWhy ? `<ul>${actionWhy}</ul>` : "")
      + `<dl>${row(value(m,"price"), !oldPrice && finite(rateRow?.v) ? rate(m,rateRow.v) + (rateRow.historical ? " · " + m.T.td.historical_prices : P.model.cacheNote(tl,ts,"price",m.T)) : w[1])}`
      + row(value(m,"pv"), asValue(m,oldPV ? null : pv?.kw,1,"kW") + (!oldPV && finite(pv?.kw) ? P.model.cacheNote(tl,ts,"pv",m.T) : "")) + row(w[7],asValue(m,oldPV ? null : pv?.spare,1,"kW"))
      + row(w[2], finite(heat?.cop) && heat.cop > 0 ? fmt(heat.cop,2,m) + (house.cop === "measured" ? " · " + w[32] : house.cop === "carnot" ? " · " + w[33] : "") : w[1])
      + row(w[3],asValue(m,heat?.kw,2,"kW")) + row(w[4],asValue(m,heat?.flat_kw,2,"kW"))
      + row(w[5],asValue(m,room,1,"°C")) + row(w[6],band) + `</dl><p class="muted">${E(w[11])}</p></section>`;
  }

  const QUALITY = {
    en: ["Space heat · recorded day-ahead forecast", "Total heat-pump electricity · recorded day-ahead forecast", "Matched days", "Predicted total", "Recorded total", "Mean absolute error", "Bias (recorded minus predicted)", "Room cooling · conditional zero measured heat", "Scored intervals", "Prediction horizon", "Immediate model error", "Delayed model error", "These are comparable intervals without measured heat; active-heating prediction is not yet validated.", "Recorded totals use DCM energy accounting and may contain estimates, not independently metered actuals. A daily error is not proof of savings or control performance.", "Waiting for matching recorded COP, cost and active-heating temperature forecasts and outcomes.", "Waiting for comparable space heat and electricity days."],
    nl: ["Ruimteverwarming · vooraf vastgelegde dagprognose", "Totale warmtepompstroom · vooraf vastgelegde dagprognose", "Vergelijkbare dagen", "Voorspeld totaal", "Vastgelegd totaal", "Gemiddelde absolute fout", "Afwijking (vastgelegd min voorspeld)", "Afkoeling kamer · voorwaardelijk zonder gemeten warmte", "Beoordeelde tijdvakken", "Voorspelhorizon", "Fout direct model", "Fout vertraagd model", "Dit zijn vergelijkbare tijdvakken zonder gemeten warmte; voorspellingen tijdens actief verwarmen zijn nog niet gevalideerd.", "Vastgelegde totalen komen uit de DCM-energieberekening en kunnen schattingen bevatten, geen gegarandeerde onafhankelijke metingen. Een dagfout bewijst geen besparing of regelprestatie.", "Wacht op vergelijkbare vastgelegde prognoses van COP, kosten en binnentemperatuur tijdens actieve verwarming.", "Wacht op vergelijkbare dagen voor ruimteverwarming en stroom."],
    fr: ["Chauffage des pièces · prévision enregistrée la veille", "Électricité totale de la pompe · prévision enregistrée la veille", "Jours comparables", "Total prévu", "Total enregistré", "Erreur absolue moyenne", "Biais (enregistré moins prévu)", "Refroidissement de la pièce · condition sans chaleur mesurée", "Créneaux évalués", "Horizon de prévision", "Erreur du modèle immédiat", "Erreur du modèle retardé", "Ces créneaux comparables sont sans chaleur mesurée ; la prévision pendant le chauffage actif n’est pas encore validée.", "Les totaux enregistrés proviennent du bilan énergétique DCM et peuvent inclure des estimations, pas nécessairement des mesures indépendantes. L’erreur journalière ne prouve ni économie ni performance de pilotage.", "En attente de prévisions de COP, coûts et températures en chauffage actif enregistrées avec leurs mesures correspondantes.", "En attente de journées comparables en chaleur et électricité."],
    it: ["Riscaldamento ambienti · previsione salvata il giorno prima", "Elettricità totale della pompa · previsione salvata il giorno prima", "Giorni confrontabili", "Totale previsto", "Totale registrato", "Errore assoluto medio", "Bias (registrato meno previsto)", "Raffreddamento interno · condizione senza calore misurato", "Intervalli valutati", "Orizzonte di previsione", "Errore del modello immediato", "Errore del modello ritardato", "Questi intervalli confrontabili non hanno calore misurato; la previsione durante il riscaldamento attivo non è ancora validata.", "I totali registrati derivano dalla contabilità energetica DCM e possono includere stime, non necessariamente misure indipendenti. L’errore giornaliero non dimostra risparmio o prestazioni del controllo.", "In attesa di previsioni registrate di COP, costi e temperatura durante il riscaldamento attivo con misure corrispondenti.", "In attesa di giorni confrontabili per calore ed elettricità."],
    de: ["Raumwärme · am Vortag gespeicherte Vorhersage", "Gesamtstrom der Wärmepumpe · am Vortag gespeicherte Vorhersage", "Vergleichbare Tage", "Vorhergesagter Gesamtwert", "Aufgezeichneter Gesamtwert", "Mittlerer absoluter Fehler", "Abweichung (aufgezeichnet minus vorhergesagt)", "Raumabkühlung · bei keiner gemessenen Wärme", "Bewertete Zeitfenster", "Vorhersagehorizont", "Fehler des unmittelbaren Modells", "Fehler des verzögerten Modells", "Diese vergleichbaren Zeitfenster haben keine gemessene Wärme; die Vorhersage bei aktiver Heizung ist noch nicht validiert.", "Die aufgezeichneten Gesamtwerte stammen aus der DCM-Energiebilanz und können Schätzungen enthalten, nicht zwingend unabhängige Messungen. Ein Tagesfehler belegt weder Einsparungen noch Steuerungsleistung.", "Wartet auf vergleichbare gespeicherte COP-, Kosten- und Raumtemperaturvorhersagen bei aktiver Heizung und passende Messungen.", "Wartet auf vergleichbare Tage für Raumwärme und Strom."],
    pl: ["Ogrzewanie pomieszczeń · prognoza zapisana dzień wcześniej", "Całkowity prąd pompy · prognoza zapisana dzień wcześniej", "Porównywalne dni", "Przewidziana suma", "Zarejestrowana suma", "Średni błąd bezwzględny", "Odchylenie (zarejestrowane minus przewidziane)", "Chłodzenie pokoju · warunek braku zmierzonego ciepła", "Ocenione przedziały", "Horyzont prognozy", "Błąd modelu natychmiastowego", "Błąd modelu opóźnionego", "Te porównywalne przedziały nie mają zmierzonego ciepła; prognoza aktywnego ogrzewania nie jest jeszcze zweryfikowana.", "Zarejestrowane sumy pochodzą z bilansu energii DCM i mogą zawierać szacunki, niekoniecznie niezależne pomiary. Błąd dzienny nie dowodzi oszczędności ani skuteczności sterowania.", "Oczekiwanie na porównywalne zapisane prognozy COP, kosztu i temperatury podczas aktywnego ogrzewania oraz pomiary.", "Oczekiwanie na porównywalne dni ciepła i prądu."],
  };
  function recordedQuality(m) {
    const w = QUALITY[m.lang] || QUALITY.en, E = P.model.esc, data = m.planAttributes?.forecast_validation || {};
    const groups = [[data.heat,"recorded_day_ahead_space_heat",w[0]], [data.electricity,"recorded_day_ahead_total_electricity",w[1]]];
    const qualified = (d,b) => d?.basis === b && validCount(d.days) && d.days > 0;
    const energy = groups.map(([d,b,label]) => `<h5>${E(label)}</h5>` + (qualified(d,b) ? `<dl>${row(w[2],d.days.toLocaleString(m.lang))}`
      + row(w[3],asValue(m,d.predicted_kwh,2,"kWh")) + row(w[4],asValue(m,d.actual_kwh,2,"kWh"))
      + row(w[5],asValue(m,finite(d.mae_kwh) && d.mae_kwh >= 0 ? d.mae_kwh : null,2,"kWh")) + row(w[6],asValue(m,d.bias_kwh,2,"kWh")) + `</dl>` : `<p>${E(words(m)[23])}</p>`)).join("");
    const room = data.room;
    const scored = room?.basis === "conditional_zero_measured_heat" && room.active_delivery === "withheld_no_verified_intervals"
      && validCount(room.scored) && room.scored > 0;
    const roomEvidence = scored ? `<h5>${E(w[7])}</h5><dl>${row(w[8],room.scored.toLocaleString(m.lang))}`
      + row(w[9],asValue(m,finite(room.horizon_s) && room.horizon_s > 0 ? room.horizon_s/60 : null,0,"min"))
      + row(w[10],asValue(m,room.immediate_mae_k,2,"K")) + row(w[11],asValue(m,room.delayed_mae_k,2,"K"))
      + `</dl><p>${E(w[12])}</p>` : "";
    return energy + roomEvidence + (groups.some(([d,b]) => qualified(d,b)) || roomEvidence ? `<p class="muted">${E(w[13])}</p>` : "")
      + `<p class="muted">${E(w[14])}</p>`;
  }

  function steadyEstimate(m, names, detail, energy, wallTime, estimate) {
    const view = chosenView(m) || {}, tl = m.planTimeline, d = view.house_demand, w = words(m), E = P.model.esc;
    if (m.planForecastDay === "tomorrow" || d?.basis !== "steady_heat_advice_only" || d.solar_gains_included !== false
        || !finite(d.heat_kwh) || d.heat_kwh < 0 || !finite(d.hours) || d.hours <= 0
        || !finite(d.start) || !finite(d.end) || d.start < tl.start || d.end > tl.end || d.end <= d.start
        || d.end <= m.waterClock || sourceExpired(m,"weather",d.end)
        || Math.abs(d.hours-(d.end-d.start)/3600) > .02) return "";
    // The backend verifies each contributing tariff interval independently;
    // a changed display currency still invalidates monetary values here.
    const proof = view.price_evidence, money = proof?.status === "confirmed" && /^[A-Z]{3}$/.test(proof.currency || "") && proof.currency === m.hass.config?.currency && !sourceExpired(m,"price",d.end);
    const period = wallTime(d.start) + "–" + wallTime(d.end, d.start) + " · " + (d.complete === true && d.end === tl.end ? w[28] : w[29]);
    return `<section class="plan-estimates" data-steady-heat><h4>${E(w[25])}</h4><p class="muted">${E(w[26])}</p>`
      + `<div class="plan-daily">${detail("COP",[estimate(d.cop,"",2)])}${detail(names[1],[estimate(money ? d.heating_cost : null,m.hass.config?.currency || "",2)])}`
      + `${detail(names[2],energy(d.heating_el_kwh,d.heat_kwh))}${detail(w[27],[period])}${detail(w[30],[estimate(d.heat_loss_w_k,"W/K",0)])}`
      + `${detail(w[31],[estimate(d.representative_room_c,"°C",1)])}</div></section>`;
  }

  function forecastOutcomes(m) {
    const w = words(m), E = P.model.esc, dhw = m.hw;
    const q = dhw && !["unknown","unavailable"].includes(dhw.state) ? dhw.attributes?.learning_v2?.prospective : null;
    const score = q?.current_epoch;
    // A prior saved forecast is evidence only when the journal has evaluated
    // it after its maturation window; no retrospective statistics substituted.
    const comparable = q?.basis === "prospective_inferred_draws" && score && validCount(score.days)
      && validCount(score.hits) && validCount(score.draws) && validCount(score.predictions)
      && score.hits <= Math.min(score.draws, score.predictions);
    const scored = comparable && score.days > 0;
    const count = v => validCount(v) ? v.toLocaleString(m.lang) : w[1];
    const journal = comparable ? `<p>${E(w[14])}</p><dl>${row(w[15],count(score.days))}${scored ? row(w[16],count(score.hits)+"/"+count(score.draws))
      + row(w[17],count(score.predictions)) + row(w[18],finite(score.mae) && score.mae >= 0 ? asValue(m,score.mae,2,"kWh") : w[1]) : ""}`
      + row(w[19],count(q.pending)) + row(w[20],count(q.missing)) + row(w[21],count(q.source_changed)) + row(w[22],count(q.unpersisted)) + `</dl>` : "";
    const hasTank = dhw && dhw.attributes?.reason !== "no_tank";
    return `<section class="plan-decision" data-forecast-outcomes><h4>${E(w[13])}</h4>`
      + (hasTank ? `<h5>${E(value(m,"hotWater"))}</h5>${journal}` + (scored ? "" : `<p>${E(w[23])}</p>`) : "")
      + recordedQuality(m) + `</section>`;
  }

  function render(m) {
    if (!m.planHours?.length || m.today?.stale) return P.views.renderPlan(m);
    if (m.hass.connected === false || m.hass.states?.[m.ids.plan]?.state === "unavailable") {
      return P.views.renderPlan({...m,today:{...m.today,stale:true}});
    }
    const E = P.model.esc, tl = m.planTimeline, wx = m.planWeather, labels = P.views.labelsFor(m);
    const rows = slots(m), temps = tempRows(m), selected = m.planHour, hour = selected && temps[selected.i];
    const rolling = m.planForecastDay === "rolling";
    const tomorrow = m.planForecastDay === "tomorrow";
    const detail = (title, items) => `<section class="plan-compact"><b>${E(title)}</b><span>${items.map(E).join(" · ") || "—"}</span></section>`;
    const weatherText = (r) => {
      if (!r) return [value(m, "noDaily")];
      const list = [conditionName(m, r.condition)].filter(Boolean);
      if (r.temperature !== null) list.push((r.low === null ? "" : fmt(r.low, 1, m) + "–") + fmt(r.temperature, 1, m) + " °C");
      if (r.rain !== null) list.push(value(m, "rain") + " " + r.rain + "%");
      return list.length ? list : [value(m, "noDaily")];
    };
    let date, clockWithOffset;
    try {
      const timeZone = m.hass.config?.time_zone;
      date = new Intl.DateTimeFormat(m.lang, {weekday:"short", day:"numeric", month:"short", timeZone});
      clockWithOffset = new Intl.DateTimeFormat(m.lang, {hour:"2-digit", minute:"2-digit", hourCycle:"h23", timeZoneName:"shortOffset", timeZone});
    } catch { date = null; }
    const dailyCaption = (day, ts) => date ? date.format(ts * 1000) + " · " + value(m, day) : value(m, day);
    const wallTime = (ts, from = tl.start) => {
      const compact = m.hhmm(ts);
      const repeated = [1800, 3600, 7200].some((d) => m.hhmm(ts - d) === compact || m.hhmm(ts + d) === compact);
      const clock = repeated && clockWithOffset ? clockWithOffset.format(ts * 1000) : compact;
      return (date && date.format(ts * 1000) !== date.format(from * 1000) ? date.format(ts * 1000) + " " : "") + clock;
    };
    const rollingCopy = ROLLING_COPY[m.lang] || ROLLING_COPY.en;
    const tariff = m.rollingDisplay;
    const priced = tl.price.filter((q) => q.v !== null);
    const lastPriced = priced.length ? Math.min(tl.end, priced.at(-1).ts + 3600) : null;
    const tariffTile = !tariff ? detail(value(m, "lowPrice"), [rate(m, tl.priceMin)]) : (() => {
      const title = lastPriced !== null ? value(m, "lowPrice")
        : tariff.current === null ? value(m, "price") : rollingCopy[2];
      const shown = lastPriced !== null ? tl.priceMin : tariff.current;
      const note = lastPriced === null ? rollingCopy[3] : [
        tariff.priceKind === "fixed" ? rollingCopy[0] : rollingCopy[1],
        rollingCopy[5] + " " + wallTime(lastPriced),
        ...(priced.length < tl.price.length ? [rollingCopy[4]] : []),
      ].join(" · ");
      return `<section class="plan-compact"><b>${E(title)}</b>${shown !== null ? `<span>${E(rate(m, shown))}</span>` : ""}<small>${E(note)}</small></section>`;
    })();
    const next = rows.find((r) => r.status === "proposal" && !r.past && !r.inputsExpired);
    const weatherHour = temps.find((q) => q.src === "forecast" && q.provider && q.ts >= (tomorrow ? tl.start : tl.now));
    const label = (i) => E(value(m, i));
    const names = ({
      en:["Estimates for remaining slots","Heating cost","Electricity for heating","Electricity for hot water","Comfort band","heat"],
      pl:["Szacunki dla pozostałych przedziałów","Koszt ogrzewania","Prąd na ogrzewanie","Prąd na ciepłą wodę","Zakres komfortu","ciepło"],
      nl:["Raming resterende uren","Verwarmingskosten","Stroom voor verwarming","Stroom voor warm water","Comfortbereik","warmte"],
      fr:["Estimations des heures restantes","Coût du chauffage","Électricité pour le chauffage","Électricité pour l’eau chaude","Plage de confort","de chaleur"],
      it:["Stime per le ore rimanenti","Costo riscaldamento","Elettricità per il riscaldamento","Elettricità per l’acqua calda","Intervallo comfort","di calore"]
    ,
      de:["Schätzungen für die restlichen Stunden","Heizkosten","Strom für Heizung","Strom für Warmwasser","Komfortbereich","Wärme"]
    })[m.lang] || ["Estimates","Heating cost","Electricity for heating","Electricity for hot water","Comfort band","heat"];
    const estimate = (v, unit, decimals) => Number.isFinite(v) ? (fmt(v, decimals, m) + " " + unit).trim() : "—";
    // Electricity first: it is what the meter counts and what is paid for.
    const energy = (el, heat) => [estimate(el, "kWh", 1),
      ...(Number.isFinite(heat) ? [estimate(heat, "kWh", 1) + " " + names[5]] : [])];
    const acceptedPower = tl.hp.filter(r => finite(r.ts));
    const modeledEnd = acceptedPower.length ? Math.max(...acceptedPower.map(r => r.ts + 3600)) : null;
    const needsPV = modeledEnd !== null && tl.solar.some(r => r.spare > 0 && acceptedPower.some(p => p.ts === r.ts));
    const expiredHeating = modeledEnd !== null && (modeledEnd <= m.waterClock || sourceExpired(m,"weather",modeledEnd)
      || sourceExpired(m,"price",modeledEnd) || (needsPV && sourceExpired(m,"pv",modeledEnd)));
    const expiredWater = rows.some(r => r.kind === "dhw_reheat" && r.inputsExpired);
    const a = {...m.estimates}, comfort = m.planComfort;
    if (expiredHeating) Object.assign(a,{heat_kwh:null,heating_el_kwh:null,cop:null,heating_cost:null});
    if (expiredWater) Object.assign(a,{dhw_kwh:null,dhw_el_kwh:null});
    const range = Number.isFinite(comfort?.target_c) && Array.isArray(comfort.band_k)
      && comfort.band_k.length === 2 && comfort.band_k.every(Number.isFinite)
      ? " · " + names[4] + " " + fmt(comfort.target_c-comfort.band_k[0],1,m) + "–"
        + fmt(comfort.target_c+comfort.band_k[1],1,m) + " °C" : "";
    const estimateEnd = tariff?.estimateEnd;
    const estimateLine = expiredHeating || expiredWater ? evidenceWords(m)[0] : !tariff ? "" : estimateEnd != null ? rollingCopy[6] + " " + wallTime(estimateEnd)
      : tl.price[0]?.v === null && tl.t_out[0]?.v !== null && tl.t_out[0]?.v !== undefined ? rollingCopy[7] : rollingCopy[8];
    const steady = !finite(a.heat_kwh) ? steadyEstimate(m,names,detail,energy,wallTime,estimate) : "";
    const totals = tomorrow ? "" : `<section class="plan-estimates"><h4>${E(names[0]+range)}</h4>`
      + (estimateLine && !steady ? `<p class="muted plan-coverage">${E(estimateLine)}</p>` : "") + `<div class="plan-daily">`
      + (steady ? "" : detail("COP",[estimate(a.cop,"",2)]) + detail(names[1],[estimate(a.heating_cost,m.hass.config?.currency || "",2)])
      + detail(names[2],energy(a.heating_el_kwh,a.heat_kwh))) + detail(names[3],energy(a.dhw_el_kwh,a.dhw_kwh)) + "</div></section>" + steady;
    const completeThrough = m.planHours.at(-1).ts + 3600;
    const tail = !rolling && tl.end > completeThrough && tl.end - completeThrough < 3600
      ? '<p class="muted plan-partial">' + E((PARTIAL_COPY[m.lang] || PARTIAL_COPY.en)
        + ': ' + m.hhmm(completeThrough) + '–' + m.hhmm(tl.end)) + '</p>' : "";
    const tiles = detail(weatherHour ? weatherHour.label + " · " + value(m, "forecast") : value(m, "next"),
      weatherHour ? weatherText(weatherHour.provider) : next ? [m.hhmm(next.start) + " · " + m.T.td.kind[next.kind]] : ["—"])
      + tariffTile + detail(value(m, "pvPeak"), tl.solar.some((r) => r.kw !== null) ? [fmt(tl.solarMax, 1, m) + " kW"] : ["—"]);
    const btn = (key, i) => `<button type="button" class="plan-day" data-plan-day="${key}" aria-pressed="${m.planForecastDay === key}">${key === "rolling" ? "24 h" : label(i)}</button>`;
    const seen = new Map(), count = new Map();
    for (const q of m.planHours) count.set(q.label, (count.get(q.label) || 0) + 1);
    const picker = `<label class="hour-picker"><span>${E(labels.hourly)}</span><select data-plan-hour><option value="">${E(m.T.none)}</option>`
      + m.planHours.map((q) => {
        const n = (seen.get(q.label) || 0) + 1; seen.set(q.label, n);
        return `<option value="${q.i}"${selected?.i === q.i ? " selected" : ""}>${E(q.label)}${count.get(q.label) > 1 ? " (" + n + ")" : ""}</option>`;
      }).join("") + `</select></label>`;
    const legend = (className, name, color = "") => `<span><i class="${className}"${color ? ' style="background:' + color + '"' : ""}></i>${E(name)}</span>`;
    const keys = [legend("rate", value(m, "price")), legend("pv", value(m, "pv")), legend("outside", value(m, "outside") + " · " + value(m, "forecast"))];
    if (temps.some((q) => q.src === "measured")) keys.push(legend("outside measured", value(m, "measured")));
    for (const kind of new Set(rows.filter((r) => r.kind !== "ask").map((r) => r.kind))) keys.push(legend("action", kind === "scheduled" ? value(m, "schedule") : m.T.td.kind[kind], KIND[kind]));
    const details = [];
    let selectedLabel, active = [], selectedEvidence;
    if (selected) {
      const window = P.model.hourWindow(selected.ts, m.hhmm);
      selectedLabel = (rolling && date && date.format(selected.ts * 1000) !== date.format(tl.start * 1000)
        ? date.format(selected.ts * 1000) + " · " : "") + P.model.fill(m.T.hour_title, window);
      const cache = kind => P.model.cacheNote(tl, selected.ts, kind, m.T);
      active = rows.filter((r) => r.start < selected.ts + 3600 && (r.end ?? r.start + 1) > selected.ts);
      selectedEvidence = intervalEvidence(m,selected,active);
      for (const r of active) details.push(r.kind === "scheduled" ? value(m, "schedule") : r.kind === "ask" ? value(m, "ask") + ": " + r.action : ((selectedEvidence.blocked || selectedEvidence.past ? value(m,"earlier") + ": " : "") + m.T.td.kind[r.kind]));
      const risk = m.defrostOutlook.find(row => row?.ts === selected.ts)?.cycle_fraction;
      if (!selectedEvidence.oldWeather && Number.isFinite(risk) && risk >= 0 && risk <= 1) {
        const labelRisk = {en:"Comparable cycles with defrost",
        pl:"Porównywalne cykle z odszranianiem",nl:"Vergelijkbare cycli met ontdooiing",
          fr:"Cycles comparables avec dégivrage",it:"Cicli simili con sbrinamento",
          de:"Ähnliche Takte mit Abtauung"};
        details.push((labelRisk[m.lang] || labelRisk.en) + " · " + fmt(risk*100,0,m) + "%");
      }
      const p = tl.displayPrice[selected.i], pv = tl.solar.find((r) => r.ts === selected.ts);
      if (!selectedEvidence.oldPrice && p?.v !== null && p?.v !== undefined) details.push(rate(m, p.v) + (p.historical ? " · " + m.T.td.historical_prices : cache("price")));
      else if (p && tl.missingHistoricalPrices && p.ts + 3600 <= tl.now) details.push(m.T.td.historical_prices_missing);
      if (!selectedEvidence.oldPV && pv && pv.kw !== null) details.push(value(m, "pv") + ": " + fmt(pv.kw, 1, m) + " kW" + cache("pv"));
      for (const row of P.model.tankRows(tl, selected.ts, m.T, m.hhmm, m.lang)) details.push(row.join(" · "));
      if ((hour?.src === "measured" || !selectedEvidence.oldWeather) && hour?.v !== null && hour?.v !== undefined) details.push(fmt(hour.v, 1, m) + " °C · " + value(m, hour.src === "measured" ? "measured" : "forecast")
        + (hour.src === "forecast" && hour.provider?.temperature == null ? cache("weather") : ""));
      if (hour?.provider && !selectedEvidence.oldWeather) {
        const w = hour.provider, c = conditionName(m, w.condition), forecast = [];
        if (c) forecast.push(c);
        if (w.rain !== null) forecast.push(value(m, "rain") + " " + w.rain + "%");
        if (forecast.length) details.push(value(m, "forecast") + ": " + forecast.join(" · "));
      }
    }
    const table = rows.length ? `<table class="plan-table" role="table"><thead><tr>${["time", "action", "why", "status"].map((i) => "<th>" + label(i) + "</th>").join("")}</tr></thead><tbody>`
      + rows.map((r) => {
        const when = (rolling ? wallTime(r.start) : m.hhmm(r.start))
          + (r.end === null ? "" : "–" + (rolling ? wallTime(r.end, r.start) : m.hhmm(r.end)));
        const active = selected && r.start < selected.ts + 3600 && (r.end ?? r.start + 1) > selected.ts;
        const slot = m.planHours.find((q) => q.ts <= r.start && q.ts + 3600 > r.start);
        const title = r.kind === "scheduled" ? value(m, "hotWater") : r.kind === "ask" ? r.action : m.T.td.kind[r.kind];
        const bonus = r.status === "scheduled" ? value(m, "schedule") : r.status === "ask" ? value(m, "ask") : r.status === "forecast" ? labels.forecast : r.past || r.inputsExpired ? value(m, "earlier") : value(m, "proposal");
        return `<tr role="row"${active ? ' class="selected"' : ""}><td role="cell">${slot ? `<button type="button" data-plan-slot="${slot.i}">${E(when)}</button>` : E(when)}</td>`
          + `<td role="cell"><b>${E(title)}</b></td><td role="cell">${E(r.inputsExpired ? evidenceWords(m)[0] : r.status === "forecast" ? "" : r.why || "—")}</td><td role="cell"><span class="plan-status ${r.status}">${E(bonus)}</span></td></tr>`;
      }).join("") + "</tbody></table>" : `<p class="muted">${label("noActions")}</p>`;
    return `<section class="plan-page${m.narrow ? " plan-narrow" : ""}"><div class="plan-head"><h3>${rolling ? "24 h" : label(tomorrow ? "titleTomorrow" : "titleToday")}</h3><div class="plan-days">${m.canRoll ? btn("rolling","24 h") : ""}${btn("today", "today")}${m.planOutlook ? btn("tomorrow", "tomorrow") : ""}</div></div>`
      + totals + `<div class="plan-tiles">${tiles}</div><div class="plan-daily">${detail(dailyCaption("today", m.tl.start), weatherText(wx?.today))}${detail(dailyCaption("tomorrow", m.tl.end), weatherText(wx?.tomorrow))}</div>`
      + `<div class="plan-chart">${svg(m, temps, rows)}<div class="plan-legend">${keys.join("")}</div>${tl.historicalPrices ? '<p class="muted">' + E(m.T.td.historical_prices) + '</p>' : ""}${tl.missingHistoricalPrices ? '<p class="muted">' + E(m.T.td.historical_prices_missing) + '</p>' : ""}${tail}${picker}`
      + (selected ? `<div class="plan-hour"><b>${E(selectedLabel)}</b><span>${E(details.join(" · ") || m.T.none)}</span></div>` + decisionDetails(m, selected, active, selectedEvidence) : `<p class="muted">${E(words(m)[37])}</p>`)
      + (wx ? `<p class="muted">${label("weatherSource")}: ${E(wx.label)}</p>` : "")
      + `</div><div class="plan-table-block"><h4>${label("actions")}</h4>${table}</div>`
      + (window.DcmDefrostLearning?.review(m.defrostLearning?.status === "stale" || m.waterClock - m.defrostLearning?.as_of > 1800 ? {status:"unavailable"} : m.defrostReview, m.lang, m.waterClock, wallTime, selected?.ts, end => sourceExpired(m,"weather",end)) || "")
      + (window.DcmDefrostLearning?.render(m.defrostLearning,m.lang,m.waterClock,m.hass.config?.time_zone) || "")
      + (P.batteryAdvice?.render(m) || "") + forecastOutcomes(m)
      + (tomorrow || rolling ? "" : `<details class="tlx plan-legacy" data-plan-more${m.planMoreOpen ? " open" : ""}><summary>${label("more")}</summary>${P.views.renderPlan(m)}</details>`)
      + "</section>";
  }

  const style = `
    .plan-page h3,.plan-page h4{margin:0;color:var(--primary-text-color)}
    .plan-coverage{margin:4px 0 0;font-size:12px}
    .plan-page h3{font-size:19px}.plan-page h4{font-size:16px}
    .plan-head,.plan-days{display:flex;align-items:center;justify-content:space-between;gap:7px}
    .plan-head{flex-wrap:wrap}
    .plan-days{border-radius:11px;padding:3px;background:var(--secondary-background-color,#edf3f8)}
    .plan-page button{font:inherit;color:inherit;cursor:pointer}
    .plan-day{border:0;background:transparent;border-radius:8px;padding:6px 9px;white-space:nowrap}
    .plan-day[aria-pressed=true]{color:var(--primary-color,#0c6996);background:var(--card-background-color,#fff);font-weight:700}
    .plan-tiles,.plan-daily{display:grid;grid-template-columns:1.55fr 1fr 1fr;gap:7px;margin:9px 0}
    .plan-daily{grid-template-columns:1fr 1fr}
    .plan-compact{min-width:0;background:color-mix(in srgb,var(--primary-color,#0097e0) 5%,var(--card-background-color,#fff));border:1px solid var(--divider-color,#dce7f0);border-radius:10px;padding:8px;color:var(--secondary-text-color,#52677a)}
    .plan-compact:first-child,.plan-daily .plan-compact{background:color-mix(in srgb,var(--primary-color,#0097e0) 8%,var(--card-background-color,#fff))}
    .plan-compact b,.plan-compact span{display:block;overflow-wrap:anywhere}
    .plan-compact small{display:block;margin-top:3px;font-size:11px;overflow-wrap:anywhere}
    .plan-compact b{font-size:12px;margin-bottom:3px;font-weight:650}
    .plan-tiles .plan-compact span{font-size:15px;font-weight:750;color:var(--primary-text-color)}
    .plan-chart,.plan-table{border:1px solid var(--divider-color,#dce7f0);border-radius:12px;padding:8px}
    .plan-plot{width:100%;height:auto}.plan-plot text{fill:var(--secondary-text-color,#52677a);font-size:10px;font-family:inherit}
    .plan-plot .plan-ln,.plan-plot .plan-now-text,.plan-plot .plan-bar-label{font-weight:700}
    .plan-plot .plan-unit,.plan-plot .plan-scale,.plan-plot .plan-bar-label{font-size:9px}
    .plan-lane{fill:color-mix(in srgb,var(--primary-color,#0097e0) 7%,var(--card-background-color,#fff))}
    .plan-picked{fill:var(--primary-color,#0c78aa);opacity:.14}.plan-grid{stroke:var(--divider-color,#dae5ec);stroke-dasharray:3 3}
    .plan-rate{fill:#8bbadd}.plan-rate.earlier,.plan-action.earlier{opacity:.55}.plan-pv{stroke:#28805a;fill:#28805a}
    .plan-temperature{stroke:#5463aa;fill:#5463aa}.plan-pv-fill{fill:#399b67;fill-opacity:.16}
    line.plan-pv,line.plan-temperature{stroke-width:1.7}.plan-plot .forecast{stroke-dasharray:3 2}
    .plan-now,.plan-marker{stroke:var(--primary-color,#0c78aa);stroke-width:1.4}.plan-marker{stroke-dasharray:3 3}
    .plan-hit{fill:transparent;cursor:pointer}.plan-plot .plan-bar-label{fill:#182b3c}
    .plan-legend{display:flex;flex-wrap:wrap;gap:5px 12px;color:var(--secondary-text-color);font-size:11px;margin:6px 0}
    .plan-legend span{display:inline-flex;align-items:center;gap:5px}.plan-legend i{display:inline-block;width:12px;height:7px;border-radius:2px;background:#8bbadd}
    .plan-legend :is(.pv,.outside){height:0;border-top:2px dashed #28805a;background:none;border-radius:0}
    .plan-legend .outside{border-color:#5463aa}.plan-legend .measured{border-top-style:solid}
    .plan-hour{display:flex;flex-wrap:wrap;align-items:center;gap:5px 10px;padding:7px;margin-top:6px;border-radius:6px;background:color-mix(in srgb,var(--primary-color,#0097e0) 9%,var(--card-background-color,#fff));font-size:12px}
    .plan-decision{margin-top:9px;padding:8px;border:1px solid var(--divider-color,#dce7f0);border-radius:8px;font-size:12px;overflow-wrap:anywhere}
    .plan-decision h5{font-size:13px;margin:9px 0 2px;color:var(--primary-text-color)}
    .plan-decision p,.plan-decision ul{margin:6px 0}
    .plan-decision ul{padding-inline-start:18px}.plan-decision dl{margin:6px 0}.plan-decision dl div{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px;padding:3px 0;border-bottom:1px solid var(--divider-color,#dce7f0)}
    .plan-decision dl div:last-child{border-bottom:0}.plan-decision dd{margin:0;text-align:end;font-weight:600}.plan-decision dt{color:var(--secondary-text-color);min-width:0}
    .plan-chart p{margin:5px 0 0}.plan-table-block,.plan-legacy{margin-top:12px}
    .plan-table{width:100%;padding:0;border-spacing:0;border-collapse:separate;overflow:hidden;font-size:12px;margin-top:6px}
    .plan-table :is(th,td){text-align:left;padding:7px;border-bottom:1px solid var(--divider-color,#dce7f0);vertical-align:middle}
    .plan-table th{color:var(--secondary-text-color);background:var(--secondary-background-color,#edf3f8);text-transform:uppercase;font-size:10px}
    .plan-table tr:last-child td{border-bottom:0}.plan-table button{background:transparent;border:0;padding:4px 1px;text-decoration:underline;text-underline-offset:2px;white-space:nowrap}
    .plan-table tr.selected{background:color-mix(in srgb,var(--primary-color,#0097e0) 10%,var(--card-background-color,#fff))}
    .plan-status{background:color-mix(in srgb,var(--primary-color,#0097e0) 13%,var(--card-background-color,#fff));padding:3px 7px;border-radius:12px;display:inline-block}
    .plan-status.ask{background:color-mix(in srgb,#edb453 22%,var(--card-background-color,#fff))}
    .plan-status.scheduled{background:color-mix(in srgb,#9a75d5 17%,var(--card-background-color,#fff))}
    .plan-legacy summary{cursor:pointer}
    .plan-narrow .plan-tiles .plan-compact span{font-size:12px}
    .plan-narrow .plan-compact{padding:5px;line-height:1.25}
    .plan-narrow .plan-table thead{display:none}
    .plan-narrow .plan-table tr{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:0 6px;padding:4px;border-bottom:1px solid var(--divider-color,#dce7f0)}
    .plan-narrow .plan-table tr:last-child{border-bottom:0}
    .plan-narrow .plan-table td{border-bottom:0;padding:2px;font-size:11px;overflow-wrap:anywhere}
    .plan-narrow .plan-table td:nth-child(3){grid-column:2 / -1;grid-row:2;color:var(--secondary-text-color)}
    .plan-narrow .plan-table td:nth-child(4){grid-column:3;grid-row:1;max-width:95px}
  `;
  P.plan = { sync, release, prepare, render, normalize, conditionName, style };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
