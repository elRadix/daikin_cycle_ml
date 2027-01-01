/*
 * Daikin Cycle ML — Planner card: entities and the view model. Part of
 * custom:daikin-planner-card (see daikin-planner-card.js). Pure functions,
 * no DOM: tested under Node.
 *
 * Everything comes from the integration's plan sensor (#652): today on
 * hourly slots, measured before now and forecast / planned after it, with
 * the plan's actions and their basis. The card only lays it out.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const DOMAIN = "daikin_cycle_ml";
  const LANGS = ["en", "nl", "fr", "it", "de", "pl"];
  const TABS = ["today", "plan", "water", "savings", "advice", "control", "emhass", "settings"];     // #672 v2.0
  const LEGACY = { actions: "plan" };                                  // YAML from 1.x keeps working
  const tabOf = (t) => LEGACY[t] || t;
  const PLANNED = ["dhw_reheat", "preheat", "coast", "solar_boost"];
  const BANDS = ["cheap", "expensive", "solar", "mild"];
  const SUFFIX = {
    plan: ["plan", "planning", "planification", "pianificazione"],
    emhass: ["emhass"],
    savings: ["savings", "besparing", "economies", "risparmio", "einsparung", "oszczednosci"],
    cycle_state: ["cycle_state", "cyclus_status", "etat_du_cycle", "stato_ciclo", "taktstatus", "stan_cyklu"],
    dhw_usage: ["dhw_usage", "warmwaterverbruik", "consommation_d_eau_chaude", "consumo_di_acqua_calda", "warmwasserverbrauch", "zuzycie_cwu"],   // #652 ph3
    control: ["control", "regeling", "pilotage", "controllo", "steuerung", "sterowanie"],
    solar: ["solar", "zonne_aandeel", "part_solaire", "quota_solare", "energia_sloneczna"],
    heat_cost_total: ["heat_cost_total", "warmtekosten_totaal", "cout_de_la_chaleur_total", "costo_del_calore_totale", "warmekosten_gesamt", "koszt_ciepla_lacznie"],   // #643
  };

  const esc = (s) => String(s === undefined || s === null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  const num = (v) => {
    if (v === null || v === undefined || v === "" || typeof v === "boolean") return null;
    const x = typeof v === "number" ? v : parseFloat(String(v));
    return isFinite(x) ? x : null;
  };
  const validTime = ts => Number.isFinite(ts) && Math.abs(ts) < 8640000000000;
  const validInterval = row => validTime(row?.start) && validTime(row?.end) && row.end > row.start;
  const fill = (tpl, vars) => String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] !== undefined ? vars[k] : m));

  function pickLang(hass, config) {
    const ov = String((config && config.language) || "").toLowerCase();
    if (LANGS.includes(ov)) return ov;
    const ha = String((hass && ((hass.locale && hass.locale.language) || hass.language)) || "").toLowerCase().slice(0, 2);
    return LANGS.includes(ha) ? ha : "en";
  }

  /* role -> entity_id: registry (translation_key, optional device) first,
     then the object-id suffix in en / nl / fr / it; one device, never a mix. */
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
      let found = Object.keys(ents).find((id) => {
        const e = ents[id];
        return e && !e.disabled_by && e.platform === DOMAIN && e.translation_key === role && id.indexOf("sensor.") === 0 && states[id]
          && (!dev || e.device_id === dev);
      }) || null;
      if (!found && !dev) {
        const ids = Object.keys(states).filter((i) => i.indexOf("sensor.") === 0 && !ents[i]?.disabled_by);
        for (const sfx of SUFFIX[role]) {
          found = (prefix ? ids.find((i) => i === "sensor." + prefix + "_" + sfx)
            : ids.find((i) => i.indexOf(DOMAIN) !== -1 && i.endsWith("_" + sfx))) || null;
          if (found) { if (!prefix) prefix = found.slice(7, found.length - sfx.length - 1); break; }
        }
      }
      out[role] = found;
    }
    return out;
  }

  // Export-only sensors have no bridge. An API outage preserves the configuration.
  function emhassBridge(hass, ids) {
    const id = ids.emhass;
    const entity = id && hass?.states?.[id];
    const bridge = entity?.attributes?.bridge;
    if (!bridge || !["captured", "unavailable"].includes(bridge.status)
        || entity.attributes.bridge_configured === false
        || entity.attributes.restored || hass.entities?.[id]?.disabled_by) return null;
    // A reused registry entity can briefly carry the previous entry's bridge
    // snapshot. An explicit mapping conflict must not expose that plan.
    const registry = hass.entities?.[id], plan = hass.entities?.[ids.plan];
    const owner = reg => {
      const device = hass.devices?.[reg?.device_id];
      return reg?.config_entry_id || device?.config_entry_id || (device?.config_entries?.length === 1 ? device.config_entries[0] : null);
    };
    const entry = owner(registry), planEntry = owner(plan), mapped = bridge.mapping?.entry_id;
    if ((entry && planEntry && entry !== planEntry) || (registry?.device_id && plan?.device_id && registry.device_id !== plan.device_id)
        || (mapped && ((entry && mapped !== entry) || (planEntry && mapped !== planEntry)))) return null;
    return ["unknown", "unavailable"].includes(entity.state) ? { status: "unavailable" } : bridge;
  }

  const emhassValidTime = ts => Number.isFinite(ts) && Math.abs(ts) < 1e11;
  function emhassUpcoming(bridge, now) {
    if (bridge?.status !== "captured" || bridge.shared_status === "changed"
        || (bridge.validation && !["inactive","matched","monitored"].includes(bridge.validation))
        || !Array.isArray(bridge.plan)) return [];
    const cutoff = Math.max(now, emhassValidTime(bridge.as_of) ? bridge.as_of : now);
    return bridge.plan.slice(0,576).filter(r => emhassValidTime(r?.start_utc) && emhassValidTime(r.end_utc)
      && r.end_utc > r.start_utc && r.end_utc > cutoff && Number.isFinite(r.watts))
      .sort((a,b) => a.start_utc - b.start_utc);
  }

  /* hh:mm in Home Assistant's time zone (the plan's day is that day) */
  function clock(hass, lang) {
    const tz = hass && hass.config && hass.config.time_zone;
    let f;
    try { f = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: tz || undefined }); }
    catch (e) { f = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }); }
    const hhmm = (ts) => validTime(ts) ? f.format(new Date(ts * 1000)).replace(/^24/, "00") : "—";
    let offset, day;
    hhmm.day = ts => {
      day ??= new Intl.DateTimeFormat(lang, {timeZone: f.resolvedOptions().timeZone, month:"short", day:"numeric"});
      return validTime(ts) ? day.format(ts * 1000) : "—";
    };
    hhmm.offset = (ts) => {
      offset ??= new Intl.DateTimeFormat("en-GB", { timeZone: f.resolvedOptions().timeZone, timeZoneName: "shortOffset" });
      return validTime(ts) ? offset.formatToParts(ts * 1000).find(part => part.type === "timeZoneName").value.replace("GMT", "UTC") : "";
    };
    return hhmm;
  }

  /* Status comes from the plan, not from the rendered or measured rows. */
  function inputFreshness(raw, hass, lang, now) {
    const opts = { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "shortOffset" };
    let clock;
    try { clock = new Intl.DateTimeFormat(lang, { ...opts, timeZone: hass.config?.time_zone || undefined }); }
    catch (e) { clock = new Intl.DateTimeFormat(lang, opts); }
    const timestamp = (v) => typeof v === "number" && Number.isFinite(v) && v > 0 && v <= 8640000000000 ? v : null;
    const out = [];
    for (const kind of ["weather", "price", "pv"]) {
      const rec = raw?.[kind];
      if (!rec || !["cached", "partial", "unavailable"].includes(rec.status)) continue;
      const updated = timestamp(rec.updated_ts), covered = timestamp(rec.covered_until_ts);
      const usableCoverage = covered !== null && covered > now;
      const status = rec.status === "cached" && covered !== null && !usableCoverage ? "unavailable" : rec.status;
      out.push({ kind, status, scopeAmbiguous: kind === "pv" && rec.reason === "forecast_scope_ambiguous",
        partlyCached: status === "partial" && Number.isFinite(rec.cached_hours) && rec.cached_hours > 0,
        updated: updated !== null && updated <= now ? clock.format(updated * 1000) : null,
        through: status !== "unavailable" && usableCoverage ? clock.format(covered * 1000) : null });
    }
    return out;
  }

  function money(hass, lang, d) {
    const cur = (hass && hass.config && hass.config.currency) || "EUR";
    const n = d === undefined ? 2 : d;
    let f;
    try { f = new Intl.NumberFormat(lang, { style: "currency", currency: cur, minimumFractionDigits: n, maximumFractionDigits: n }); }
    catch (e) { f = new Intl.NumberFormat(lang, { minimumFractionDigits: n, maximumFractionDigits: n }); }
    return (v) => f.format(v);
  }

  function fmt(v, d, lang) {
    if (v === null) return "—";
    const n = Number(Number(v).toFixed(d)) === 0 ? 0 : Number(v);              /* never "-0,0" */
    return n.toLocaleString(lang, { minimumFractionDigits: d, maximumFractionDigits: d });
  }

  // A known current price without hourly prices is not a missing tariff.
  function noPriceKey(a) { return num(a?.rolling?.price_now) === null ? "no_price" : "no_hours"; }

  // The lifetime total counts complete days only. An unknown total does not
  // invalidate separately measured tariff periods; unavailable may be stale.
  function measuredTariff(hass, ids) {
    const entity = ids.heat_cost_total && hass.states[ids.heat_cost_total];
    if (!entity || entity.state === "unavailable") return null;
    const tariff = entity.attributes?.tariff;
    const currency = hass.config?.currency;
    // The entity's unit belongs to the current HA config, including after
    // config-entry reload. Only the ledger's denomination attestation can
    // establish the currency of monetary values carried from storage.
    if (!tariff || tariff.currency_status !== "confirmed"
        || !/^[A-Z]{3}$/.test(tariff.currency || "")
        || tariff.currency !== currency) return null;
    const unit = entity.attributes?.unit_of_measurement;
    if (typeof unit === "string" && /^[A-Z]{3}$/.test(unit) && unit !== currency) return null;
    return tariff;
  }

  function hasMeasuredPeriod(period) {
    return Number.isFinite(period?.cost) && Number.isInteger(period.days) && period.days > 0;
  }

  /* #643 PR 2: what the heat pump's electricity cost on the last finished day and this month, hour by hour,
     against the same kWh at its usual hours (heat_cost_total, attribute tariff) */
  function costView(hass, ids, T, cash, lang) {
    const t = measuredTariff(hass, ids);
    const y = t?.yesterday;
    const mo = t?.periods?.month;
    const actual = Number.isFinite(y?.cost) ? y.cost : null;
    const normal = actual === null ? null : num(y.normal_cost);
    const saved = normal === null ? null : num(y.saved);
    const lines = [];
    if (actual !== null) {
      const f3 = money(hass, lang, 3);
      const per = (v) => (num(v) === null ? null : f3(num(v)));
      const d = new Date(String(y.day) + "T12:00:00");
      const day = isNaN(d) ? String(y.day) : d.toLocaleDateString(lang, { day: "numeric", month: "long" });
      lines.push(fill(T.cost.y, { day, cost: cash(actual), kwh: fmt(num(y.kwh), 1, lang), paid: per(y.price_paid) || "—" }));
      if (y.reason === "partial") lines[0] += " " + fill(T.cost.partial, { n: y.priced_hours, total: y.expected_hours });
      if (per(y.eur_per_kwh_heat)) lines[0] += " " + fill(T.cost.heat, { v: per(y.eur_per_kwh_heat) });
      if (saved !== null) lines.push(fill(saved >= 0 ? T.cost.saved : T.cost.lost, { normal: cash(normal), v: cash(Math.abs(saved)) }));
      if (num(y.cheap_share) !== null) lines.push(fill(T.cost.cheap, { p: Math.round(num(y.cheap_share) * 100) }));
    }
    if (hasMeasuredPeriod(mo)) {
      const ms = num(mo.saved);
      lines.push(fill(ms === null ? T.cost.month : ms >= 0 ? T.cost.month_saved : T.cost.month_lost,
        { cost: cash(mo.cost), n: mo.days, v: ms === null ? "" : cash(Math.abs(ms)), d: mo.days_saved || 0 }));
      if (mo.days_partial) lines.push(fill(T.cost.partial_days, { n: mo.days_partial }));
    }
    if (num(mo?.days_unpriced_currency) > 0) lines.push(fill(T.cost.currency_excluded, { n: mo.days_unpriced_currency }));
    return lines.length ? { lines, saved, actual, normal } : null;
  }

  /* the plan sensor's rows on the day's axis: x from 0 (start) to 1 (end) */
  function timeline(a) {
    const start = num(a.start), end = num(a.end), now = num(a.now);
    const span = end - start;
    const x = (ts) => Math.max(0, Math.min(1, (ts - start) / span));
    const idx = (rows) => (Array.isArray(rows) ? rows : []).filter(r => validTime(r?.ts)).map((r, i) => ({...r, i}));
    const rawPrice = idx(a.price);
    const price = rawPrice.map((r) => ({ i: r.i, ts: r.ts, v: num(r.v), level: r.level || null }));
    const displayPrice = price.map((r, i) => {
      const pastValue = num(rawPrice[i].past_v);
      return { ...r, v: r.v ?? pastValue, historical: r.v === null && pastValue !== null };
    });
    const displayValues = displayPrice.map((r) => r.v).filter((v) => v !== null);
    const historicalPrices = displayPrice.some((r) => r.historical);
    const missingHistoricalPrices = a.price_kind === "dynamic" && now !== null
      && displayPrice.some((r) => r.ts + 3600 <= now && r.v === null);
    const pv = price.map((r) => r.v).filter((v) => v !== null);
    /* #641: the spare solar of the solar plan, on the hours of the sun lane */
    const spareAt = {};
    for (const r of Array.isArray(a.spare) ? a.spare : []) if (num(r.kw) !== null) spareAt[r.ts] = num(r.kw);
    const solar = idx(a.solar).map((r) => ({ i: r.i, ts: r.ts, kw: num(r.kw), spare: spareAt[r.ts] === undefined ? null : spareAt[r.ts] }));
    const t_out = idx(a.t_out).map((r) => ({ i: r.i, ts: r.ts, v: num(r.v), src: r.src || null }));
    const pts = (rows) => (Array.isArray(rows) ? rows : []).map((r) => ({ ts: num(r.ts), x: x(num(r.ts)), v: num(r.v) }))
      .filter((p) => p.ts !== null && p.v !== null);
    const tank = pts(a.tank), tankPlan = pts(a.tank_plan), room = pts(a.room_plan);
    const hp = (Array.isArray(a.hp_plan) ? a.hp_plan : []).map((r) => ({ ts: num(r.ts), x: x(num(r.ts)), kw: num(r.kw) }))
      .filter((r) => r.ts !== null && r.kw !== null);
    const runs = (Array.isArray(a.runs) ? a.runs : []).filter(validInterval).map((r) => ({ x0: x(num(r.start)), x1: x(num(r.end)), mode: r.mode,
      defrost: !!r.defrost, start: num(r.start), end: num(r.end) }));
    const plan = (Array.isArray(a.actions) ? a.actions : []).filter((ac) => validInterval(ac) && PLANNED.includes(ac.kind))
      .map((ac) => ({ kind: ac.kind, x0: x(num(ac.start)), x1: x(num(ac.end)), start: num(ac.start), end: num(ac.end) }));
    const temps = t_out.map((r) => r.v).filter((v) => v !== null);
    const tv = tank.concat(tankPlan).map((p) => p.v);
    return {
      start, end, now, freshness: a.input_freshness, nowX: now === null ? null : x(now), n: price.length || t_out.length, x,
      displayPrice, historicalPrices, missingHistoricalPrices,
      displayPriceMin: displayValues.length ? Math.min(...displayValues) : null,
      displayPriceMax: displayValues.length ? Math.max(...displayValues) : null,
      price, priceMin: pv.length ? Math.min(...pv) : null, priceMax: pv.length ? Math.max(...pv) : null,
      solar, solarMax: Math.max(0, ...solar.map((r) => r.kw || 0)),
      t_out, tMin: temps.length ? Math.min(...temps) : null, tMax: temps.length ? Math.max(...temps) : null,
      tank, tankPlan, tankMin: tv.length ? Math.min(...tv) : null, tankMax: tv.length ? Math.max(...tv) : null,
      hp, hpMax: Math.max(0, ...hp.map((r) => r.kw)), room, runs, plan,
    };
  }

  // A proposal can outlive the input coverage even before the whole plan
  // expires. Today and Plan must apply the same display-only evidence rule.
  function sourceExpired(tl, kind, end, now) {
    const source = tl.freshness?.[kind];
    if (!source || end <= now) return false; // Historical quotes are not live inputs.
    const through = source.covered_until_ts;
    return ["unavailable", "stale"].includes(source.status)
      || (Number.isFinite(through) && (through <= now || through < end));
  }

  function actionInputsExpired(tl, action, now) {
    if (["scheduled", "ask"].includes(action.kind) || !Number.isFinite(action.end) || action.end <= now) return false;
    const needsPV = action.kind === "solar_boost" || tl.solar.some(r => r.spare > 0 && r.ts < action.end && r.ts + 3600 > action.start);
    return sourceExpired(tl, "weather", action.end, now) || sourceExpired(tl, "price", action.end, now)
      || (needsPV && sourceExpired(tl, "pv", action.end, now));
  }

  function actionView(ac, T, hhmm, cash, now, lang, band, priceKind, rates) {
    const bk = Array.isArray(band) && band.length === 2 ? band.map(num) : [0.5, 1.0];   /* #672: the plan's own band */
    const vars = { from: hhmm(ac.start), to: hhmm(ac.end), time: hhmm(ac.start), lo: fmt(bk[0], 1, lang), hi: fmt(bk[1], 1, lang),
      planned: ac.planned ? hhmm(ac.planned) : "", t: ac.turnover_c,
      kwh: num(ac.green_kwh) === null ? "" : fmt(num(ac.green_kwh), 1, lang), k: num(ac.extra_k) === null ? "" : fmt(num(ac.extra_k), 1, lang) };
    const key = ac.kind === "dhw_reheat" && ac.moved ? "dhw_reheat_moved" : ac.kind;
    const cost = num(ac.saving_cost), kwh = num(ac.saving_kwh);
    let saving = null;
    if (cost !== null && Math.abs(cost) >= 0.005) {
      saving = cost < 0 ? fill(T.loss, { cost: cash(-cost) })
        : kwh !== null && Math.abs(kwh) >= 0.05 && kwh > 0 ? fill(T.saving, { cost: cash(cost), kwh: kwh.toFixed(1) })
          : fill(T.saving_cost, { cost: cash(cost) });
    }
    const level = key === "preheat" ? "cheap" : "expensive";
    const inside = rates.filter((r) => r.ts !== null && r.ts < ac.end && r.ts + 3600 > ac.start);
    const tariff = priceKind !== "fixed" && inside.length > 0 && inside.every((r) => r.level === level);
    const whyKey = !tariff && (key === "preheat" || key === "coast")
      ? (key === "preheat" && priceKind !== "fixed" ? "preheat_neutral" : key + "_fixed")
      : ac.by === "best_time" ? (ac.moved ? "dhw_best" : "dhw_best_same") : key;   /* #1581 */
    return { kind: ac.kind, title: fill(T.act[key] || ac.kind, vars), why: fill(T.why[whyKey] || "", vars), saving,
      basis: ac.basis ? (T.basis[ac.basis] || ac.basis) : null, start: num(ac.start), end: num(ac.end), cost,
      past: num(ac.end) !== null && now !== null && num(ac.end) <= now, planned: PLANNED.includes(ac.kind) };
  }

  // The slot is always one elapsed hour. The second occurrence of a folded
  // hour needs an offset even though both of its endpoints use standard time.
  function hourWindow(ts, hhmm) {
    const end = ts + 3600, from = hhmm(ts), to = hhmm(end);
    if (!hhmm.offset) return { from, to };
    const startOffset = hhmm.offset(ts), endOffset = hhmm.offset(end);
    if (startOffset === endOffset && hhmm(ts - 3600) !== from) return { from, to };
    return { from: from + " " + startOffset, to: to + " " + endOffset };
  }

  function cacheNote(tl, ts, kind, T) {
    const input = tl.freshness?.[kind];
    if (!input || ts + 3600 <= tl.now) return "";
    if (input.status === "cached") return " · " + T.inputFreshness.status.cached;
    // Partial coverage does not identify which particular slots came from cache.
    if (input.status === "partial" && input.cached_hours > 0) return " · " + T.inputFreshness.partlyCached;
    return "";
  }

  function tankRows(tl, ts, T, hhmm, lang) {
    const rows = [];
    for (const [points, source] of [[tl.tank, T.src.measured], [tl.tankPlan, T.src.forecast]]) {
      let latest = null;
      for (const point of points) {
        if (point.ts >= ts && point.ts < ts + 3600 && (!latest || point.ts > latest.ts)) latest = point;
      }
      if (latest) rows.push([T.hv.tank + " · " + source, fmt(latest.v, 1, lang) + " °C · " + hhmm(latest.ts)]);
    }
    return rows;
  }

  /* the selected hour's values (the tap row under the timeline) */
  function hourView(tl, i, a, T, hhmm, cash, lang) {
    const p = tl.displayPrice[i], ts = p?.ts ?? tl.t_out[i]?.ts;
    if (ts === undefined || ts === null) return null;
    const s = tl.solar.find(r => r.ts === ts), t = tl.t_out.find(r => r.ts === ts);
    const end = ts + 3600, rows = [];
    if (p && p.v !== null) rows.push([T.hv.price, cash(p.v) + "/kWh" + (p.level ? " · " + T.levels[p.level] : "") + (p.historical ? " · " + T.td.historical_prices : cacheNote(tl, ts, "price", T))]);
    else if (p && a.price_kind === "dynamic" && tl.now !== null && end <= tl.now) rows.push([T.hv.price, T.td.historical_prices_missing]);
    if (s && s.kw !== null) rows.push([T.inputFreshness.sources.pv, fmt(s.kw, 1, lang) + " kW" + cacheNote(tl, ts, "pv", T)]);
    if (s && s.spare) rows.push([T.hv.spare, fmt(s.spare, 1, lang) + " kW"]);
    if (t && t.v !== null) rows.push([T.hv.t_out, fmt(t.v, 1, lang) + " °C" + (T.src[t.src] ? " · " + T.src[t.src] : "")
      + (t.src === "forecast" ? cacheNote(tl, ts, "weather", T) : "")]);
    rows.push(...tankRows(tl, ts, T, hhmm, lang));
    const hp = tl.hp.find((r) => r.ts === ts);
    if (hp) rows.push([T.hv.hp, fmt(hp.kw, 2, lang) + " kW"]);
    const rm = tl.room.find((r) => r.ts === end);
    if (rm) rows.push([T.hv.room, fmt(rm.v, 1, lang) + " °C"]);
    const runs = tl.runs.filter((r) => r.start < end && r.end > ts);
    if (runs.length) rows.push([T.hv.runs, runs.map((r) => (T.legend[r.mode] || r.mode) + " " + hhmm(r.start) + "–" + hhmm(r.end)).join(", ")]);
    const acts = (a.actions || []).filter((ac) => PLANNED.includes(ac.kind) && ac.start < end && ac.end > ts);
    if (acts.length) rows.push([T.hv.actions, acts.map((ac) => T.legend[ac.kind]).join(", ")]);
    return { i, title: fill(T.hour_title, hourWindow(ts, hhmm)), rows };
  }

  function currencyMatches(evidence, hass) {
    return /^[A-Z]{3}$/.test(evidence?.currency || "")
      && evidence.currency === hass.config?.currency
      && (!evidence.currency_status || evidence.currency_status === "confirmed");
  }

  /* An amount comes from the ledger when every judged day has a price; else it is kWh × the average price paid (#1885). */
  function savingsRows(attrs, hass, prices = {}) {
    const ctl = (attrs && attrs.controllers) || {};
    const list = Array.isArray(ctl) ? ctl : Object.keys(ctl).map((k) => Object.assign({ id: k }, ctl[k]));
    const rows = {}, plus = (a, b) => (a === null ? b : b === null ? a : a + b);
    list.forEach((c) => {   /* the built-in function and its older blueprint are one row */
      const name = c.blueprint || c.id || "?", row = rows[name] || (rows[name] = { name, role: c.role || null, daily: {}, monthly: {} });
      ["daily", "monthly"].forEach((k) => Object.entries(c[k] || {}).forEach(([d, v]) => { if (num(v) !== null) row[k][d] = (row[k][d] || 0) + num(v); }));
      ["week", "month", "season", "total"].forEach((k) => {
        const b = c[k] || {}, was = row[k] || { cost: null, kwh: null }, kwh = num(b.kwh_delta);
        const priced = currencyMatches(b, hass) && !(num(b.cost_days) < num(b.days_judged)) ? num(b.cost_delta) : null;
        // The year view uses since-freeze totals only when the freeze
        // belongs to this year. Never substitute another period's tariff.
        const less = plus(was.less ?? null, num(b.less_heat_kwh)), price = num((prices[k] || (k === "total" ? prices.year : null))?.price_paid);
        if (kwh === null) { row[k] = was; return; }
        const cost = priced ?? (price === null ? null : kwh * price);
        // Missing cost on any judged segment makes the grouped amount
        // unknown, not a silently incomplete amount for the whole function.
        row[k] = { cost: was.kwh === null ? cost : was.cost === null || cost === null ? null : was.cost + cost, kwh: plus(was.kwh, kwh), ...(less === null ? {} : { less }) };
      });
    });
    return Object.values(rows);
  }

  // A scalar is a separate, denomination-checked observation. Dynamic quotes
  // must be bounded by the actual provider interval, not a model hour.
  function currentPrice(a, clockNow, connected = true) {
    const roll = a?.rolling, start = num(roll?.start), snapshot = num(a?.now);
    if (!a?.price_kind || !connected || start === null || start !== snapshot || roll.end - start !== 86400
        || clockNow < start || clockNow - start > 1800) return null;
    const value = num(roll.price_now), proof = roll.price_evidence;
    if (value === null || proof?.status !== "confirmed" || proof.current_status !== "confirmed"
        || (roll.price_kind && roll.price_kind !== a.price_kind)) return null;
    const lo = num(proof.current_valid_from), hi = num(proof.current_valid_until);
    if (a.price_kind !== "dynamic" && lo === null && hi === null) return { value, until: null };
    return lo !== null && hi !== null && [900, 1800, 3600].includes(hi - lo)
      && lo <= start && start < hi && clockNow < hi && num(proof.current_rate) === value
      ? { value, until: hi } : null;
  }

  function priceAmount(hass, lang, quote) {
    const digits = quote.until && Math.abs(quote.value * 100 - Math.round(quote.value * 100)) > 1e-8 ? 4 : 2;
    return money(hass, lang, digits)(quote.value);
  }

  function priceUntil(hhmm, ts) {
    const time = hhmm(ts);
    // Disambiguate the two occurrences of a repeated civil hour.
    return hhmm(ts - 3600) === time || hhmm(ts + 3600) === time ? time + " " + hhmm.offset(ts) : time;
  }

  // Monetary fields belong to the snapshot's denomination, not the current HA
  // display setting. Keep non-monetary observations and proposals independent.
  function planAttributes(raw, hass, inheritedKind = null) {
    const kind = raw.price_kind || inheritedKind;
    // Each view attests its own slots, including fixed rates confirmed
    // prospectively. Never extend a current confirmation backwards in time.
    const evidence = raw.price_evidence;
    const currency = hass.config?.currency;
    const confirmed = evidence?.status === "confirmed" && /^[A-Z]{3}$/.test(evidence.currency || "")
      && evidence.currency === currency;
    const verifiedSlots = new Set(Array.isArray(evidence?.verified_price_ts) ? evidence.verified_price_ts : []);
    const historicalSlots = new Set(Array.isArray(evidence?.verified_history_ts) ? evidence.verified_history_ts : []);
    const priceSafe = confirmed;
    const costSafe = priceSafe && evidence.cost_status === "confirmed";
    const action = ac => costSafe || !ac ? ac : {...ac, saving_cost: null};
    const result = {...raw};
    if (Array.isArray(raw.actions)) result.actions = raw.actions.filter(validInterval);
    if (raw.next && !validInterval(raw.next)) result.next = null;
    result.price = Array.isArray(raw.price) ? raw.price.filter(r => validTime(r?.ts)).map(r => {
      const trusted = priceSafe && verifiedSlots.has(r.ts);
      const past = priceSafe && kind === "dynamic" && num(raw.now) !== null
        && Number.isFinite(r.ts) && r.ts + 3600 <= raw.now && historicalSlots.has(r.ts);
      return {...r, v: trusted ? r.v : null, level: trusted ? r.level : null,
        past_v: past ? num(r.v) : null};
    }) : raw.price;
    if (!priceSafe || evidence.current_status !== "confirmed") result.price_now = null;
    if (!priceSafe && raw.house_demand) result.house_demand = {...raw.house_demand, heating_cost: null};
    // The preview has its own currency, freshness and provider checks; it
    // cannot authenticate native plan prices, or override a selected fixed rate.
    if (!priceSafe && kind === "fixed") result.tariff_preview = null;
    if (!costSafe) {
      result.saving_cost = null;
      result.actions = Array.isArray(result.actions) ? result.actions.map(action) : result.actions;
      result.next = action(result.next);
      if (raw.house) result.house = {...raw.house, flat_cost: null, plan_cost: null, saving_cost: null};
      if (raw.estimates) result.estimates = {...raw.estimates, heating_cost: null};
    }
    for (const key of ["rolling", "outlook"]) {
      if (raw[key]) result[key] = planAttributes(raw[key], hass, kind);
    }
    return result;
  }

  /* Settings are installation-scoped, not forecast-scoped. Never open
     a configuration based only on an unregistered suffix match. */
  function scopedSettings(hass, ids) {
    for (const role of ["cycle_state", "plan"]) {
      const entity = hass.entities?.[ids[role]], device = hass.devices?.[entity?.device_id];
      const entry = device?.config_entry_id
        || (device?.config_entries?.length === 1 ? device.config_entries[0] : null);
      if (entity?.platform === DOMAIN && entity.translation_key === role && typeof entry === "string" && entry
          && (!entity.config_entry_id || entity.config_entry_id === entry)) return true;
    }
    return false;
  }

  function notReady(m, status, config, ui) {
    m.status = status;
    const external = status === "external";
    if (!m.settingsAvailable) return Object.assign(m, external
      ? {tab:"emhass", tabs:["emhass"]} : {tab:"today"});
    m.tabs = ["today", "plan", ...(external ? ["emhass"] : [])];
    const want = tabOf(ui?.tab || config?.default_tab || (external ? "emhass" : "today"));
    m.tab = want === "settings" || m.tabs.includes(want) ? want : "today";
    return m;
  }

  function buildModel(hass, config, ui) {
    const lang = pickLang(hass, config);
    const T = P.i18n[lang] || P.i18n.en;
    const ids = resolveEntities(hass, config);
    const st = ids.plan && hass.states[ids.plan];
    const m = { lang, T, ids, title: (config && config.title) || T.title, tabs: ["today", "plan"], notes: [], hass };
    m.settingsAvailable = scopedSettings(hass, ids);
    m.hhmm = clock(hass, lang);
    m.cash = money(hass, lang);
    m.waterClock = num(ui && ui.clock) ?? Date.now() / 1000;
    m.waterComfort = P.water ? P.water.comfortAdvice(
      ids.dhw_usage && hass.states[ids.dhw_usage], T.waterComfort, hass, lang, m.waterClock) : null;
    m.emhass = emhassBridge(hass, ids);
    if (m.emhass) {
      m.emhassStreamOffline = hass.connected === false;
      m.emhassPlan = m.emhassStreamOffline ? [] : emhassUpcoming(m.emhass, m.waterClock);
      const b = m.emhass;
      if (m.emhassPlan.length && b.validation === "matched" && Number.isFinite(b.feedback?.watts)
          && emhassValidTime(b.as_of) && m.waterClock >= b.as_of && m.waterClock <= b.as_of + 120) {
        m.emhassFeedbackExpiry = b.as_of + 120;
      }
    }
    const planUnavailable = !st || st.state === "unavailable"
      || !validInterval(st.attributes);
    if (planUnavailable) return notReady(m, m.emhass ? "external" : st ? "waiting" : "no_entity", config, ui);
    const a = planAttributes(st.attributes || {}, hass);
    m.planAttributes = a;
    const control = ids.control && hass.states[ids.control];
    const powerLimit = control?.attributes?.espaltherma_power_limit;
    const cap = powerLimit?.entity && hass.states[powerLimit.entity];
    m.powerLimitBlocked = control?.state !== "unavailable" && control?.state !== "unknown"
      && powerLimit?.blocked === true && (num(powerLimit.valid_until) ?? 0) > m.waterClock
      && num(cap?.state) !== null && cap?.attributes?.blocked === true;
    if (num(a.start) === null || num(a.end) === null) return notReady(m, "waiting", config, ui);
    const hhmm = clock(hass, lang), cash = money(hass, lang);
    const sv = ids.savings && hass.states[ids.savings];
    const rows = savingsRows(sv?.state !== "unavailable" ? sv?.attributes : null, hass, measuredTariff(hass, ids)?.periods);
    const tl = timeline(a);
    m.tl = tl;
    /* #652 ph3: the Hot water tab, only while a tank reports */
    m.water = P.water ? P.water.model(hass, ids, T, lang, hhmm, tl) : null;
    const hw = ids.dhw_usage && hass.states[ids.dhw_usage];
    m.hw = hw || null;
    m.tankTarget = ui?.tankTarget || null;            /* #1614 */
    m.weekPlan = ui?.weekPlan || null;                /* #1619 */
    m.extraRun = ui?.extraRun || null;                /* #1903 */
    m.extraBoost = P.water ? P.water.extraBoost(hw, T.waterComfort.extraBoost, hass, lang, m.waterClock, ui?.boostPreview, ui?.boostMutation) : null;
    if (m.water || (m.waterComfort && hw.attributes && (hw.attributes.reason !== "no_tank" || hw.attributes.tank_installed === true))) m.tabs.push("water");
    m.cost = costView(hass, ids, T, cash, lang);
    m.advice = P.views ? P.views.adviceModel(hass, ids, lang) : [];
    m.adviceView = P.views ? P.views.advicePage(m.advice, ui) : null;
    m.potential = P.views ? P.views.potentialModel(hass, ids) : null;
    const costPeriods = measuredTariff(hass, ids)?.periods;
    if (rows.length || m.cost || m.potential || P.views?.PERIODS.some((period) => hasMeasuredPeriod(costPeriods?.[period]) || num(costPeriods?.[period]?.days_unpriced_currency) > 0)) {
      m.tabs.push("savings");
    }
    m.control = control && !["unknown", "unavailable"].includes(control.state) ? control : null;
    m.notifications = P.views?.notificationRows?.(hass, ids, m.control) || [];
    if (m.advice.length || m.notifications.length) m.tabs.push("advice");
    if (m.emhass) m.tabs.push("emhass");
    m.tabs.push("control");
    m.priceKind = a.price_kind;
    const want = tabOf((ui && ui.tab) || (config && config.default_tab) || "today");
    m.tab = m.tabs.includes(want) || (want === "settings" && P.settings) ? want : "today";
    m.status = "ok";
    m.hours = tl.price.map((r) => ({ i: r.i, ts: r.ts, label: hhmm(r.ts) }));
    const now = num(a.now);
    m.inputFreshness = inputFreshness(a.input_freshness, hass, lang, Math.max(now ?? 0, m.waterClock));
    const zone = a.heating_schedule;
    if (zone) {
      const current = ["eco", "comfort"].includes(zone.block) && Number.isFinite(zone.target_c)
        && Number.isFinite(zone.until) && Number.isFinite(zone.expires)
        && zone.until > m.waterClock && zone.until < 8640000000000 && zone.expires > m.waterClock;
      m.heatingSchedule = current ? fill(T.heatingSchedule[zone.block], {
        target: zone.target_c.toLocaleString(lang), until: hhmm(zone.until),
      }) : T.heatingSchedule.unknown;
    }
    const band = (a.house || {}).band_k;
    const acts = (Array.isArray(a.actions) ? a.actions : []).map((ac) => actionView(ac, T, hhmm, cash, now, lang, band, a.price_kind, tl.price));
    m.planned = acts.filter((ac) => ac.planned);
    m.bands = acts.filter((ac) => BANDS.includes(ac.kind));
    const next = a.next ? actionView(a.next, T, hhmm, cash, now, lang, band, a.price_kind, tl.price) : null;
    m.next = next;
    const livePrice = currentPrice(a, m.waterClock, hass.connected !== false);
    const cur = a.price_kind === "fixed" && hass.connected !== false && m.waterClock >= now && m.waterClock < now + 3600
      ? tl.price.find((r) => r.ts <= m.waterClock && m.waterClock < r.ts + 3600) : null;
    const cheap = m.bands.filter((b) => b.kind === "cheap" && !b.past).map((b) => hhmm(b.start) + "–" + hhmm(b.end));
    const saved = num(a.saving_cost);
    m.tiles = [
      { k: T.next, v: next ? next.title : T.nothing_next, sub: next && next.saving ? next.saving : null, wide: true },
      { k: T.saving_today, v: saved !== null && saved >= 0.005 ? cash(saved) : T.none,
        sub: saved !== null && saved >= 0.005 ? T.basis.modelled : null },
      { k: T.price_now, v: livePrice ? priceAmount(hass, lang, livePrice) : cur && cur.v !== null ? cash(cur.v) : T.none, sub: livePrice?.until ? fill(T.td.price_until, { until: priceUntil(hhmm, livePrice.until) }) : cur?.level ? T.levels[cur.level] : null, level: cur?.level },
      { k: T.cheapest, v: cheap.length ? cheap.slice(0, 2).join(", ") : T.none, sub: null },
    ];
    if (tl.priceMin === null) m.notes.push({ cls: "warn", text: T[livePrice === null ? "no_price" : "no_hours"] });
    if (a.solar_plan_reason === "battery_unverified") m.notes.push({ cls: "warn", text: T.solar_battery_unknown });
    if (a.solar_plan_reason === "native_dhw_overlap") m.notes.push({ cls: "warn", text: T.solar_dhw_overlap });
    const house = a.house || null;
    if (!house) {
      const progress = a.room_learning;
      const show = a.house_waiting === "cooldown_learning" && Number.isInteger(progress?.nights)
        && progress.nights >= 0 && Number.isInteger(progress.required) && progress.required > 0;
      const waiting = (T.house_waiting[a.house_waiting] || "") + (show ? " (" + progress.nights + "/" + progress.required + ")" : "");
      m.notes.push({ cls: "", text: waiting || T.no_house, ...(waiting ? { kind: "house_waiting" } : {}) });
    }
    else if (house.ok === false && house.reason !== "heating_schedule") m.notes.push({ cls: "warn", text: T.infeasible });
    else if (num(house.flat_cost) !== null && num(house.plan_cost) !== null && m.planned.some((p) => p.kind !== "dhw_reheat")) {
      m.notes.push({ cls: "", text: fill(T.flat_vs_plan, { flat: cash(num(house.flat_cost)), plan: cash(num(house.plan_cost)) }) });
    }
    m.narrow = !!(ui && ui.narrow);
    m.hour = ui && ui.hour !== undefined && ui.hour !== null ? hourView(tl, ui.hour, a, T, hhmm, cash, lang) : null;
    m.savings = rows.map((r) => Object.assign(r, { fmt: (b) => (b.cost === null ? b.kwh === null ? T.none : "" : cash(b.cost)) }));
    m.cash = cash;
    m.day = a.day;
    m.hhmm = hhmm;
    m.hass = hass;
    m.house = house;                                              /* #672: the Settings band preview */
    m.today = P.today ? P.today.model(m, a, { hhmm, cash, ui, timeZone: hass.config && hass.config.time_zone }) : null;
    m.plan = P.views ? P.views.planModel(m, a) : null;                  /* #672 Phase 2 */
    m.jointSolar = P.views ? P.views.jointSolarStatus(a.joint_heat_advice, lang) : null;
    m.sv = P.views ? P.views.savingsModel(m, a, ui) : null;
    return m;
  }

  P.model = { currentPrice, priceAmount, priceUntil, noPriceKey, DOMAIN, LANGS, TABS, LEGACY, tabOf, SUFFIX, fmt, esc, num, fill, pickLang, resolveEntities, emhassBridge, emhassValidTime, timeline, sourceExpired, actionInputsExpired, actionView, hourView, hourWindow, tankRows, cacheNote,
    savingsRows, currencyMatches, buildModel, clock, money, costView, measuredTariff, hasMeasuredPeriod, inputFreshness };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
