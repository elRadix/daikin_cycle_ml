/*
 * Daikin Cycle ML — Building card: entities and the view model. Part of
 * custom:daikin-building-card (see daikin-building-card.js). Pure
 * functions, no DOM: tested under Node.
 *
 * Everything comes from the integration's sensors (#495): the measured
 * heat loss (building_heat_loss, with one point per valid day in an
 * unrecorded attribute, R401), the peak and specific load with the home
 * profile, and the degree days. Nothing is computed that the integration
 * does not already publish, except the fitted line of the chart.
 */
(function () {
  "use strict";

  const P = (window.DaikinBuildingCardParts = window.DaikinBuildingCardParts || {});
  const DOMAIN = "daikin_cycle_ml";
  const LANGS = ["en", "nl", "fr", "it", "de", "pl"];
  const TABS = ["live", "overview", "battery", "heat_loss", "degree_days", "profile"];
  const MIN_DAYS = 14;
  const SUFFIX = {
    building_heat_loss: ["building_heat_loss", "warmteverlies_woning", "deperditions_du_logement", "dispersione_termica_edificio", "warmeverlust_des_gebaudes", "straty_ciepla_budynku"],
    building_peak_load: ["building_peak_load", "piekvermogen_woning", "puissance_de_pointe_du_logement", "carico_di_picco_edificio", "spitzenlast_des_gebaudes", "szczytowe_obciazenie_cieplne_budynku"],
    building_specific_load: ["building_specific_load", "specifiek_vermogen_woning", "puissance_specifique_du_logement", "carico_specifico_edificio", "spezifische_heizlast_des_gebaudes", "jednostkowe_obciazenie_cieplne_budynku"],
    degree_days_today: ["degree_days_today", "graaddagen_vandaag", "degres_jours_aujourd_hui", "gradi_giorno_oggi", "gradtage_heute", "dzisiejsze_stopniodni"],
    heat_per_degree_day: ["heat_per_degree_day", "warmte_per_graaddag", "chaleur_par_degre_jour", "calore_per_grado_giorno", "warmemenge_pro_gradtag", "cieplo_na_stopniodzien"],
    building_heat_balance: ["building_heat_balance", "warmtebalans_woning", "bilan_thermique_du_logement", "bilancio_termico_edificio", "warmebilanz_des_gebaudes", "bilans_cieplny_budynku"],
    hp_specs: ["hp_specs", "wp_specs", "caracteristiques_de_la_pac", "specifiche_pdc", "technische_daten_der_warmepumpe", "dane_techniczne_pompy_ciepla"],
    cycle_state: ["cycle_state", "cyclus_status", "etat_du_cycle", "stato_ciclo", "taktstatus", "stan_cyklu"],
    /* the Live tab: what the heat pump does now */
    thermal_power_live: ["thermal_power_live", "thermisch_vermogen_live", "puissance_thermique_instantanee", "potenza_termica_istantanea", "aktuelle_warmeleistung", "biezaca_moc_cieplna"],
    compressor_running: ["compressor_running", "compressor_actief", "compresseur_en_marche", "compressore_attivo", "verdichter_lauft", "sprezarka_pracuje"],
    defrost_active: ["defrost_active", "defrost_actief", "degivrage_en_cours", "sbrinamento_attivo", "abtauung_aktiv", "trwa_odszranianie"],
    dhw_active: ["dhw_active", "sww_actief", "eau_chaude_en_cours", "acs_attivo", "warmwasserbereitung_aktiv", "podgrzewanie_cwu"],
    heating_active: ["heating_active", "verwarming_actief", "chauffage_en_cours", "riscaldamento_attivo", "heizbetrieb_aktiv", "aktywne_ogrzewanie"],
    cooling_active: ["cooling_active", "koeling_actief", "rafraichissement_en_cours", "raffrescamento_attivo", "kuhlbetrieb_aktiv", "aktywne_chlodzenie"],
    buh_active: ["buh_active", "buh_actief", "appoint_en_marche", "buh_attivo", "heizstab_aktiv", "grzalka_pracuje"],
    hybrid_mode: ["hybrid_mode", "mode_hybride", "modalita_ibrida", "hybridbetrieb", "tryb_hybrydowy"],
    /* #547: today's expected electricity and the progress so far */
    heat_forecast: ["heat_forecast", "warmtevraag_prognose", "prevision_de_chauffage", "previsione_riscaldamento", "warmebedarfsprognose", "prognoza_zapotrzebowania_na_cieplo"],
  };
  const BINARY = ["compressor_running", "defrost_active", "dhw_active", "heating_active", "cooling_active", "buh_active"];
  /* #571: the fields of Configure → Home profile, in its order, grouped */
  const PROFILE = ["floor_area_m2", "home_type", "build_period", "heating_system", "screed_thickness_cm",
    "floor_heating_area_m2", "design_temp_c", "ref_indoor_c", "calc_heat_loss_w", "outdoor_sensor_entity", "room_source", "weather_entity"];
  const GROUPS = [["house", ["floor_area_m2", "home_type", "build_period"]],
    ["emitters", ["heating_system", "screed_thickness_cm", "floor_heating_area_m2"]],   /* #655 */
    ["design", ["design_temp_c", "ref_indoor_c", "calc_heat_loss_w"]],
    ["sources", ["outdoor_sensor_entity", "room_source", "weather_entity"]]];
  /* the profile form on the card (#495): field -> kind, range or choices */
  const FORM = {
    floor_area_m2: { num: [0, 2000, 1], unit: "m²" }, screed_thickness_cm: { num: [0, 20, 0.5], unit: "cm" },
    floor_heating_area_m2: { num: [0, 2000, 1], unit: "m²" },
    /* dflt: what the integration uses when the field is empty (as Configure shows it) */
    design_temp_c: { num: [-25, 5, 0.5], dflt: -7, unit: "°C" }, ref_indoor_c: { num: [15, 24, 0.5], dflt: 20, unit: "°C" },
    calc_heat_loss_w: { num: [0, 40000, 100], unit: "W" },
    home_type: { opts: ["unknown", "detached", "semi_detached", "terraced", "apartment", "bungalow"] },
    build_period: { opts: ["unknown", "before_1975", "1975_1995", "1996_2014", "2015_later", "renovated"] },
    heating_system: { opts: ["unknown", "underfloor", "radiators", "mixed", "fan_coils"] },
    room_source: { opts: ["auto", "sensor", "unit", "combined"] },
    outdoor_sensor_entity: { entity: "sensor" }, weather_entity: { entity: "weather" },
  };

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
      const dom = BINARY.includes(role) ? "binary_sensor." : "sensor.";
      for (const id of Object.keys(ents)) {
        const e = ents[id];
        if (!e || e.disabled_by || e.platform !== DOMAIN || e.translation_key !== role || id.indexOf(dom) !== 0 || !states[id]) continue;
        if (dev && e.device_id !== dev) continue;
        found = id; break;
      }
      if (!found && !dev) {
        const ids = Object.keys(states).filter((i) => i.indexOf(dom) === 0 && !ents[i]?.disabled_by);
        for (const sfx of SUFFIX[role]) {
          found = (prefix && ids.find((i) => i === dom + prefix + "_" + sfx))
            || (prefix ? null : ids.find((i) => i.indexOf(DOMAIN) !== -1 && i.endsWith("_" + sfx)) || ids.find((i) => i.endsWith("_" + sfx))) || null;
          if (found) { if (!prefix) prefix = found.slice(dom.length, found.length - sfx.length - 1); break; }
        }
      }
      out[role] = found;
    }
    return out;
  }

  function fill(tpl, vars) {
    return String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] !== undefined ? vars[k] : m));
  }

  /* installer's calculation against the measured peak: within 15 % is close */
  function installerVerdict(pct) {
    if (pct === null) return null;
    return Math.abs(pct) <= 15 ? "close" : pct < 0 ? "below" : "above";
  }

  /* "19 % below", never "-19 % below"; only "close" keeps the sign (#1881) */
  function installerText(m, f) {
    const d = m.installer === "close" ? m.peak.diff : Math.abs(m.peak.diff);
    return fill(m.T.inst[m.installer], { p: (m.installer === "close" && d > 0 ? "+" : "") + f(d, 0) + " %" });
  }

  /* the chart: points (kW against K) and the fitted line at the mean sun */
  function chart(points, hl) {
    const pts = (Array.isArray(points) ? points : [])
      .map((p) => ({ day: p.day, x: num(p.dt_k), y: num(p.p_w), sun: num(p.sun) || 0,
        cov: num(p.cov) === null ? 1 : num(p.cov), rec: !!p.rec }))
      .filter((p) => p.x !== null && p.y !== null)
      .map((p) => Object.assign(p, { y: p.y / 1000 }));
    if (!pts.length) return null;
    const ua = num(hl.ua_w_k), g = num(hl.gains_w) || 0, s = num(hl.solar_w) || 0;
    const sun = pts.reduce((a, p) => a + p.sun, 0) / pts.length;
    const xs = pts.map((p) => p.x);
    const lo = Math.min(...xs), hi = Math.max(...xs);
    const line = ua !== null ? [lo, hi].map((x) => ({ x, y: (ua * x - g - s * sun) / 1000 })) : null;
    return { pts, line, newest: pts[0].day || null };
  }

  function buildModel(hass, config, ui) {
    const ids = resolveEntities(hass, config);
    const st = (role) => (ids[role] && hass.states[ids[role]]) || null;
    const at = (role) => (st(role) && st(role).attributes) || {};
    const val = (role) => num(st(role) && st(role).state);
    const lang = pickLang(hass, config, at("cycle_state"));
    const T = (P.i18n && (P.i18n[lang] || P.i18n.en)) || {};
    const tab = TABS.includes(ui && ui.tab) ? ui.tab : TABS.includes(config && config.default_tab) ? config.default_tab : "live";
    const specs = at("hp_specs");
    const hl = at("building_heat_loss"), peak = at("building_peak_load"), spec = at("building_specific_load");
    const dd = at("degree_days_today"), hpd = at("heat_per_degree_day");
    const m = {
      lang, T, ids, tab, tabs: TABS, ok: !!ids.building_heat_loss,
      model: specs.model ? String(specs.model).toUpperCase() : "",
    };
    m.ua = val("building_heat_loss");
    m.published = !!hl.published && m.ua !== null;
    m.scatter = m.published && hl.scatter === true;
    const lu = num(hl.ua_w_k_learning);
    m.learning = m.published || lu === null || lu <= 0 ? null : lu;        /* #571: never a negative heat loss */
    m.reason = hl.reason || null;
    m.validDays = num(hl.valid_days) || 0;
    m.minDays = MIN_DAYS;
    m.fit = {
      sigma: num(hl.sigma_w_k), gains: num(hl.gains_w), solar: num(hl.solar_w), r2: num(hl.r2),
      balance: num(hl.balance_point_c), tIn: num(hl.t_in_mean),
      tOut: Array.isArray(hl.t_out_range) ? hl.t_out_range.map(num) : null,
      reconstructed: num(hl.reconstructed_days) || 0,
      rejected: Object.entries(hl.rejected || {}).filter(([, n]) => num(n) > 0).sort((a, b) => b[1] - a[1]),
    };
    m.chart = chart(hl.points, Object.assign({}, hl, { ua_w_k: m.published ? m.ua : m.learning }));
    m.peak = {
      kw: val("building_peak_load"), comfort: num(peak.at_comfort_kw), design: num(peak.design_temp_c),
      ref: num(peak.ref_indoor_c), calc: num(peak.installer_calc_w), diff: num(peak.installer_diff_pct),
    };
    m.installer = installerVerdict(m.peak.diff);
    const profile = peak.profile || {};
    m.profile = PROFILE.map((k) => ({ k, v: profile[k] === undefined ? null : profile[k] }));
    m.areaSet = num(profile.floor_area_m2) > 0 ? num(profile.floor_area_m2) : null;
    const w_m2 = val("building_specific_load"), area = num(spec.floor_area_m2);
    const checkedArea = area ?? m.areaSet;
    const suspect = checkedArea !== null && (checkedArea < 30 || (w_m2 !== null && w_m2 > 250));
    m.specific = { w_m2, area, checkedArea, suspect, cls: m.published && !suspect ? spec["class"] || null : null };
    m.profileSet = m.profile.some((p) => p.v !== null && p.v !== 0 && p.v !== "unknown");
    /* #495 PR 7: live heat balance and the floor battery */
    const hb = at("building_heat_balance"), turnoverAdvice = hl.turnover_advice || {};
    const emitters = String(profile.heating_system || "unknown");
    m.battery = {
      /* only radiators or fan coils: no floor that stores the heat */
      floor: num(hb.capacity_kwh) !== null || /unknown|mixed|underfloor/.test(emitters),
      ok: !!ids.building_heat_balance, mode: hb.mode || null, flow: hb.flow || null,
      balance: val("building_heat_balance"), heat: num(hb.heat_pump_kw), loss: num(hb.house_loss_kw),
      stored: num(hb.stored_kwh), capacity: num(hb.capacity_kwh), level: num(hb.level_pct), settled: !!hb.settled,
      keeps: num(hb.keeps_warm_min), keepsFrom: hb.keeps_from || null, cools: num(hb.house_cools_1k_h), nights: num(hb.house_nights) || 0, turnover: num(hb.turnover_c), limit: num(hb.heating_limit_c),
      turnoverEstimate: m.published && turnoverAdvice.source === "datasheet" ? num(turnoverAdvice.temperature_c) : null,
      indoor: num(hb.indoor_c), outdoor: num(hb.outdoor_c),
      screed: num(hb.screed_cm), screedAssumed: !!hb.screed_assumed,
    };
    m.dd = {
      scheme: dd.scheme || hpd.scheme || "", today: val("degree_days_today"), yesterday: num(dd.yesterday),
      season: num(dd.season_dd), since: dd.season_since || "", outdoor: num(dd.outdoor_mean_today),
      perDd: val("heat_per_degree_day"),
      windows: ["week", "month", "season"].map((w) => Object.assign({ w }, hpd[w] || {})),
      /* a last season without days (first season of use) is not shown */
      last: hpd.last_season && num(hpd.last_season.days) > 0 ? hpd.last_season : null,
    };
    m.night = { ua: num(hl.ua_night_w_k), n: num(hl.nights) || 0 };
    m.entryId = entryOf(hass, ids);
    m.profileWritable = hass.user?.is_admin === true && !!m.entryId && hass.connected !== false;
    m.form = (ui && ui.form) || {};
    m.ui = ui || {};
    m.live = P.live ? P.live.model(hass, config, ids, m) : null;
    return m;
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

  /* service data for set_home_profile from the form's raw values: an empty
     number clears the field (null), the rest is sent as typed */
  function profileRequest(values, entryId) {
    const out = {};
    for (const [k, raw] of Object.entries(values || {})) {
      const f = FORM[k];
      if (!f) continue;
      if (f.num) {
        const v = String(raw).trim() === "" ? null : num(String(raw).replace(",", "."));
        if (v !== null && (v < f.num[0] || v > f.num[1])) return { error: k };
        out[k] = v;
      } else if (f.entity) out[k] = String(raw).trim() || null;
      else if (f.opts.includes(raw)) out[k] = raw;
    }
    if (entryId) out.entry_id = entryId;
    return { data: out };
  }

  Object.assign(P, { model: { DOMAIN, LANGS, TABS, SUFFIX, BINARY, PROFILE, GROUPS, FORM, MIN_DAYS, esc, num, fill, pickLang,
    resolveEntities, entryOf, profileRequest, installerVerdict, installerText, chart, buildModel } });
  if (window.__dcmBuildingBoot) window.__dcmBuildingBoot();
})();
