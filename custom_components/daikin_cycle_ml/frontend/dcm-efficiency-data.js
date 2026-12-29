/* Daikin Cycle ML — Efficiency card entities, history and view model. */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const DOMAIN = "daikin_cycle_ml";
  const LANGS = ["en", "nl", "fr", "it", "de", "pl"];
  /* BUH within this long after a defrost belongs to it (integration: DEFROST_BUH_RECOVERY_S) */
  const DEFROST_BUH_RECOVERY_S = 900;
  /* Localized suffixes for the fallback without an entity registry. */
  const SUFFIX = {
    thermal_power_live: ["thermal_power_live", "thermisch_vermogen_live", "puissance_thermique_instantanee", "potenza_termica_istantanea", "aktuelle_warmeleistung", "biezaca_moc_cieplna"],
    hp_specs: ["hp_specs", "wp_specs", "caracteristiques_de_la_pac", "specifiche_pdc", "technische_daten_der_warmepumpe", "dane_techniczne_pompy_ciepla"],
    cycle_state: ["cycle_state", "cyclus_status", "etat_du_cycle", "stato_ciclo", "taktstatus", "stan_cyklu"],
    current_cycle: ["current_cycle", "huidige_cyclus", "cycle_en_cours", "ciclo_attuale", "aktueller_takt", "biezacy_cykl"],
    heating_curve_advice: ["heating_curve_advice", "stooklijn_advies", "conseil_de_loi_d_eau", "consiglio_curva_climatica", "empfehlung_zur_heizkurve", "zalecenie_dla_krzywej_grzewczej"],
    cop_curve_recent: ["cop_curve_recent", "courbe_de_cop_recente", "curva_cop_recente", "letzte_cop_kurve", "najnowsza_krzywa_cop"],
    cop_today: ["cop_today", "cop_vandaag", "cop_chauffage_du_jour", "cop_oggi", "cop_heute", "cop_dzisiaj"],
    cop_combined_today: ["cop_combined_today", "cop_gecombineerd_vandaag", "cop_global_du_jour", "cop_combinato_oggi", "gesamt_cop_heute", "laczny_cop_dzisiaj"],
    cop_mean_day: ["cop_mean_day", "cop_gemiddelde_dag", "cop_moyen_du_jour", "cop_medio_giorno", "mittlerer_tages_cop", "sredni_cop_dzisiaj"],
    cop_mean_week: ["cop_mean_week", "cop_gemiddelde_week", "cop_moyen_de_la_semaine", "cop_medio_settimana", "mittlerer_wochen_cop", "sredni_cop_z_tygodnia"],
    cop_mean_month: ["cop_mean_month", "cop_gemiddelde_maand", "cop_moyen_du_mois", "cop_medio_mese", "mittlerer_monats_cop", "sredni_cop_z_miesiaca"],
    spf_season: ["spf_season", "spf_seizoen", "rendement_saisonnier_spf_saison", "spf_stagione", "arbeitszahl_der_heizperiode_spf", "spf_w_sezonie"],
    cop_normalized_a7w35: ["cop_normalized_a7w35", "cop_genormaliseerd_a7w35", "cop_ramene_a_a7_w35", "cop_normalizzato_a7w35", "auf_a7w35_normierter_cop", "cop_przeliczony_na_a7w35"],
    cop_vs_datasheet_pct: ["cop_vs_datasheet_pct", "cop_par_rapport_a_la_fiche", "cop_vs_scheda_tecnica_pct", "cop_abweichung_vom_datenblatt_in_prozent", "cop_wzgledem_karty_katalogowej"],
    cop_degradation_status: ["cop_degradation_status", "cop_degradatiestatus", "baisse_du_cop", "stato_degrado_cop", "status_des_cop_ruckgangs", "stan_spadku_cop"],
    cop_trend_30d: ["cop_trend_30d", "tendance_du_cop_30_j", "tendenza_cop_30g", "cop_trend_uber_30_tage", "trend_cop_z_30_dni"],
    runtime_compressor_today: ["runtime_compressor_today", "compressorbedrijfstijd_vandaag", "marche_compresseur_aujourd_hui", "ore_compressore_oggi", "verdichterlaufzeit_heute", "dzisiejszy_czas_pracy_sprezarki"],
    runtime_buh_today: ["runtime_buh_today", "buh_bedrijfstijd_vandaag", "marche_appoint_aujourd_hui", "ore_buh_oggi", "heizstablaufzeit_heute", "dzisiejszy_czas_pracy_grzalki"],
    compressor_starts_today: ["compressor_starts_today", "compressorstarts_vandaag", "demarrages_compresseur_aujourd_hui", "avvii_compressore_oggi", "verdichterstarts_heute", "dzisiejsze_uruchomienia_sprezarki"],
    defrost_count_today: ["defrost_count_today", "ontdooiingen_vandaag", "degivrages_aujourd_hui", "conteggio_sbrinamenti_oggi", "abtauvorgange_heute", "dzisiejsza_liczba_odszranian"],
    defrost_duration_today: ["defrost_duration_today", "ontdooiingsduur_vandaag", "duree_de_degivrage_aujourd_hui", "durata_sbrinamenti_oggi", "abtaudauer_heute", "dzisiejszy_czas_odszraniania"],
    duty_cycle_today: ["duty_cycle_today", "duty_cycle_vandaag", "taux_de_marche_aujourd_hui", "ciclo_di_lavoro_oggi", "einschaltdauer_heute_in_prozent", "dzisiejszy_udzial_czasu_pracy"],
    electrical_energy_total_today: ["electrical_energy_total_today", "elektrische_energie_totaal_vandaag", "electricite_totale_aujourd_hui", "energia_elettrica_totale_oggi", "gesamtstromverbrauch_heute", "laczne_dzisiejsze_zuzycie_pradu"],
    cycles_today: ["cycles_today", "cycli_vandaag", "cycles_aujourd_hui", "cicli_oggi", "takte_heute", "dzisiejsze_cykle"],
    source_stale: ["source_stale", "bron_verouderd", "source_muette", "sorgente_obsoleta", "quelldaten_veraltet", "dane_zrodlowe_sa_nieaktualne"],
    compressor_running: ["compressor_running", "compressor_actief", "compresseur_en_marche", "compressore_attivo", "verdichter_lauft", "sprezarka_pracuje"],
    defrost_active: ["defrost_active", "defrost_actief", "degivrage_en_cours", "sbrinamento_attivo", "abtauung_aktiv", "trwa_odszranianie"],
    dhw_active: ["dhw_active", "sww_actief", "eau_chaude_en_cours", "acs_attivo", "warmwasserbereitung_aktiv", "podgrzewanie_cwu"],
    buh_active: ["buh_active", "buh_actief", "appoint_en_marche", "buh_attivo", "heizstab_aktiv", "grzalka_pracuje"],
    short_cycling_pattern: ["short_cycling_pattern", "kort_cyclisch_patroon", "serie_de_cycles_courts", "schema_cicli_brevi", "wiederholte_kurztakte", "powtarzajace_sie_krotkie_cykle"],
    high_cycle_rate: ["high_cycle_rate", "hoge_cyclusfrequentie", "frequence_de_cycles_elevee", "frequenza_cicli_alta", "hohe_taktfrequenz", "duza_czestotliwosc_cykli"],
    /* #547: today's expected electricity against what was used */
    heat_forecast: ["heat_forecast", "warmtevraag_prognose", "prevision_de_chauffage", "previsione_riscaldamento", "warmebedarfsprognose", "prognoza_zapotrzebowania_na_cieplo"],
    /* #574: who controls the heat pump (blueprints) */
    control: ["control", "regeling", "pilotage", "controllo", "steuerung", "sterowanie"],
    savings: ["savings", "besparing", "economies", "risparmio", "einsparung", "oszczednosci"],   /* #639: gain per blueprint */
    solar: ["solar", "zonne_aandeel", "part_solaire", "quota_solare", "energia_sloneczna"],   /* #641: the missed-solar advice */
    /* #596: forecast trim advice (opt-in, shadow mode) */
    dhw_usage: ["dhw_usage", "warmwaterverbruik", "consommation_d_eau_chaude", "consumo_di_acqua_calda", "warmwasserverbrauch", "zuzycie_cwu"],   /* #1570 */
    recommended_lwt_trim: ["recommended_lwt_trim", "aanbevolen_lwt_correctie", "correction_lwt_recommandee", "correzione_lwt_consigliata", "empfohlene_vorlaufkorrektur", "zalecana_korekta_temperatury_zasilania"],
  };
  const BINARY = ["compressor_running", "defrost_active", "dhw_active", "buh_active", "short_cycling_pattern", "high_cycle_rate", "source_stale"];
  const REQUIRED_ROLES = ["thermal_power_live", "hp_specs"];
  /* entities whose history feeds the graphs */
  const HISTORY_ROLES = ["thermal_power_live", "compressor_running", "defrost_active", "dhw_active", "buh_active"];
  const RANGES = { "30m": 1800, "1h": 3600, "3h": 10800, "6h": 21600, "12h": 43200, "24h": 86400 };
  const SPANS = Object.assign({ "10m": 600, "1h": 3600 }, RANGES);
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
  const on = (v) => ["on", "true", "1", "yes"].includes(String(v).toLowerCase());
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
      const pre = BINARY.includes(role) ? "binary_sensor." : "sensor.";
      let found = null;
      for (const id of Object.keys(ents)) {
        const e = ents[id];
        if (!e || e.disabled_by || e.platform !== DOMAIN || e.translation_key !== role) continue;
        if (id.indexOf(pre) !== 0 || !states[id]) continue;
        if (dev && e.device_id !== dev) continue;
        found = id; break;
      }
      if (!found && !dev) {
        const ids = Object.keys(states).filter((i) => i.indexOf(pre) === 0 && !ents[i]?.disabled_by);
        for (const sfx of SUFFIX[role]) {
          found = (prefix && ids.find((i) => i === pre + prefix + "_" + sfx))
            || (prefix ? null : ids.find((i) => i.indexOf(DOMAIN) !== -1 && i.endsWith("_" + sfx)) || ids.find((i) => i.endsWith("_" + sfx))) || null;
          if (found) { if (!prefix) prefix = found.slice(pre.length, found.length - sfx.length - 1); break; }
        }
      }
      out[role] = found;
    }
    return out;
  }

  /* HA can change the displayed unit of a POWER entity. Legacy snapshots
     without unit metadata use this integration's native thermal unit, kW. */
  const POWER_TO_KW = new Map([["mW", 1e-6], ["W", 1e-3], ["kW", 1], ["MW", 1e3], ["GW", 1e6], ["TW", 1e9]]);
  function thermalKw(state, unit) {
    const value = num(state), factor = POWER_TO_KW.get(unit ?? "kW");
    const kw = value === null || factor === undefined ? null : value * factor;
    return Number.isFinite(kw) ? kw : null;
  }
  // Only an explicit display payload can cross a measurement hold. Never
  // revive retained attributes, compute COP or combine asynchronous readings.
  /* one sample of thermal_power_live (state + attributes) */
  function sampleOf(t, state, a, unit = a?.unit_of_measurement) {
    const split = state === "unavailable" ? null : a?.split_power;
    const power = split ? (Number.isFinite(split.total_until) && t <= split.total_until ? num(split.total_w) : null) : null;
    const cop = split ? (Number.isFinite(split.cop_until) && t <= split.cop_until ? num(split.cop) : null) : null;
    const heat = split && a?.calculation_source === "power_cop" ? (split.cop_scope === "paired_total" && power > 0 && cop > 0 ? power * cop / 1000 : null) : thermalKw(state, unit);
    a = a?.report_hold ? P.liveUI.displayInputs(state, a, t) : state === "unavailable" ? {} : (a || {});
    return {
      t, kw: heat, power: split ? power : num(a.input_power_w), cop: split ? cop : num(a.input_cop),
      flow: num(a.input_flow_lmin), dt: num(a.input_dt_k), dtSigned: num(a.input_dt_signed_k), rps: num(a.input_rps),
      lwt: num(a.lwt_c), ret: num(a.return_c), out: num(a.outdoor_c),
      sp: num(a.lw_setpoint_c), room: num(a.room_c), roomSp: num(a.room_setpoint_c),
      liquid: num(a.refrigerant_liquid_c),
    };
  }

  // All room readings reaching the verdicts and Advice renderer must be Celsius.
  function roomC(value, unit) {
    const n = typeof value === "number" || (typeof value === "string" && value.trim()) ? Number(value) : NaN;
    if (!Number.isFinite(n)) return null;
    if (unit === "°F") return (n - 32) * 5 / 9;
    if (unit === "K") return n - 273.15;
    return unit === "°C" || unit == null ? n : null;   // legacy unitless room helpers
  }
  const parseHistory = (hist, ids, roomId, haTempUnit) => P.liveUI.parseHistory(hist, ids, roomId, haTempUnit);

  function toSpans(changes, now) {
    const spans = [];
    let start = null;
    for (const c of changes || []) {
      if (c.on && start === null) start = c.t;
      if (!c.on && start !== null) { spans.push({ from: start, to: c.t }); start = null; }
    }
    if (start !== null) spans.push({ from: start, to: now });
    return spans;
  }

  /* samples within [now - range, now]; a value holds until the next
     change (recorder semantics), so the last sample before the window
     is carried to its start. Spans clipped to the window. */
  function windowed(buf, now, range) {
    const from = now - (SPANS[range] || RANGES["3h"]);
    const samples = buf.samples.filter((s) => s.t >= from && s.t <= now);
    let prev = null;
    for (const s of buf.samples) { if (s.t < from) prev = s; else break; }
    if (prev && (!samples.length || samples[0].t > from)) samples.unshift(Object.assign({}, prev, { t: from }));
    const spans = {};
    for (const k of Object.keys(buf.spans || {})) {
      spans[k] = toSpans(buf.spans[k], now).filter((s) => s.to >= from)
        .map((s) => ({ from: Math.max(from, s.from), to: Math.min(now, s.to) }));
    }
    return { from, to: now, samples, spans };
  }

  const mean = (xs) => { const v = xs.filter((x) => x !== null && isFinite(x)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  /* time-weighted 10-min mean of a field over the time the compressor
     delivers heat (each value holds until the next sample) */
  function mean10(buf, now, field, span, any, minS) {
    const w = windowed(buf, now, span || "10m");
    let sum = 0, dur = 0;
    w.samples.forEach((s, i) => {
      const end = i + 1 < w.samples.length ? w.samples[i + 1].t : now;
      const v = s[field];
      if (!(any || s.kw > 0) || v === null || !isFinite(v) || end <= s.t) return;
      sum += v * (end - s.t); dur += end - s.t;
    });
    return dur > 0 && dur >= (minS || 0) ? sum / dur : null;
  }

  /* #623: how the water moves. ``rise`` = K per 10 min over the last 15 min
     of delivered heat (least squares, null with fewer than 3 samples or
     less than 5 min of them); ``stepUp`` = how far the target rose in the
     last 30 min (a new target needs time to be reached) */
  function motion(buf, now) {
    const w = buf.samples.filter((s) => s.t >= now - 900 && s.t <= now && s.kw > 0 && s.lwt !== null && isFinite(s.lwt));
    let rise = null;
    if (w.length >= 3 && w[w.length - 1].t - w[0].t >= 300) {
      const mt = mean(w.map((s) => s.t)), my = mean(w.map((s) => s.lwt));
      let sxy = 0, sxx = 0;
      for (const s of w) { sxy += (s.t - mt) * (s.lwt - my); sxx += (s.t - mt) ** 2; }
      rise = sxx > 0 ? (sxy / sxx) * 600 : null;
    }
    const sp = buf.samples.filter((s) => s.t >= now - 1800 && s.t <= now && s.sp !== null && isFinite(s.sp)).map((s) => s.sp);
    const stepUp = sp.length >= 2 ? sp[sp.length - 1] - Math.min(...sp) : 0;
    return { rise, stepUp };
  }

  /* least squares weighted by n: lwt = a + b * outdoor */
  function fitCurve(pts) {
    let sw = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
    for (const p of pts) {
      const w = p.n || 1; sw += w; sx += w * p.x; sy += w * p.y; sxx += w * p.x * p.x; sxy += w * p.x * p.y;
    }
    const den = sw * sxx - sx * sx;
    if (pts.length < 2 || !(sw > 0) || Math.abs(den) < 1e-9) return null;
    const b = (sw * sxy - sx * sy) / den;
    const xs = pts.map((p) => p.x), lo = Math.min(...xs), hi = Math.max(...xs);
    return { a: (sy - b * sx) / sw, b, lo, hi, spread: hi - lo };
  }

  /* heating-curve advice buckets {"0-2": {lwt, cop, n}} -> sorted points */
  const recentKey = (row, index) => num(row.ts) !== null && num(row.ts) > 0 ? "r" + num(row.ts) : "r" + index;
  function bucketPoints(buckets) {
    const out = [];
    for (const k of Object.keys(buckets || {})) {
      /* keys of bucket_for_outdoor: "-4--2", "0-2", "-10-" (below), "20+" */
      const m = /^(-?\d+)-(-?\d+)$/.exec(k);
      const b = buckets[k] || {};
      const x = m ? (parseFloat(m[1]) + parseFloat(m[2])) / 2 : k === "-10-" ? -11 : k === "20+" ? 21 : null;
      const lwt = num(b.lwt), cop = num(b.cop), paired = num(b.n_paired);
      if (x === null || lwt === null || (paired !== null && paired <= 0)) continue;
      out.push({ key: k, x, y: lwt, cop, n: paired ?? (num(b.n) || 0) });
    }
    return out.sort((a, b) => a.x - b.x);
  }

  /* expected COP from the datasheet points at (outdoor, lwt): per LWT line
     linear in outdoor between two points; outside the points (or with a
     single point, e.g. only A7) the nearest point is scaled with the
     Carnot ratio of the two conditions. Lines are interpolated in LWT. */
  function datasheetCop(points, outdoor, lwt) {
    if (!Array.isArray(points) || outdoor === null || lwt === null) return null;
    const byW = {};
    for (const p of points) {
      const w = num(p.t_lwc), a = num(p.t_out), c = num(p.cop);
      if (w === null || a === null || c === null) continue;
      (byW[w] = byW[w] || []).push({ a, c });
    }
    const atW = (list, w) => {
      list.sort((x, y) => x.a - y.a);
      const lo = list[0], hi = list[list.length - 1];
      if (list.length > 1 && outdoor >= lo.a && outdoor <= hi.a) {
        let i = 0;
        while (i < list.length - 2 && outdoor > list[i + 1].a) i++;
        const p0 = list[i], p1 = list[i + 1];
        return p0.c + (p1.c - p0.c) * (outdoor - p0.a) / (p1.a - p0.a);
      }
      const near = outdoor < lo.a ? lo : hi;
      const c0 = carnot(w, near.a), c1 = carnot(w, outdoor);
      return c0 && c1 ? near.c * (c1 / c0) : near.c;
    };
    const ws = Object.keys(byW).map(Number).sort((a, b) => a - b);
    if (!ws.length) return null;
    let lo = ws[0], hi = ws[ws.length - 1];
    for (const w of ws) { if (w <= lwt) lo = w; if (w >= lwt && hi >= w) hi = w; }
    if (lwt < ws[0]) hi = lo = ws[0];
    const top = ws[ws.length - 1];
    if (lwt > top) hi = lo = top;
    const c0 = atW(byW[lo], lo), c1 = atW(byW[hi], hi);
    let v = lo === hi ? c0 : c0 + (c1 - c0) * (lwt - lo) / (hi - lo);
    /* #569: above the top LWT carried down with Carnot (as the integration);
       below the lowest it is held there, never carried up */
    if (lwt > top) {
      const k0 = carnot(top, outdoor), k1 = carnot(lwt, outdoor);
      if (k0 && k1) v *= k1 / k0;
    }
    return v > 0 ? v * defrostDip(outdoor, points) : null;
  }

  /* #569: EN 14511 rates A7 without defrosting, A2 with it. Without a
     datasheet point between -7 and +7 C the reference drops by 9 % at
     +2 C, tapering to 0 at -7 and +7 C (median of the Daikin datasheets
     that publish A2/W35; same rule as the integration's physics.py). */
  const DEFROST_DIP = 0.09, DIP_PEAK = 2, DIP_LO = -7, DIP_HI = 7;
  function defrostDip(outdoor, points) {
    if ((points || []).some((p) => { const a = num(p && p.t_out); return a !== null && a > DIP_LO && a < DIP_HI; })) return 1;
    if (!(outdoor > DIP_LO && outdoor < DIP_HI)) return 1;
    const share = outdoor <= DIP_PEAK ? (outdoor - DIP_LO) / (DIP_PEAK - DIP_LO) : (DIP_HI - outdoor) / (DIP_HI - DIP_PEAK);
    return 1 - DEFROST_DIP * share;
  }

  function carnot(lwt, outdoor) {
    if (lwt === null || outdoor === null) return null;
    const tc = lwt + 2 + 273.15, te = outdoor - 6 + 273.15;
    return tc > te ? tc / (tc - te) : null;
  }
  function dtZone(hass) {
    const zone = hass.config?.time_zone;
    if (typeof zone !== "string") return null;
    try { return new Intl.DateTimeFormat("en", { timeZone:zone }).resolvedOptions().timeZone; }
    catch (err) { return null; }
  }

  function buildModel(hass, config, buf, now, range, history = {}) {
    const ids = resolveEntities(hass, config);
    const st = (role) => (ids[role] && hass.states[ids[role]]) || null;
    const at = (role) => (st(role) && st(role).attributes) || {};
    const val = (role) => num(st(role) && st(role).state);
    const isOn = (role) => !!(st(role) && on(st(role).state));
    const lang = pickLang(hass, config, at("cycle_state"));
    const ok = REQUIRED_ROLES.every((r) => ids[r]);
    const specs = at("hp_specs");
    const tp = st("thermal_power_live");
    const live = sampleOf(now, tp && tp.state, tp && tp.attributes);
    live.displayOnly = !!tp?.attributes?.display_readings;
    if (live.displayOnly) live.reportedHeat = num(P.liveUI.displayInputs(tp.state, tp.attributes, now).reported_heat_kw);
    live.inputOperationMode = tp?.attributes?.input_operation_mode;
    /* Source flags can veto published input, not prove freshness in their absence. */
    live.hydraulicsUnavailable = isOn("source_stale") || tp?.attributes?.hydraulics_source_unavailable === true;
    live.unavailableHydraulicInputs = Array.isArray(tp?.attributes?.unavailable_hydraulic_inputs) ? tp.attributes.unavailable_hydraulic_inputs : [];
    const obs = tp?.attributes?.hydraulic_observation;
    const valid = obs?.valid_until;
    const fresh = k => Number.isFinite(valid?.[k]) && now < valid[k] && valid[k] <= now + 90;
    if (valid) live.unavailableHydraulicInputs = live.unavailableHydraulicInputs.concat(
      ["flow", "supply", "return"].filter(k => !fresh(k)));
    live.pauseWater = tp?.attributes?.hydraulics_assisted === true || (valid && !fresh("operation"));
    if (["flow", "supply", "return", "operation", "meter"].every(fresh)) live.steady = obs.steady;
    const adv = at("heating_curve_advice");
    const cur = st("current_cycle");
    const mode = cur && ["heating", "dhw", "cooling"].includes(cur.state) ? cur.state : null;
    live.cycleOpen = isOn("compressor_running") || !!mode;
    live.mode = isOn("dhw_active") ? "dhw" : mode;
    live.defrost = isOn("defrost_active");
    live.buh = isOn("buh_active");
    const auxiliaryActive = live.defrost || isOn("dhw_active") || live.buh;
    live.compressorOff = st("compressor_running")?.state === "off";
    live.compressorOffWithoutAux = live.compressorOff && !auxiliaryActive;
    // Compressor off does not exclude other heat (e.g. hybrid gas operation).
    const frozenStop = tp?.attributes?.hydraulics_frozen_stop_observed === true
      && !live.hydraulicsUnavailable && tp.state !== "unavailable" && tp.attributes.input_rps === 0;
    live.running = live.cycleOpen && !(frozenStop && !auxiliaryActive);
    /* the unit runs the backup heater during a defrost and while it wins the
       water temperature back: part of the defrost, nothing to act on */
    const lastDefrost = num(at("defrost_count_today").last_defrost_ts);
    live.buhDefrost = live.buh && (live.defrost || (lastDefrost !== null && lastDefrost <= now && now - lastDefrost <= DEFROST_BUH_RECOVERY_S + 1200));
    live.target = num(adv.huidige_setpoint) !== null ? num(adv.huidige_setpoint) : live.sp;
    live.started = num(at("current_cycle").started_at);
    live.source = (tp && tp.attributes && tp.attributes.calculation_source) || null;
    /* #613: where the room setpoint comes from (entity / controller / profile) */
    live.roomSpSrc = (tp && tp.attributes && tp.attributes.room_setpoint_source) || null;
    live.lwt10 = mean10(buf, now, "lwt");
    /* #623: the room over the last hour (30 min of it at least) */
    live.room1h = mean10(buf, now, "room", "1h", true, 1800);
    /* #623: warming up, a raised target, a recent defrost: not a shortfall */
    const mo = motion(buf, now);
    live.rise = mo.rise; live.stepUp = mo.stepUp;
    live.sinceDefrost = lastDefrost !== null && now >= lastDefrost ? now - lastDefrost : null;
    live.win = P.assess ? P.assess.settledWindow(buf, now) : null;   /* the settled last hour */
    live.cop10 = mean10(buf, now, "cop");
    live.power10 = mean10(buf, now, "power");
    live.kw10 = mean10(buf, now, "kw");
    /* card options: a room sensor or room thermostat (room_entity) and the
       Daikin climate entity of the leaving water or its offset (climate_entity) */
    const ent = (id) => (typeof id === "string" && hass.states[id]) || null;
    const roomE = ent(config && config.room_entity), clE = ent(config && config.climate_entity);
    const units = hass.config && hass.config.unit_system;
    if (roomE) {
      const ra = roomE.attributes || {}, th = config.room_entity.startsWith("climate.");
      const roomUnit = th ? ra.temperature_unit ?? units?.temperature : ra.unit_of_measurement;
      const available = !["unknown", "unavailable"].includes(roomE.state);
      const rt = available ? roomC(th ? ra.current_temperature : roomE.state, roomUnit) : null;
      if (rt !== null) live.room = rt;
      /* #623: the hour of this entity, never the integration's other sensor */
      const rs = (buf.room || []).slice(), ru = Date.parse(roomE.last_updated || "") / 1000 || now;
      if (rt !== null && (!rs.length || ru > rs[rs.length - 1].t)) rs.push({ t: ru, room: rt });
      live.room1h = rt !== null && buf.room ? mean10({ samples: rs, spans: {} }, now, "room", "1h", true, 1800) : null;
      const roomTarget = th && available ? roomC(ra.temperature, roomUnit) : null;
      if (roomTarget !== null) { live.roomSp = roomTarget; live.roomSpSrc = "card"; }
    }
    const ca = (clE && clE.attributes) || {};
    /* #661: a number entity (Onecta v6.2+ leaving water offset) or an
       input_number holds its value in the state and min / max / step */
    const isNum = clE && /^(input_)?number\./.test(config.climate_entity);
    // Number services use the entity's state unit; climate uses HA's displayed unit.
    // Legacy offsets and unitless helpers use Celsius, regardless of the HA system unit.
    const unit = isNum ? ca.unit_of_measurement || "°C" : ca.temperature_unit || (units && units.temperature) || "°C";
    const step = num(isNum ? ca.step : ca.target_temp_step);
    const control = !clE ? null : {
      id: config.climate_entity, name: ca.friendly_name || config.climate_entity,
      value: ["unknown", "unavailable"].includes(clE.state) ? null : num(isNum ? clE.state : ca.temperature),
      min: num(isNum ? ca.min : ca.min_temp), max: num(isNum ? ca.max : ca.max_temp),
      step: step > 0 ? step : 1, unit, off: !isNum && clE.state === "off",
      domain: config.climate_entity.split(".")[0],
    };
    const pts = bucketPoints(adv.buckets);
    return {
      ids, ok, lang, now, range, control, offline: hass.connected === false, roomEntity: !!roomE, timeZone: hass.config && hass.config.time_zone,
      ctl: P.control ? P.control.model(hass, st("control"), st("savings")) : null,
      missed: (st("solar") && (st("solar").attributes || {}).missed) || null,   /* #641: only without a Solar boost blueprint */
      admin: hass?.user?.is_admin === true,   /* #645 PR2: Dismiss only for an administrator */
      trim: st("recommended_lwt_trim") || null,
      model: specs.model ? String(specs.model).toUpperCase() : "",
      meta: [specs.family, num(specs.kw) ? num(specs.kw) + " kW" : "", specs.refrigerant]
        .filter((x) => x && String(x) !== "None").join(" · "),
      specs: {
        lwtMin: num(specs.lwt_min), lwtMax: num(specs.lwt_max), outMin: num(specs.outdoor_min_c),
        outMax: num(specs.outdoor_max_c), nomCop: num(specs.nom_cop), scop35: num(specs.scop_w35),
        scop55: num(specs.scop_w55), buhAbove: num(specs.buh_above_c), defrostBelow: num(specs.defrost_below_c),
        offAbove: num(specs.off_above_c), kw: num(specs.kw), points: Array.isArray(specs.points) ? specs.points : [],
        /* #623: top compressor speed (model profile, else learned from the runs) */
        rpsMax: num(specs.rps_max) !== null ? num(specs.rps_max) : num((specs.rps_learned || {}).rps_max),
        minFlow: num(config && config.min_flow),
        /* Card reference, integration reference, then the 5 K default. */
        dtTarget: (() => {
          for (const d of [num(config && config.target_dt), num(specs.target_dt_k)]) if (d !== null && d >= 2 && d <= 15) return d;
          return 5;
        })(),
      },
      live,
      win: P.liveWindow ? P.liveWindow.slice(buf, P.liveWindow.window({ ...history, range },
        P.liveWindow.bounds(now))) : windowed(buf, now, range), day: windowed(buf, now, "24h"),
      liveEvents: P.liveWindow ? P.liveWindow.events(buf, P.liveWindow.bounds(now)) : [],
      liveSample: history.sample ?? null,
      liveHasLiquid: buf.samples.some(p => Number.isFinite(p.liquid) && Number.isFinite(p.lwt) && p.kw > 0),
      liveTimeZone: dtZone(hass),
      advice: {
        state: (st("heating_curve_advice") && st("heating_curve_advice").state) || "unknown",
        reason: adv.reason || "", step: num(adv.step_c) || 0, delta: num(adv.delta_c), target: num(adv.doel_setpoint),
        setpoint: num(adv.huidige_setpoint), optimal: num(adv.optimale_lwt), lwt: num(adv.huidige_lwt),
        saving: num(adv.besparing_cop_pct), comfort: num(adv.comfort_impact), confidence: num(adv.betrouwbaarheid),
        bucket: adv.bucket || null, samples: num(adv.samples), tracking: num(adv.tracking_error),
        comfortCap: num(adv.comfort_cap), suppressed: adv.suppressed_by || null,
      },
      curve: {
        pts, fit: fitCurve(pts), recentAll: at("cop_curve_recent").points || [],
        recent: (at("cop_curve_recent").points || []).filter((p) => p && p.mode === "heating"),
        two: at("heating_curve_advice").curve_2pt || null,   /* #660: advised two-point curve, daily points */
      },
      room: at("dhw_usage").room_recovery || null,   /* #1570 */
      today: {
        cop: val("cop_combined_today"), copHeating: val("cop_today"),
        ...P.ui.todayEnergy(at("electrical_energy_total_today")),
        runtime_s: durationSeconds(st("runtime_compressor_today")), buh_s: durationSeconds(st("runtime_buh_today")),
        /* BUH time outside a defrost and its recovery (older integrations: all of it) */
        buhOut: num(at("runtime_buh_today").outside_defrost_s) !== null ? num(at("runtime_buh_today").outside_defrost_s) : durationSeconds(st("runtime_buh_today")),
        buhDefrost: num(at("runtime_buh_today").defrost_s),
        starts: val("compressor_starts_today"), startsHour: num(at("compressor_starts_today").starts_last_hour),
        defrosts: val("defrost_count_today"), defrostLearning: at("defrost_count_today").defrost_learning, defrost_s: durationSeconds(st("defrost_duration_today")),
        duty: val("duty_cycle_today"), dutyBand: at("duty_cycle_today").band || null,
        cycles: num(at("cycles_today").non_transient_cycles_today) ?? val("cycles_today"), shortRuns: num(at("cycles_today").short_runs),
        avgRun: num(at("cycles_today").avg_duration_min),
        shortPattern: isOn("short_cycling_pattern"), highRate: isOn("high_cycle_rate"),
        /* #547: expected so far / today, the delta and tomorrow */
        expect: st("heat_forecast") && num(at("heat_forecast").expected_so_far_kwh) !== null ? {
          day: val("heat_forecast"), soFar: num(at("heat_forecast").heating_expected_so_far_kwh),
          act: num(at("heat_forecast").heating_so_far_kwh), pct: num(at("heat_forecast").heating_delta_pct),
          tm: num(at("heat_forecast").tomorrow_el_kwh), tmCop: num(at("heat_forecast").tomorrow_cop),
          conf: at("heat_forecast").confidence || null,
        } : null,
        /* no weather entity, or one that could not be read: the card asks for one */
        wx: !st("heat_forecast") ? null : !at("heat_forecast").weather_entity ? { k: "none" }
          : at("heat_forecast").weather_error ? { k: "err", e: String(at("heat_forecast").weather_entity) } : null,
      },
      eff: {
        day: val("cop_mean_day"), week: val("cop_mean_week"), month: val("cop_mean_month"),
        byMode: at("cop_mean_week").by_mode || {},
        p10: num(at("cop_mean_week").cop_p10), p90: num(at("cop_mean_week").cop_p90),
        spf: val("spf_season"), spfYtd: num(at("spf_season").spf_ytd), scop365: num(at("spf_season").scop_365d),
        norm: tp?.attributes?.split_power && live.cop === null ? null : val("cop_normalized_a7w35"),
        vsSheet: tp?.attributes?.split_power && live.cop === null ? null : val("cop_vs_datasheet_pct"),
        band: at("cop_vs_datasheet_pct").band || null,
        /* #569: the COP divides by ESPAltherma's estimate (no meter) */
        powerEst: at("cop_vs_datasheet_pct").power_estimated === true,
        degr: (st("cop_degradation_status") && st("cop_degradation_status").state) || null,
        degrWeek: num(at("cop_degradation_status").week_pct),
        trend: val("cop_trend_30d"), trendValid: at("cop_trend_30d").valid === true,
      },
    };
  }
  const appendLive = (buf, hass, ids, now) => P.liveUI.appendLive(buf, hass, ids, now);
  Object.assign(P, {
    data: {
      DOMAIN, LANGS, SUFFIX, BINARY, REQUIRED_ROLES, HISTORY_ROLES, RANGES,
      esc, num, on, mean, pickLang, resolveEntities, sampleOf, roomC, parseHistory, toSpans, windowed,
      mean10, motion, fitCurve, bucketPoints, recentKey, datasheetCop, defrostDip, carnot, buildModel, appendLive,
    },
  });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
