/*
 * Daikin Cycle ML — Reports card: entities, the service request and the
 * view model of one period report. Part of custom:daikin-reports-card (see
 * daikin-reports-card.js). Pure functions, no DOM: tested under Node.
 *
 * The report comes from the service daikin_cycle_ml.get_report (#508):
 * the period's figures, the comparison with the previous period or the
 * same period last year (deltas, weather-matched COP, verdicts), the trend,
 * the last periods and the days of the period. Nothing is read from large
 * state attributes (R401).
 */
(function () {
  "use strict";

  const P = (window.DaikinReportsCardParts = window.DaikinReportsCardParts || {});
  const DOMAIN = "daikin_cycle_ml";
  const LANGS = ["en", "nl", "fr", "it", "de", "pl"];
  const TYPES = ["day", "week", "month", "year", "season", "range"];
  const MODES = ["all", "heating", "dhw", "cooling"];
  const AGAINST = ["previous", "last_year", "none"];
  const TABS = ["overview", "energy", "temps", "cycling", "events", "forecast", "savings", "solar", "compare"];
  const HISTORY = 12;
  const POINTS = ["quality_mean", "buh_share_pct"];
  const ABSOLUTE = ["°C", "%"];   /* #1557: a percentage of these says nothing: show the difference */
  const SUFFIX = {
    last_month_report: ["last_month_report", "rapport_vorige_maand", "rapport_du_mois_dernier", "report_mese_scorso", "bericht_fur_den_vormonat", "raport_za_poprzedni_miesiac"],
    hp_specs: ["hp_specs", "wp_specs", "caracteristiques_de_la_pac", "specifiche_pdc", "technische_daten_der_warmepumpe", "dane_techniczne_pompy_ciepla"],
    cycle_state: ["cycle_state", "cyclus_status", "etat_du_cycle", "stato_ciclo", "taktstatus", "stan_cyklu"],
    heat_forecast: ["heat_forecast", "warmtevraag_prognose", "prevision_de_chauffage", "previsione_riscaldamento", "warmebedarfsprognose", "prognoza_zapotrzebowania_na_cieplo"],
    savings: ["savings", "besparing", "economies", "risparmio", "einsparung", "oszczednosci"],
    solar: ["solar", "zonne_aandeel", "part_solaire", "quota_solare", "energia_sloneczna"],
    heat_source_cost: ["heat_source_cost", "kosten_warmtebron", "cout_de_la_source_de_chaleur", "costo_della_fonte_di_calore", "kosten_der_warmequelle", "koszt_zrodla_ciepla"],
  };
  /* tiles of the overview: metric, unit, decimals */
  const TILES = [["cop", "", 2], ["el_kwh", "kwh", 0], ["th_kwh", "kwh", 0], ["runtime_h", "h", 0],
    ["cycles", "", 0], ["quality_mean", "", 0]];
  /* rows of the Compare tab (metric, unit, decimals) */
  const ROWS = [["cop", "", 2], ["cop_matched", "", 2], ["el_kwh", "kwh", 1], ["th_kwh", "kwh", 1], ["el_per_dd", "kwh", 3],
    ["runtime_h", "h", 1], ["cycles", "", 0], ["run_mean_min", "min", 0], ["starts_per_h", "", 2], ["quality_mean", "", 0],
    ["lwt_mean", "°C", 1], ["return_mean", "°C", 1], ["dt_mean", "K", 1], ["flow_mean", "l/min", 1], ["outdoor_mean", "°C", 1],
    ["dd", "", 0], ["buh_min", "min", 0], ["buh_share_pct", "%", 1], ["defrost_count", "", 0], ["alerts_total", "", 0],
    ["ml_anomalies", "", 0], ["ua_w_k", "W/K", 0], ["el_delta_pct", "%", 1], ["forecast_wape_pct", "%", 1]];

  const esc = (s) => String(s === undefined || s === null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const num = (v) => {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
    const x = typeof v === "number" ? v : parseFloat(String(v));
    return isFinite(x) ? x : null;
  };

  function pickLang(hass, config, csAttrs) {
    const ov = String((config && config.language) || "").toLowerCase();
    if (LANGS.includes(ov)) return ov;
    const ha = String((hass && ((hass.locale && hass.locale.language) || hass.language)) || "").toLowerCase().slice(0, 2);
    if (LANGS.includes(ha)) return ha;
    const cl = String((csAttrs && csAttrs.configured_language) || "").toLowerCase();
    return LANGS.includes(cl) ? cl : "en";
  }

  /* role -> entity_id: registry (translation_key, optional device) first,
     then the object-id suffix in en / nl / fr; one device, never a mix. */
  function resolveEntities(hass, config) {
    const out = {};
    const states = (hass && hass.states) || {};
    const ents = (hass && hass.entities) || {};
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
        if (!e || e.disabled_by || e.platform !== DOMAIN || e.translation_key !== role || id.indexOf("sensor.") !== 0 || !states[id]) continue;
        if (dev && e.device_id !== dev) continue;
        found = id; break;
      }
      if (!found && !dev) {
        const ids = Object.keys(states).filter((i) => i.indexOf("sensor.") === 0 && !ents[i]?.disabled_by);
        for (const sfx of SUFFIX[role]) {
          found = (prefix && ids.find((i) => i === "sensor." + prefix + "_" + sfx))
            || (prefix ? null : ids.find((i) => i.indexOf(DOMAIN) !== -1 && i.endsWith("_" + sfx)) || ids.find((i) => i.endsWith("_" + sfx))) || null;
          if (found) { if (!prefix) prefix = found.slice(7, found.length - sfx.length - 1); break; }
        }
      }
      out[role] = found;
    }
    return out;
  }

  function entryOf(hass, ids) {
    const entries = new Set();
    for (const id of Object.values(ids || {})) {
      const e = id && hass?.entities?.[id];
      const d = e?.device_id && hass?.devices?.[e.device_id];
      // A shared device may have config entries from several integrations.
      // Use the owning entity's entry; a device fallback must be unambiguous.
      const idOf = e?.config_entry_id || d?.config_entry_id;
      if (typeof idOf === "string" && idOf) entries.add(idOf);
      else if (Array.isArray(d?.config_entries) && d.config_entries.length === 1
          && typeof d.config_entries[0] === "string" && d.config_entries[0]) entries.add(d.config_entries[0]);
    }
    return entries.size === 1 ? [...entries][0] : null;
  }

  /* the UI state with the card's defaults filled in */
  function uiState(config, ui) {
    const c = config || {}, u = ui || {};
    const pick = (v, list, d) => (list.includes(v) ? v : d);
    return {
      type: pick(u.type || c.period_type, TYPES, "month"),
      mode: pick(u.mode || c.mode, MODES, "all"),
      against: pick(u.against || c.compare, AGAINST, "previous"),
      tab: pick(u.tab || c.default_tab, TABS, "overview"),
      key: u.key || null,
      /* the date range: any dates, by default the last 7 days to yesterday */
      start: u.start || null, end: u.end || null,
    };
  }

  function timeZoneOf(hass) {
    const zone = hass && hass.config && hass.config.time_zone;
    if (typeof zone !== "string" || !zone) return undefined;
    try { return new Intl.DateTimeFormat("en", { timeZone: zone }).resolvedOptions().timeZone; }
    catch (e) { return undefined; }
  }

  /* Find the HA civil date first; shifting an epoch by 24 h crosses DST. */
  function isoDay(n, now = Date.now(), timeZone) {
    const d = new Date(now);
    let year = d.getFullYear(), month = d.getMonth() + 1, day = d.getDate();
    if (timeZone) {
      const dtf = new Intl.DateTimeFormat("en", { timeZone, year: "numeric", month: "numeric", day: "numeric" });
      const parts = Object.fromEntries(dtf.formatToParts(d).map(({ type, value }) => [type, value]));
      year = Number(parts.year); month = Number(parts.month); day = Number(parts.day);
    }
    return new Date(Date.UTC(year, month - 1, day - n)).toISOString().slice(0, 10);
  }
  function rangeOf(s, now = Date.now(), timeZone) {
    let a = s.start || isoDay(7, now, timeZone), b = s.end || isoDay(1, now, timeZone);
    if (b < a) [a, b] = [b, a];
    return [a, b];
  }

  /* service data for get_report */
  function request(entryId, config, ui, hass, now = Date.now()) {
    const s = uiState(config, ui);
    const data = { period_type: s.type, mode: s.mode, compare: s.against, history: HISTORY, include_days: true };
    if (s.type === "range") [data.start, data.end] = rangeOf(s, now, timeZoneOf(hass));
    else if (s.key) data.period = s.key;
    if (entryId) data.entry_id = entryId;
    return data;
  }

  function fill(tpl, vars) {
    return String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] !== undefined ? vars[k] : m));
  }

  function civilDate(key) {
    if (typeof key !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(key)) return null;
    const d = new Date(key + "T12:00:00Z");
    return Number.isFinite(d.getTime()) && d.toISOString().slice(0, 10) === key ? d : null;
  }

  /* human period name: "Week 48 · 2026", "November 2026", "2026", "2026/27" */
  function periodLabel(type, key, lang, T) {
    if (!key) return "";
    if (type === "range") {
      /* "1 Nov – 28 Nov 2026" */
      const [a, b] = String(key).split("..");
      const dd = (k, o) => { const date = civilDate(k);
        try { return date ? new Intl.DateTimeFormat(lang, Object.assign({ day: "numeric", month: "short", timeZone: "UTC" }, o)).format(date) : String(k); } catch (e) { return String(k); } };
      return a === b ? dd(a, { year: "numeric", weekday: "short" }) : dd(a, a.slice(0, 4) === String(b).slice(0, 4) ? {} : { year: "numeric" }) + " – " + dd(b, { year: "numeric" });
    }
    if (type === "day") {
      const date = civilDate(key);
      if (!date) return String(key);
      try {
        const s = new Intl.DateTimeFormat(lang, { weekday: "short", day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })
          .format(date);
        return s.charAt(0).toUpperCase() + s.slice(1);
      } catch (e) { return String(key); }
    }
    if (type === "week") {
      const [y, w] = String(key).split("-W");
      return fill(T.week_n, { n: Number(w) }) + " · " + y;
    }
    if (type === "month") {
      const date = civilDate(String(key) + "-15");
      if (!date) return String(key);
      try {
        const s = new Intl.DateTimeFormat(lang, { month: "long", year: "numeric", timeZone: "UTC" }).format(date);
        return s.charAt(0).toUpperCase() + s.slice(1);
      } catch (e) { return key; }
    }
    return String(key);
  }

  function step(available, key, dir) {
    /* available is newest first: "earlier" moves down the list */
    const i = (available || []).indexOf(key);
    if (i < 0) return null;
    const j = dir < 0 ? i + 1 : i - 1;
    return j >= 0 && j < available.length ? available[j] : null;
  }

  function buildModel(hass, config, ui, resp) {
    const ids = resolveEntities(hass, config);
    const st = (role) => {
      const entity = (ids[role] && hass.states[ids[role]]) || null;
      return entity?.state === "unavailable" ? null : entity;
    };
    const at = (role) => (st(role) && st(role).attributes) || {};
    const lang = pickLang(hass, config, at("cycle_state"));
    const T = (P.i18n && (P.i18n[lang] || P.i18n.en)) || {};
    const s = uiState(config, ui);
    const specs = at("hp_specs");
    const now = Date.now(), timeZone = timeZoneOf(hass);
    const m = {
      lang, T, ids, ui: s, now, timeZone, ok: !!ids.last_month_report, entryId: entryOf(hass, { last_month_report: ids.last_month_report }),
      model: specs.model ? String(specs.model).toUpperCase() : "",
      offline: hass.connected === false, loading: !!(ui && ui.loading), error: (ui && ui.error) || "", resp: resp || null,
      tabs: TABS, types: TYPES, modes: MODES, againsts: AGAINST,
    };
    const r = resp || {};
    m.available = Array.isArray(r.available) ? r.available : [];
    m.key = r.key || s.key || null;
    m.found = !!r.found;
    /* label from the response's own type: a slow reply to an older request
       never shows a month key as a week */
    m.ptype = r.period_type || s.type;
    m.label = periodLabel(m.ptype, m.key, lang, T);
    m.prevKey = step(m.available, m.key, -1);
    m.nextKey = step(m.available, m.key, 1);
    if (!m.found) return m;
    const data = r.data || {}, der = r.derived || {}, cmp = r.compare || {}, metrics = cmp.metrics || {};
    const val = (k) => (num(der[k]) !== null ? num(der[k]) : num(data[k]));
    m.data = data;
    m.finalised = !!r.finalised;
    m.partial = !!cmp.partial && !!(r.reference && r.reference.found);
    const coverage = num(data.coverage_days), n = num(data.n_days_recorded), days = num(data.n_days);
    /* Match report_compare.is_partial. Only combined coverage is exposed by
       the service; missing coverage cannot locate the incomplete side. */
    m.running = !!cmp.running;
    m.comparisonNote = m.running ? T.open : m.partial
      ? coverage === null ? T.partial : coverage >= 0.8 ? T.partial_ref
        : n !== null && n >= 0 && days !== null && n < days ? fill(T.partial_current_days, { n, d: days })
        : T.partial_current
      : T.ungraded;
    m.refKey = r.reference && r.reference.key;
    m.refFound = !!(r.reference && r.reference.found);
    m.refLabel = periodLabel(m.ptype, m.refKey, lang, T);
    m.verdicts = cmp.verdicts || {};
    m.overall = m.refFound ? (m.verdicts.overall || null) : null;
    const d = (k) => metrics[k] || {};
    m.tiles = TILES.map(([k, unit, dec]) => ({
      k, unit, dec, value: val(k), ref: num(d(k).ref), delta: num(d(k).delta), pct: num(d(k).delta_pct),
    }));
    m.rows = ROWS.map(([k, unit, dec]) => ({
      k, unit, dec, value: k === "cop_matched" ? num(d(k).cur) : val(k), ref: num(d(k).ref),
      delta: num(d(k).delta), pct: ABSOLUTE.includes(unit) ? null : num(d(k).delta_pct),
    })).filter((row) => row.value !== null || row.ref !== null);
    /* the COP verdict is judged on the weather-matched COP when there is one */
    const judgedOn = (k) => (k === "cop" && metrics.cop_matched ? "cop_matched" : k);
    m.judged = Object.keys(m.verdicts).filter((k) => k !== "overall")
      .map((k) => ({ k, v: m.verdicts[k], delta: num(d(judgedOn(k)).delta),
        /* quality and the backup-heater share are judged in points, not % */
        pct: POINTS.includes(k) ? null : num(d(judgedOn(k)).delta_pct) }));
    m.trend = r.trend || {};
    m.history = Array.isArray(r.history) ? r.history : [];
    m.days = Array.isArray(r.days) ? r.days : [];
    m.hours = Array.isArray(r.hours) ? r.hours : [];   /* day reports (#542) */
    m.byMode = r.by_mode || {};
    /* #547: heat loss, expected and forecast electricity (whole-day rows) */
    m.expect = data.expect && typeof data.expect === "object" ? data.expect : null;
    /* no weather entity, or one that could not be read: the Forecast tab asks for one */
    const hf = st("heat_forecast"), fa = at("heat_forecast");
    m.wx = !hf ? null : !fa.weather_entity ? { k: "none" } : fa.weather_error ? { k: "err", e: String(fa.weather_entity) } : null;
    m.scheme = r.scheme || "";
    /* #639: the period's savings (get_report), each day's block, and the
       frozen baseline + the total since it from the savings sensor */
    const sva = at("savings");
    m.sv = { period: data.savings && typeof data.savings === "object" ? data.savings : null,
      days: m.days.map((x) => (x.savings && typeof x.savings === "object" ? x.savings : null)),
      base: sva.baseline && typeof sva.baseline === "object" ? sva.baseline : null,
      since: (sva.periods && sva.periods.since_freeze) || null };
    /* #641: the period's green share (get_report) and each day's block; today's
       plan, the forecast learning and the missed-solar advice from the solar sensor */
    const soa = at("solar"), obj = (v) => (v && typeof v === "object" ? v : null), spl = obj(soa.plan);
    m.so = { period: obj(data.solar), days: m.days.map((x) => obj(x.solar)), sensor: !!st("solar"), reason: soa.reason || null,
      mode: soa.mode || null, forecast: spl && spl.forecast_kwh, forecastHours: spl?.forecast_hours, dayHours: spl?.day_hours,
      plan: spl && (obj(spl.plan) || (spl.reason === "no_forecast" ? { reason: spl.reason } : null)), learning: spl && obj(spl.learning), missed: obj(soa.missed) };
    /* #644 PR 2 (hybrids): heat pump or boiler, by the cost of heat */
    const hsa = at("heat_source_cost"), hper = obj(hsa.periods) || {};
    const currency = hass.config?.currency, period = obj(hper[s.type]) || obj(hper.month);
    const proven = (v) => !!v && /^[A-Z]{3}$/.test(v.currency || "") && v.currency === currency;
    const hybridNow = proven(hsa.now) ? {...hsa.now, advice: proven(hsa.now.advice) ? hsa.now.advice : null} : null;
    m.hs = !st("heat_source_cost") ? null : { reason: hsa.reason || null, now: hybridNow, eta: hsa.eta_source || null,
      currencyUnverified: hsa.currency_unverified === true || (!!hsa.now?.cheaper && !hybridNow),
      currencyExcluded: proven(period) ? period.days_unpriced_currency || 0 : (period?.days || period?.days_unpriced_currency || 0),
      period: proven(period) ? period : null, ptype: obj(hper[s.type]) ? s.type : "month" };
    m.currency = (hass.config && hass.config.currency) || null;
    m.alerts = Object.entries(data.alerts || {}).sort((a, b) => b[1] - a[1]);
    m.checks = Object.entries(data.checks || {}).sort((a, b) => b[1] - a[1]);
    m.temps = { mean: num(data.outdoor_mean), min: num(data.outdoor_min), max: num(data.outdoor_max),
      lwt: num(data.lwt_mean), ret: num(data.return_mean), dt: num(data.dt_mean), flow: num(data.flow_mean), dd: num(der.dd) };
    return m;
  }

  Object.assign(P, { model: { DOMAIN, LANGS, TYPES, MODES, AGAINST, TABS, HISTORY, SUFFIX, TILES, ROWS,
    esc, num, fill, pickLang, resolveEntities, entryOf, uiState, request, periodLabel, step, buildModel, isoDay, rangeOf, civilDate } });
  if (window.__dcmReportsBoot) window.__dcmReportsBoot();
})();
