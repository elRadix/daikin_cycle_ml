/*
 * Daikin Cycle ML — Planner card: the Today tab (#672, v2.0). Part of
 * custom:daikin-planner-card (see daikin-planner-card.js). Pure functions,
 * no DOM: tested under Node.
 *
 * The next recommendation, comfort and energy snapshot come first.
 * Tariffs, measured history, the hourly timeline and yesterday's cost
 * remain available under an opt-in disclosure. Forecasts do not get
 * presented as measurements or as past savings.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const STALE_S = 3600;          // the plan is rebuilt every 15 minutes
  const UPCOMING = 4;
  const C = { cheap: "#43A047", normal: "#90A4AE", expensive: "#E53935", none: "#B0BEC5", actual: "#0097E0", usual: "#90A4AE" };

  /* what an action does to the room, from the plan's own comfort band */
  function comfort(kind, raw, house, T, lang) {
    const M = P.model, band = Array.isArray(house.band_k) ? house.band_k.map(M.num) : null, target = M.num(house.target_c);
    const f = (v) => M.fmt(v, 1, lang);
    if (kind === "preheat" && band && target !== null) return M.fill(T.td.c_up, { k: f(band[1]), to: f(target + band[1]) });
    if (kind === "coast" && band && target !== null) return M.fill(T.td.c_down, { k: f(band[0]), to: f(target - band[0]) });
    if (kind === "solar_boost" && M.num(raw && raw.extra_k) !== null) return M.fill(T.td.c_up_k, { k: f(M.num(raw.extra_k)) });
    if (kind === "dhw_reheat") return T.td.c_dhw;
    return null;
  }

  /* the cheapest (and dearest) window still ahead, by its mean price */
  function windows(m, priceKind, hours, now) {
    const tl = m.tl, out = {};
    for (const kind of ["cheap", "expensive"]) {
      let best = null;
      for (const b of m.bands.filter((x) => x.kind === kind && !x.past && x.end > now)) {
        const ps = tl.price.filter((r) => r.v !== null && r.ts >= b.start && r.ts < b.end).map((r) => r.v);
        if (!ps.length) continue;
        const mean = ps.reduce((s, v) => s + v, 0) / ps.length;
        if (!best || (kind === "cheap" ? mean < best.mean : mean > best.mean)) best = { start: b.start, end: b.end, mean };
      }
      out[kind] = best ? Object.assign(best, { x0: tl.x(best.start), x1: tl.x(best.end) }) : null;
    }
    const first = tl.price[0];
    out.flat = priceKind === "fixed" && first && first.v !== null && tl.price.length === hours
      && tl.price.every((r, i) => r.v === first.v && r.ts === first.ts + i * 3600) ? first.v : null;
    return out;
  }

  const SNAPSHOT = {
    en: ["Room target", "Solar today", "Hot water · measured", "Price, weather and heat pump details", "Next scheduled action", "Hot water", "Your normal tank schedule is unchanged."],
    pl: ["Temperatura zadana", "Słońce dzisiaj", "Ciepła woda · pomiar", "Cena, pogoda i szczegóły pompy ciepła", "Następne zaplanowane działanie", "Ciepła woda", "Zwykły harmonogram zasobnika bez zmian."],
    nl: ["Kamerdoel", "Zon vandaag", "Warm water · gemeten", "Prijs, weer en warmtepompdetails", "Volgende geplande actie", "Warm water", "Je gewone opwarmschema blijft ongewijzigd."],
    fr: ["Consigne de la pièce", "Solaire aujourd’hui", "Eau chaude · mesurée", "Prix, météo et détails de la pompe à chaleur", "Prochaine action programmée", "Eau chaude", "Votre programme habituel d’eau chaude reste inchangé."],
    it: ["Obiettivo ambiente", "Solare oggi", "Acqua calda · misurata", "Prezzi, meteo e dettagli della pompa di calore", "Prossima azione programmata", "Acqua calda", "Il normale programma dell’acqua calda resta invariato."],
    de: ["Raumsollwert", "Solar heute", "Warmwasser · gemessen", "Preise, Wetter und Details der Wärmepumpe", "Nächste geplante Aktion", "Warmwasser", "Der normale Warmwasser-Zeitplan bleibt unverändert."],
  };

  const DASH = {
    en: ["Now", "Heat pump", "Heating", "Hot water", "Defrosting", "Standby", "Cooling", "Live state unavailable", "Room · measured", "Outside · measured", "Weather today", "Rain chance {rain}%", "Awaiting approval", "Suggested · not scheduled", "Next", "Reported by your heat pump"],
    pl: ["Teraz", "Pompa ciepła", "Ogrzewanie", "Ciepła woda", "Odszranianie", "Czuwanie", "Chłodzenie", "Bieżący stan niedostępny", "Pomieszczenie · pomiar", "Na zewnątrz · pomiar", "Pogoda dzisiaj", "Szansa na deszcz {rain}%", "Oczekuje na zgodę", "Sugerowane · niezaplanowane", "Dalej", "Zgłoszone przez pompę ciepła"],
    nl: ["Nu", "Warmtepomp", "Verwarmt", "Warm water", "Ontdooit", "Stand-by", "Koelt", "Actuele status niet beschikbaar", "Kamer · gemeten", "Buiten · gemeten", "Weer vandaag", "{rain}% kans op regen", "Toestemming nodig", "Voorstel · niet ingepland", "Hierna", "Gemeld door je warmtepomp"],
    fr: ["Maintenant", "Pompe à chaleur", "Chauffage", "Eau chaude", "Dégivrage", "En veille", "Refroidissement", "État actuel indisponible", "Pièce · mesurée", "Extérieur · mesuré", "Météo aujourd’hui", "{rain} % de risque de pluie", "En attente d’approbation", "Proposé · non programmé", "Ensuite", "État signalé par votre pompe à chaleur"],
    it: ["Adesso", "Pompa di calore", "Riscaldamento", "Acqua calda", "Sbrinamento", "In attesa", "Raffrescamento", "Stato attuale non disponibile", "Ambiente · misurato", "Esterno · misurato", "Meteo oggi", "Probabilità di pioggia {rain}%", "In attesa di approvazione", "Proposta · non programmata", "A seguire", "Stato rilevato dalla pompa di calore"],
    de: ["Jetzt", "Wärmepumpe", "Heizung", "Warmwasser", "Abtauung", "Bereitschaft", "Kühlung", "Aktueller Status nicht verfügbar", "Raum · gemessen", "Außen · gemessen", "Wetter heute", "Regenwahrscheinlichkeit {rain}%", "Wartet auf Freigabe", "Vorschlag · nicht geplant", "Danach", "Status von der Wärmepumpe erfasst"],
  };

  function liveSummary(m, now) {
    const labels = DASH[m.lang] || DASH.en, cycle = m.hass?.states?.[m.ids.cycle_state];
    const raw = cycle?.attributes?.automation, reported = Date.parse(cycle?.last_reported ?? cycle?.last_updated) / 1000;
    const mapped = cycle?.attributes?.entity_map?.binary_sensor;
    const stateOf = (key) => m.hass?.states?.[mapped?.[key]]?.state;
    const sourceUsable = m.hass?.connected !== false && (!mapped?.source_stale || stateOf("source_stale") === "off");
    // Never use a planned run as live evidence or label a stale detector idle.
    const live = sourceUsable && raw && ["running", "idle"].includes(cycle.state) && Number.isFinite(reported)
      && reported <= now + 30 && now - reported < 300 ? raw : null;
    const mode = live && (live.defrost === true || stateOf("defrost_active") === "on") ? 4
      : live && stateOf("dhw_active") === "on" ? 3 : live?.running === true
      ? ({ heating: 2, dhw: 3, cooling: 6 })[live.mode] ?? 7
      : live?.running === false && cycle.state === "idle" && live.defrost === false ? 5 : 7;
    const number = (v) => typeof v === "number" && Number.isFinite(v) ? v : null;
    return { labels, state: labels[mode], observed: mode !== 7, expires: live ? reported + 300 : null,
      room: number(live?.room_c), target: number(live?.room_setpoint_c), outdoor: number(live?.outdoor_c) };
  }

  function dailyWeather(m) {
    const d = m.planWeather?.today, M = P.model, esc = M.esc;
    const labels = DASH[m.lang] || DASH.en;
    const missing = { en: "No daily forecast available",
    pl: "Brak prognozy dziennej", nl: "Geen dagverwachting beschikbaar",
      fr: "Aucune prévision quotidienne disponible", it: "Previsione giornaliera non disponibile" ,
      de: "Tagesvorhersage nicht verfügbar" };
    const format = (v) => M.fmt(v, 1, m.lang);
    const high = typeof d?.temperature === "number" && Number.isFinite(d.temperature) ? d.temperature : null;
    const low = typeof d?.low === "number" && Number.isFinite(d.low) ? d.low : null;
    const temp = high !== null && low !== null && low <= high ? format(low) + "–" + format(high) + " °C"
      : high !== null ? format(high) + " °C" : low !== null ? format(low) + " °C" : "";
    const rain = typeof d?.rain === "number" && Number.isFinite(d.rain) && d.rain >= 0 && d.rain <= 100
      ? M.fill(labels[11], { rain: M.fmt(d.rain, 0, m.lang) }) : "";
    const condition = typeof d?.condition === "string" && /^[a-z-]+$/.test(d.condition) ? d.condition : "";
    const conditionText = condition && (P.plan?.conditionName?.(m, condition) || m.hass?.localize?.("component.weather.entity_component._.state." + condition) || "");
    const facts = [conditionText, temp, rain].filter(Boolean).join(" · ");
    return `<section class="summary-panel today-weather"><h3>${esc(labels[10])}</h3><div class="summary-row">`
      + `<div><b>${esc(facts || missing[m.lang] || missing.en)}</b>${facts ? `<small>${esc(m.planWeather.label || m.T.src.forecast)}</small>` : ""}</div>`
      + `<button class="btn" type="button" data-tab="plan">${esc(m.T.td.open_plan)}</button></div></section>`;
  }

  function model(m, a, ctx) {
    const M = P.model, T = m.T, td = T.td, lang = m.lang, hhmm = ctx.hhmm, cash = ctx.cash;
    const snapshotNow = M.num(a.now), house = a.house || {}, tl = m.tl;
    const ts = M.num(a.ts) ?? snapshotNow;
    const clockNow = M.num(ctx.ui && ctx.ui.clock) ?? Date.now() / 1000;
    const now = Math.max(snapshotNow ?? clockNow, clockNow);
    const stale = m.hass?.connected === false || ts === null || clockNow - ts > STALE_S || (M.num(a.end) !== null && now >= M.num(a.end));
    const valid = (p) => p.planned && p.start !== null && p.end !== null && p.start < p.end && p.end > now;
    const expired = p => M.actionInputsExpired(tl, p, now);
    const inputsExpired = m.planned.some(p => valid(p) && expired(p)) || !!(m.next && valid(m.next) && expired(m.next));
    const ahead = m.planned.filter((p) => valid(p) && p.start >= now && !expired(p)).sort((x, y) => x.start - y.start);
    const nx = ahead[0] || (m.next && valid(m.next) && m.next.start >= now && !expired(m.next) ? m.next : null);
    const nr = nx && (Array.isArray(a.actions) ? a.actions : []).find((r) => r.kind === nx.kind && M.num(r.start) === nx.start)
      || a.next || null;
    const win = windows(m, a.price_kind, M.num(a.hours), now);
    const ready = house.ok === true && tl.price.some((r) => r.v !== null && r.ts + 3600 > now);
    const decision = stale ? "stale" : nx ? "advice" : !inputsExpired && (win.flat !== null || ready) ? "quiet" : "uncertain";
    const classification = nx ? P.views?.planStatus(m, nx, nr) : null;
    const live = liveSummary(m, clockNow);
    const labels = live.labels;
    const evidence = classification === "forecast" || classification === "scheduled"
      ? P.views.labelsFor(m)[classification] : null;
    const hero = decision === "advice" ? { kind: nx.kind, when: hhmm(nx.start) + "–" + hhmm(nx.end),
      title: nx.title, why: classification === "forecast" ? null : nx.why, saving: nx.saving, evidence,
      basis: nx.basis, comfort: comfort(nx.kind, nr, house, T, lang) } : null;
    // Both Today displays use the same validated live observation. A recent
    // plan snapshot is a separate, explicitly labelled fallback, not a sensor.
    const planRoom = stale ? null : M.num(house.room_c), planTarget = stale ? null : M.num(house.target_c);
    const room = live.room ?? planRoom, target = live.target ?? planTarget;
    const band = Array.isArray(house.band_k) ? house.band_k.map(M.num) : null;
    // A modelled hour is never the active dynamic interval. A verified scalar
    // expires at the actual provider boundary even before the next plan refresh.
    const cur = stale || a.price_kind !== "fixed" ? null : tl.price.find((r) => r.ts <= now && now < r.ts + 3600);
    const scalar = stale ? null : M.currentPrice(a, clockNow);
    const auto = autoTariff(a.tariff_preview, now, stale, lang, ctx.timeZone);
    const quote = scalar ? M.priceAmount(m.hass, lang, scalar) + "/kWh" : null;
    const fallback = !a.price_kind ? auto?.rate : null;
    const sun = tl.solar.find((r) => now !== null && r.ts <= now && now < r.ts + 3600);
    const peak = tl.solar.filter((r) => r.kw !== null && (now === null || r.ts + 3600 > now)).sort((x, y) => y.kw - x.kw)[0];
    const saved = M.num(a.saving_cost);
    const [targetLabel, solarLabel, waterLabel, detailLabel, scheduledLabel, dhwLabel, scheduleExplanation] = SNAPSHOT[lang] || SNAPSHOT.en;
    const schedule = m.waterComfort?.normal;
    const scheduled = schedule && schedule.start >= now && schedule.start < tl.end
      ? { start: schedule.start, label: scheduledLabel, title: hhmm(schedule.start) + " · " + dhwLabel, why: scheduleExplanation } : null;
    const waiting = (m.advice || []).filter((r) => r.status === "open" && r.ask === true
        && Number.isFinite(r.slot_ts) && r.slot_ts >= now && r.slot_ts < tl.end
        && Number.isFinite(r.expires_ts) && r.expires_ts > now).sort((a1, a2) => a1.slot_ts - a2.slot_ts)[0];
    const nextBlock = [
      hero && { start: nx.start, kind: "proposal", value: hero },
      scheduled && { start: scheduled.start, kind: "schedule", value: scheduled },
      waiting && { start: waiting.slot_ts, kind: "approval", value: waiting },
    ].filter(Boolean).sort((x, y) => x.start - y.start || (x.kind === "proposal" ? 1 : y.kind === "proposal" ? -1 : 0))[0];
    const dayHours = (tl.end - tl.start) / 3600;
    const fullSolar = !stale && Number.isInteger(dayHours) && dayHours > 0
      && tl.solar.length === dayHours
      && tl.solar.every((r, i) => r.ts === tl.start + i * 3600 && r.kw !== null && r.kw >= 0);
    const tank = m.waterComfort?.tankTemperature;
    const kpis = [
      { c: "comfort", k: td.k_room, v: room !== null ? M.fmt(room, 1, lang) + " °C" : T.none, sub: room === null ? td.no_room : live.room === null ? td.plan_snapshot : null },
      { c: "target", k: targetLabel, v: target !== null ? M.fmt(target, 1, lang) + " °C" : T.none,
        sub: [target !== null && live.target === null ? td.plan_snapshot : null,
          !stale && band && planTarget !== null && band[0] !== null && band[1] !== null
            ? M.fill(td.band, { lo: M.fmt(planTarget - band[0], 1, lang), hi: M.fmt(planTarget + band[1], 1, lang) }) : null].filter(Boolean).join(" · ") || null },
      fullSolar ? { c: "solar", k: solarLabel, v: M.fmt(tl.solar.reduce((sum, r) => sum + r.kw, 0), 2, lang) + " kWh", sub: T.src.forecast }
        : { c: "solar", k: td.k_solar, v: !stale && sun && sun.kw !== null ? M.fmt(sun.kw, 1, lang) + " kW" : T.none,
          sub: !stale && peak && peak.kw > 0 ? M.fill(td.peak, { kw: M.fmt(peak.kw, 1, lang), t: hhmm(peak.ts) }) + " · " + T.src.forecast
            : !stale && sun && sun.kw !== null ? T.src.forecast : td.no_solar },
    ];
    // Keep a useful fourth tile on installations without a tank. Don't
    // substitute a past tank observation for the current measurement.
    const savingKnown = !stale && !inputsExpired && saved !== null && (saved !== 0 || ready || !!hero);
    const saving = { c: "saving", k: T.saving_today,
      v: savingKnown ? cash(saved) : T.none,
      sub: savingKnown ? T.basis.modelled : td.saving_unknown };
    kpis.push(m.tabs.includes("water") ? { c: "water", k: waterLabel, v: tank || T.none,
      sub: !tank ? m.waterComfort?.reason || null : null } : saving);
    const detailsKpis = [
      { c: "price", k: T.price_now, v: stale ? T.none : quote || (cur && cur.v !== null ? cash(cur.v) + "/kWh" : fallback || T.none),
        sub: stale ? td.price_stale : scalar?.until ? M.fill(td.price_until, { until: M.priceUntil(hhmm, scalar.until) })
          : scalar ? td.price_rate : cur && cur.level ? T.levels[cur.level]
            : cur && cur.v !== null ? (a.price_kind === "fixed" ? td.flat : td.price_rate) : (!a.price_kind && auto?.label) || td.no_price,
        level: cur && cur.level },
    ];
    if (m.tabs.includes("water")) detailsKpis.push(saving);
    const caps = [];
    if (win.cheap) caps.push(M.fill(td.cheapest, { from: hhmm(win.cheap.start), to: hhmm(win.cheap.end), p: cash(win.cheap.mean) }));
    if (win.expensive) caps.push(M.fill(td.dearest, { from: hhmm(win.expensive.start), to: hhmm(win.expensive.end), p: cash(win.expensive.mean) }));
    if (tl.priceMin !== null && tl.priceMin < 0) caps.push(td.negative);
    const later = stale ? [] : ahead.filter((p) => p !== nx);
    const upcoming = later.slice(0, UPCOMING).map((p) => ({ kind: p.kind, t: hhmm(p.start) + "–" + hhmm(p.end), name: T.td.kind[p.kind] || p.kind,
      cost: p.cost, saving: p.cost === null || Math.abs(p.cost) < 0.005 ? null : p.cost > 0 ? cash(p.cost) : "+" + cash(-p.cost) }));
    const tlOpen = !!(ctx.ui && ctx.ui.tl);
    return { hero, scheduled, decision, inputsExpired, savingKnown, kpis, detailsKpis, detailLabel, live, nextBlock, win, caps, auto, tariff: a.tariff_preview, upcoming, nowX: tl.x(now), arrival: arrivalRows(a, hhmm, lang), more: Math.max(0, later.length - UPCOMING), tlOpen,
      scalarExpiry: scalar ? Math.min(a.rolling.start + 1800, scalar.until ?? Infinity) : null,
      selectedHour: ctx.ui && ctx.ui.hour, updated: ts === null ? null : M.fill(td.updated, { t: hhmm(ts) }), stale,
      alt: tl.displayPriceMin === null ? td.no_price : M.fill(td.chart_alt, { lo: cash(tl.displayPriceMin), hi: cash(tl.displayPriceMax),
        cheap: win.cheap ? hhmm(win.cheap.start) + "–" + hhmm(win.cheap.end) : T.none }) };
  }

  /* the day's prices as bars from the zero line (negative prices go below it) */
  function priceChart(m) {
    const M = P.model, tl = m.tl, td = m.today;
    if (tl.displayPriceMin === null) return `<div class="note warn">${M.esc(m.T[M.noPriceKey(m.planAttributes)])}</div>`;
    const W = m.narrow ? 320 : 480, L = 14, R = 14, top = 14, H = 92, base = H - 16, PW = W - L - R;
    const X = (ts) => L + PW * tl.x(ts);
    const lo = Math.min(0, tl.displayPriceMin), hi = Math.max(0, tl.displayPriceMax), span = hi - lo || 1;
    const Y = (v) => top + (hi - v) / span * (base - top);
    let s = `<svg class="pc" viewBox="0 0 ${W} ${H}" role="img" aria-label="${M.esc(td.alt)}">`;
    for (const k of ["cheap", "expensive"]) {
      const w = td.win[k];
      if (!w) continue;
      const x0 = L + w.x0 * PW, x1 = L + w.x1 * PW;
      s += `<rect x="${x0.toFixed(1)}" y="2" width="${Math.max(2, x1 - x0).toFixed(1)}" height="${base - 2}" rx="3" fill="${C[k]}" opacity=".12"/>`
        + `<text class="wl" x="${((x0 + x1) / 2).toFixed(1)}" y="11" fill="${C[k]}">${M.esc(m.T.levels[k])}</text>`;
    }
    const nowX = td.nowX;
    for (const r of tl.displayPrice) {
      if (r.v === null || !Number.isFinite(r.ts)) continue;
      const y0 = Y(Math.max(0, r.v)), y1 = Y(Math.min(0, r.v)), past = nowX !== null && tl.x(r.ts + 3600) <= nowX + 1e-9;
      const x0 = X(r.ts), x1 = X(r.ts + 3600);
      s += `<rect x="${(x0 + 0.6).toFixed(1)}" y="${y0.toFixed(1)}" width="${Math.max(1, x1 - x0 - 1.2).toFixed(1)}" height="${Math.max(1.5, y1 - y0).toFixed(1)}"`
        + ` rx="1.5" fill="${C[r.level || "none"]}" opacity="${past ? 0.35 : 1}"/>`;
    }
    s += `<line class="z" x1="${L}" x2="${W - R}" y1="${Y(0).toFixed(1)}" y2="${Y(0).toFixed(1)}"/>`;
    const step = m.narrow ? 6 : 3;
    for (let i = 0; i < m.hours.length; i += step) {
      const hour = m.hours[i];
      if (Number.isFinite(hour.ts)) s += `<text class="ax" x="${X(hour.ts + 1800).toFixed(1)}" y="${H - 3}">${M.esc(hour.label)}</text>`;
    }
    if (nowX !== null && nowX > 0 && nowX < 1) {
      const x = (L + nowX * PW).toFixed(1);
      s += `<line class="now" x1="${x}" x2="${x}" y1="12" y2="${base}"/>`;
    }
    return s + `</svg>`;
  }

  const ARRIVAL = {
    en: ["Heat-delay preview · advice only", "Modeled room range", "Electrical power"],
    pl: ["Podgląd opóźnienia ogrzewania · tylko zalecenie", "Modelowany zakres temperatury w pomieszczeniu", "Moc elektryczna"],
    nl: ["Warmtevertraging · alleen advies", "Berekend temperatuurbereik", "Elektrisch vermogen"],
    fr: ["Délai de chauffe · conseil uniquement", "Plage de température estimée", "Puissance électrique"],
    it: ["Ritardo termico · solo consiglio", "Intervallo di temperatura stimato", "Potenza elettrica"],
    de: ["Thermische Verzögerung · nur Empfehlung", "Geschätzter Temperaturbereich", "Elektrische Leistung"],
  };

  function arrivalRows(a, hhmm, lang) {
    const M = P.model, d = a.delayed_heat_advice;
    if (!d || d.basis !== "modeled_advice_only"
        || ![d.starts, d.ends, d.room_low_c, d.room_high_c, d.hp_kw].every(Array.isArray)) return null;
    const rows = d.starts.slice(0, 25).flatMap((t, i) => {
      const start = M.num(t), end = M.num(d.ends[i]), low = M.num(d.room_low_c[i]);
      const high = M.num(d.room_high_c[i]), power = M.num(d.hp_kw[i]);
      if ([start, end, low, high, power].includes(null) || start >= end || low > high || power < 0) return [];
      return [[hhmm(start) + "–" + hhmm(end), M.fmt(low, 1, lang) + "–" + M.fmt(high, 1, lang) + " °C",
        M.fmt(power, 2, lang) + " kW"]];
    });
    return rows.length ? { labels: ARRIVAL[lang] || ARRIVAL.en, rows } : null;
  }

  const AUTO = {
    en: ["Auto", "Supplier rate · preview only", "Market rate · not your bill", "Rates unavailable", "Multiple sources: pick your tariff in Settings", "Currency mismatch: pick your tariff in Settings", "Lowest upcoming rate", "Rates through"],
    pl: ["Auto", "Cena sprzedawcy · tylko podgląd", "Cena rynkowa · to nie Twój rachunek", "Ceny niedostępne", "Kilka źródeł: wybierz taryfę w Ustawieniach", "Niezgodna waluta: wybierz taryfę w Ustawieniach", "Najniższa nadchodząca cena", "Ceny do"],
    nl: ["Auto", "Leverancierstarief · alleen ter inzage", "Marktprijs · niet je factuur", "Tarieven niet beschikbaar", "Meerdere bronnen: kies je tarief bij Instellingen", "Andere valuta: kies je tarief bij Instellingen", "Laagste komende tarief", "Tarieven tot"],
    fr: ["Auto", "Tarif fournisseur · aperçu uniquement", "Prix de marché · hors facture", "Tarifs indisponibles", "Plusieurs sources : choisissez votre tarif dans les paramètres", "Devise différente : choisissez votre tarif dans les paramètres", "Prochain tarif le plus bas", "Tarifs jusqu'au"],
    it: ["Auto", "Tariffa del fornitore · solo anteprima", "Prezzo di mercato · non è la bolletta", "Tariffe non disponibili", "Più fonti: scegli la tariffa nelle impostazioni", "Valuta diversa: scegli la tariffa nelle impostazioni", "Tariffa minima in arrivo", "Tariffe fino a"],
    de: ["Auto", "Tarif des Anbieters · nur Vorschau", "Börsenpreis · nicht die Rechnung", "Tarife nicht verfügbar", "Mehrere Quellen: wähle den Tarif in den Einstellungen", "Andere Währung: wähle den Tarif in den Einstellungen", "Nächster niedrigster Tarif", "Tarife bis"],
  };

  const RATE_DETAIL = {
    en: ["Current rate only; no forecast", "Gap in upcoming rates", "Tomorrow’s rates aren’t available yet", "Overlapping rates; no price shown", "VAT included", "VAT excluded", "Tariff settings"],
    pl: ["Tylko obecna cena; brak prognozy", "Luka w nadchodzących cenach", "Jutrzejsze ceny nie są jeszcze dostępne", "Ceny się nakładają; nie pokazano ceny", "Z VAT", "Bez VAT", "Ustawienia taryfy"],
    nl: ["Alleen huidig tarief; geen voorspelling", "Onderbreking in de komende tarieven", "De tarieven voor morgen zijn nog niet beschikbaar", "Overlappende tarieven; geen prijs getoond", "Incl. btw", "Excl. btw", "Tariefinstellingen"],
    fr: ["Tarif actuel uniquement ; pas de prévision", "Interruption dans les prochains tarifs", "Les tarifs de demain ne sont pas encore disponibles", "Tarifs qui se chevauchent ; aucun prix affiché", "TVA incluse", "Hors TVA", "Paramètres du tarif"],
    it: ["Solo tariffa attuale; nessuna previsione", "Interruzione nelle prossime tariffe", "Le tariffe di domani non sono ancora disponibili", "Tariffe sovrapposte; nessun prezzo mostrato", "IVA inclusa", "IVA esclusa", "Impostazioni tariffa"],
    de: ["Nur aktueller Tarif; keine Vorhersage", "Lücke in den kommenden Tarifen", "Die Tarife für morgen sind noch nicht verfügbar", "Überlappende Tarife; kein Preis angezeigt", "inkl. MwSt.", "ohne MwSt.", "Tarifeinstellungen"],
  };

  const CACHE_RATE = {
    en: ["Selected tariff", "Cached rates", "Fresh and cached rates", "oldest refresh"],
    pl: ["Wybrana taryfa", "Zapisane ceny", "Nowe i zapisane ceny", "najstarsze odświeżenie"],
    nl: ["Gekozen tarief", "Bewaarde tarieven", "Nieuwe en bewaarde tarieven", "oudste update"],
    fr: ["Tarif choisi", "Tarifs en cache", "Tarifs récents et en cache", "dernière mise à jour des plus anciens"],
    it: ["Tariffa scelta", "Tariffe in cache", "Tariffe aggiornate e in cache", "aggiornamento più vecchio"],
    de: ["Gewählter Tarif", "Zwischengespeicherte Tarife", "Aktualisierte und zwischengespeicherte Tarife", "ältere Aktualisierung"],
  };

  function autoTariff(a, now, stale, lang, timeZone) {
    if (!a || typeof a !== "object") return null;
    const [mode, retail, market, down, ambiguous, currency, lowest, coverage] = AUTO[lang] || AUTO.en;
    const [scalar, gap, missingTomorrow, overlap, vatIn, vatOut, settings] = RATE_DETAIL[lang] || RATE_DETAIL.en;
    if (a.status === "ambiguous" || a.status === "currency") return { label: a.status === "ambiguous" ? ambiguous : currency, settings };
    if (typeof a.provider !== "string" || !a.provider) return null;
    const [configured, cached, partial, oldest] = CACHE_RATE[lang] || CACHE_RATE.en;
    const source = [a.label_kind === "configured" ? configured : mode, a.provider, ["GB", "BE", "FR", "NL"].includes(a.market) ? a.market : null].filter(Boolean).join(" · ");
    const finite = (v) => typeof v === "number" && Number.isFinite(v);
    if (stale || a.status !== "available" || !finite(a.rate) || !finite(a.expires) || now >= a.expires
        || !["GBP", "EUR"].includes(a.currency)) {
      return { label: source + " · " + (!stale && a.reason === "overlap" ? overlap : down), settings };
    }
    const price = (x) => new Intl.NumberFormat(lang, {
      style: "currency", currency: a.currency, maximumFractionDigits: 4,
    }).format(x) + "/kWh";
    const tf = { weekday: "short", hour: "2-digit", minute: "2-digit" };
    let formatter;
    try { formatter = new Intl.DateTimeFormat(lang, { ...tf, timeZone }); }
    catch { formatter = new Intl.DateTimeFormat(lang, { ...tf, timeZone: "UTC" }); }
    const time = (ts) => formatter.format(new Date(ts * 1000));
    const freshness = a.freshness || {};
    const cache = freshness.status === "cached" ? cached : freshness.status === "partial" ? partial : null;
    const cacheAge = cache && finite(freshness.updated_ts) ? oldest + ": " + time(freshness.updated_ts) : null;
    const cheapest = a.cheapest;
    const only = a.coverage === "current_only";
    const bound = !only && finite(a.through) && a.through >= a.expires ? a.through : null;
    const upcoming = bound !== null && cheapest && finite(cheapest.rate) && finite(cheapest.start) && finite(cheapest.end)
      && cheapest.start >= now && cheapest.start < cheapest.end && cheapest.end <= bound;
    return {
      rate: price(a.rate),
      label: [source, cache, a.basis === "retail" ? retail : a.basis === "configured" ? null : market, a.vat_basis === "included" ? vatIn : a.vat_basis === "excluded" ? vatOut : null].filter(Boolean).join(" · "),
      through: bound !== null ? coverage + " " + time(bound) : null,
      cheapest: upcoming ? lowest + ": " + time(cheapest.start) + " · " + price(cheapest.rate) : null,
      note: [cacheAge, only ? scalar : null, a.coverage === "gap" ? gap : null,
        !only && a.tomorrow_available === false ? missingTomorrow : null].filter(Boolean).join(" · "),
      settings,
    };
  }

  const SAVED_CHART = {
    en: "Published prices today · includes saved rates",
    pl: "Dzisiejsze opublikowane ceny · obejmuje zapisane",
    nl: "Gepubliceerde prijzen vandaag · inclusief bewaarde tarieven",
    fr: "Prix publiés aujourd’hui · inclut les tarifs en cache",
    it: "Prezzi pubblicati oggi · include tariffe in cache",
    de: "Heute veröffentlichte Preise · inkl. zwischengespeicherter Tarife",
  };

  // Use exact provider intervals, including the short ones. Keep this separate
  // from the model's price lane, calculated savings and suggested actions.
  function savedPriceChart(m) {
    const M = P.model, f = m.today.tariff, tl = m.tl;
    if (m.today.stale || !f || !Array.isArray(f.published_slots)
        || !["cached", "partial"].includes(f.freshness?.status)
        || !["GBP", "EUR"].includes(f.currency) || !(tl.end > tl.start)) return "";
    const rows = f.published_slots.slice(0, 204).filter((r) => Array.isArray(r) && r.length === 3
      && r.every(Number.isFinite) && r[0] < r[1] && r[0] < tl.end && r[1] > tl.start);
    if (!rows.length) return "";
    const rates = rows.map((r) => r[2]), low = Math.min(0, ...rates), high = Math.max(0, ...rates);
    const W = m.narrow ? 320 : 480, L = 14, PW = W - 28;
    const X = (t) => L + PW * tl.x(t);
    const Y = (v) => 12 + 62 * (high - v) / (high - low || 1);
    const now = m.today.nowX;
    const mark = SAVED_CHART[m.lang] || SAVED_CHART.en;
    const fmt = new Intl.NumberFormat(m.lang, { style: "currency", currency: f.currency, maximumFractionDigits: 4 });
    let s = `<section class="sect today-prices"><div class="sh"><h4>${M.esc(mark)}</h4></div>`
      + `<svg class="pc" viewBox="0 0 ${W} 92" role="img" aria-label="${M.esc(mark)}">`;
    for (const [a, b, v] of rows) {
      const x0 = X(a), x1 = X(b), top = Math.min(Y(0), Y(v));
      s += `<rect x="${x0.toFixed(1)}" width="${(x1 - x0).toFixed(1)}" y="${top.toFixed(1)}"`
        + ` height="${Math.max(1.5, Math.abs(Y(v) - Y(0))).toFixed(1)}" fill="${C.none}" opacity="${tl.x(b) <= now ? ".45" : ".9"}">`
        + `<title>${M.esc(m.hhmm(Math.max(a, tl.start)) + "–" + m.hhmm(Math.min(b, tl.end)) + " · " + fmt.format(v) + "/kWh")}</title></rect>`;
    }
    for (let i = 0; i < m.hours.length; i += m.narrow ? 6 : 3) {
      s += `<text class="ax" x="${X(tl.start + 3600 * i).toFixed(1)}" y="89">${M.esc(m.hours[i].label)}</text>`;
    }
    if (now !== null && now > 0 && now < 1) {
      s += `<line class="now" x1="${L + PW * now}" x2="${L + PW * now}" y1="10" y2="76"/>`;
    }
    return s + "</svg></section>";
  }

  const STEADY = {
    en: ["Heat storage is still learning. A provisional heat-demand estimate is available for the covered period: {heat} kWh. This is not an optimized plan or a comfort guarantee.", "See estimate and coverage"],
    nl: ["Warmteopslag wordt nog geleerd. Voor de beschikbare periode is er een voorlopige warmtevraag: {heat} kWh. Dit is geen optimalisatieplan of comfortgarantie.", "Bekijk schatting en dekking"],
    fr: ["Le stockage thermique est encore en apprentissage. Une estimation provisoire du besoin de chaleur est disponible pour la période couverte : {heat} kWh. Ce n’est ni un plan optimisé ni une garantie de confort.", "Voir l’estimation et la couverture"],
    it: ["L’accumulo termico è ancora in apprendimento. Per il periodo coperto è disponibile una stima provvisoria del fabbisogno di calore: {heat} kWh. Non è un piano ottimizzato né una garanzia di comfort.", "Vedi stima e copertura"],
    de: ["Die Wärmespeicherung wird noch gelernt. Für den abgedeckten Zeitraum gibt es eine vorläufige Wärmebedarfsschätzung: {heat} kWh. Dies ist kein optimierter Plan und keine Komfortgarantie.", "Schätzung und Abdeckung ansehen"],
    pl: ["Magazynowanie ciepła jest nadal uczone. Dla okresu z dostępnymi danymi oszacowano zapotrzebowanie na ciepło: {heat} kWh. Nie jest to zoptymalizowany plan ani gwarancja komfortu.", "Zobacz szacunek i zakres danych"],
  };

  function steadyNote(m) {
    const d = m.planAttributes?.house_demand, {esc,fmt,fill} = P.model, w = STEADY[m.lang] || STEADY.en;
    const weather = m.planAttributes?.input_freshness?.weather;
    if (m.today?.stale || d?.basis !== "steady_heat_advice_only" || d.solar_gains_included !== false
      || !Number.isFinite(d.heat_kwh) || d.heat_kwh < 0 || !Number.isFinite(d.start)
      || !Number.isFinite(d.end) || d.end <= d.start || d.end <= m.waterClock || d.start < m.tl.start || d.end > m.tl.end
      || weather?.status === "unavailable"
      || (["cached", "partial"].includes(weather?.status) && (!Number.isFinite(weather.covered_until_ts) || weather.covered_until_ts < d.end))
      || !Number.isFinite(d.hours) || Math.abs(d.hours-(d.end-d.start)/3600) > .02) return "";
    return `<div class="note today-house-waiting" data-today-steady-heat>${esc(fill(w[0],{heat:fmt(d.heat_kwh,1,m.lang)}))}
      <button type="button" class="btn" data-tab="plan" data-plan-day="today">${esc(w[1])}</button></div>`;
  }

  function render(m) {
    const M = P.model, R = P.render, td = m.today, T = m.T, esc = M.esc;
    const native = R.nativePresentation(m);
    const l = td.live, labels = l.labels, fmt = (v) => v === null ? T.none : M.fmt(v, 1, m.lang) + " °C";
    const tile = (key, value, sub = "") => `<div class="summary-tile"><small>${esc(key)}</small><b>${esc(value)}</b>${sub ? `<small>${esc(sub)}</small>` : ""}</div>`;
    let h = `<section class="summary-panel today-now"><div class="summary-head"><h3>${esc(labels[0])}</h3>`
      + `<span class="summary-badge">${esc(native.label)}</span></div><div class="summary-kpis">`
      + tile(labels[1], l.state, l.observed ? labels[15] : "") + tile(labels[8], fmt(l.room))
      + tile((SNAPSHOT[m.lang] || SNAPSHOT.en)[0], fmt(l.target)) + tile(labels[9], fmt(l.outdoor))
      + `</div></section>`;
    const next = td.nextBlock;
    const nextHeading = `<h3 class="today-next-heading">${esc(labels[14])}</h3>`;
    if (next?.kind === "proposal") {
      const row = next.value;
      h += `<section class="summary-panel hero today-summary k-${row.kind}" aria-label="${esc(T.td.next_head)}">${nextHeading}<div class="hk">${esc(row.evidence || T.td.next_head)} · ${esc(row.when)}</div>`
        + `<h4 class="hv">${esc(row.title)}</h4>` + (row.why ? `<div class="hw">${esc(row.why)}</div>` : "")
        + (!row.evidence ? `<span class="summary-badge status-open">${esc(labels[13])}</span>` : "")
        + `<div class="hm2">` + (row.saving ? `<span class="sv">${esc(row.saving)}${row.basis ? " · " + esc(row.basis) : ""}</span>` : "")
        + (row.comfort ? `<span class="cf">${esc(row.comfort)}</span>` : "") + `</div></section>`;
    } else {
      const waiting = next?.kind === "approval" ? next.value : null;
      const schedule = next?.kind === "schedule" ? next.value : null;
      const title = waiting ? m.hhmm(waiting.slot_ts) + " · " + waiting.action : schedule?.title
        || (td.stale ? T.td.stale_title : td.decision === "uncertain" ? T.td.unknown_title : T.nothing_next);
      const why = waiting ? waiting.why : schedule?.why || (td.stale ? T.td.stale_explain : td.decision === "uncertain" ? T.td.unknown_explain
        : td.win.flat !== null ? T.td.flat_explain : T.td.quiet_explain);
      h += `<section class="summary-panel hero today-summary decision-${td.decision}">${nextHeading}<div class="hk">${esc(waiting ? labels[12] : schedule?.label || T.td.next_head)}</div>`
        + `<h4 class="hv">${esc(title)}</h4>` + (why ? `<div class="hw">${esc(why)}</div>` : "")
        + (waiting ? `<button class="btn" type="button" data-tab="advice">${esc(T.tabs.advice)}</button>` : "") + "</section>";
    }
    const houseWaiting = m.notes.find((n) => n.kind === "house_waiting");
    if (houseWaiting) h += steadyNote(m) || `<div class="note today-house-waiting">${esc(houseWaiting.text)}</div>`;
    h += dailyWeather(m);
    const kpis = (items, flavor) => `<div class="kpis ${flavor}">` + items.map((k) =>
      `<div class="kpi c-${k.c}${k.level ? " lv-" + k.level : ""}"><div class="tk">${esc(k.k)}</div>`
      + `<div class="tv">${esc(k.v)}</div>` + (k.sub ? `<div class="ts">${esc(k.sub)}</div>` : "") + `</div>`).join("") + `</div>`;
    const warning = m.notes.find((n) => n.cls === "warn");
    if (warning && !m.powerLimitBlocked) h += `<div class="note warn today-priority-warning">${esc(warning.text)}</div>`;
    h += `<details class="tlx"${td.tlOpen ? " open" : ""}><summary data-act="tl" aria-expanded="${td.tlOpen}">${esc(td.detailLabel)}</summary><div>`
      + kpis(td.kpis, "today-kpis");
    if (td.upcoming.length) {
      h += `<section class="sect today-up"><div class="sh"><h4>${esc(T.td.up_head)}</h4>`
        + `<button type="button" class="x btn" data-tab="plan">${esc(T.td.open_plan)}</button></div><div class="up">`
        + td.upcoming.map((u) => `<div class="ur k-${u.kind}"><span class="t">${esc(u.t)}</span>`
          + `<span class="n">${esc(u.name)}</span><span class="s${u.cost !== null && u.cost < 0 ? " neg" : ""}">${esc(u.saving || "")}</span></div>`).join("")
        + `</div>` + (td.more ? `<div class="muted">${esc(M.fill(T.td.more, { n: td.more }))}</div>` : "") + `</section>`;
    }
    h += kpis(td.detailsKpis, "today-detail-kpis");
    const savedPrices = savedPriceChart(m);
    if (td.auto && !m.tl.historicalPrices && (m.tl.priceMin === null || savedPrices)) {
      h += savedPrices;
      const summary = [td.auto.cheapest, td.auto.through, td.auto.note].filter(Boolean).join(" · ");
      if (summary) h += `<p class="tariff-summary">${esc(summary)}</p>`;
      if (td.auto.settings) h += `<button type="button" class="x btn" data-tab="settings">${esc(td.auto.settings)}</button>`;
    } else h += td.win.flat !== null
      ? `<p class="tariff-summary">${esc(M.fill(T.td.flat_all, { p: m.cash(td.win.flat) }))}</p>`
      : `<section class="sect today-prices"><div class="sh"><h4>${esc(T.td.price_head)}</h4></div>${priceChart(m)}`
        + td.caps.map((c) => `<div class="muted">${esc(c)}</div>`).join("") + `</section>`;
    h += `<h4>${esc(T.td.tl_head)}</h4><div class="chart">${R.timelineSvg(m)}</div>${R.legend(m)}${hourPicker(m)}${R.hourBox(m)}`;
    h += costBars(m);
    h += R.notes({ ...m, notes: m.notes.filter((n) => n !== houseWaiting && (n !== warning || m.powerLimitBlocked)) });
    if (m.tabs.includes("control")) h += `<button class="btn" type="button" data-tab="control">${esc(native.owner)}</button>`;
    h += "</div></details>";
    if (td.arrival && !td.stale) {
      const [heading, temperature, power] = td.arrival.labels;
      h += `<details class="tlx"><summary>${esc(heading)}</summary><div class="up">`
        + td.arrival.rows.map(([time, range, kw]) => `<div class="ur"><span class="t">${esc(time)}</span>`
          + `<span class="n" title="${esc(temperature)}">${esc(range)}</span>`
          + `<span class="s" title="${esc(power)}">${esc(kw)}</span></div>`).join("") + `</div></details>`;
    }
    return h;
  }

  function hourPicker(m) {
    const esc = P.model.esc, label = m.T.td.pick_hour, selected = m.today.selectedHour;
    const counts = new Map(), seen = new Map();
    for (const h of m.hours) counts.set(h.label, (counts.get(h.label) || 0) + 1);
    const options = m.hours.map((h) => {
      const n = (seen.get(h.label) || 0) + 1;
      seen.set(h.label, n);
      return `<option value="${h.i}"${selected === h.i ? " selected" : ""}>${esc(h.label)}${counts.get(h.label) > 1 ? " (" + n + ")" : ""}</option>`;
    }).join("");
    return options ? `<label class="hour-picker"><span>${esc(label)}</span><select data-plan-hour>
      <option value=""${selected == null ? " selected" : ""}>${esc(m.T.none)}</option>${options}</select></label>` : "";
  }

  /* #643: yesterday's measured cost against the same kWh at the usual hours, on one scale */
  function costBars(m) {
    const M = P.model, c = m.cost, T = m.T, esc = M.esc;
    if (!c) return "";
    let bars = "";
    if (c.actual !== null && c.normal !== null && c.actual >= 0 && c.normal >= 0) {
      const top = Math.max(c.actual, c.normal) || 1;
      const bar = (k, v, col) => `<span>${esc(T.td[k])}</span><span class="bar"><i style="width:${(v / top * 100).toFixed(1)}%;background:${col}"></i></span><b>${esc(m.cash(v))}</b>`;
      bars = `<div class="cb">${bar("actual", c.actual, C.actual)}${bar("usual", c.normal, C.usual)}</div>`;
    }
    const details = P.render.cost(m) + `<div class="muted">${esc(T.td.cost_basis)}</div>`;
    return `<section class="sect"><div class="sh"><h4>${esc(T.td.cost_head)}</h4></div>`
      + (bars ? bars + `<details class="tlx cost-details" data-plan-cost${m.costDetailsOpen ? " open" : ""}>`
        + `<summary>${esc(T.td.cost_det)}</summary><div>${details}</div></details>` : details)
      + `</section>`;
  }

  P.today = { STALE_S, model, render, priceChart, costBars, comfort, windows };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
