/*
 * Daikin Efficiency card — the Control tab (#574).
 *
 * Who controls the heat pump (you, a blueprint, something else), how every
 * official blueprint is doing (stabilizing / good / watch / act and why),
 * which ones are paused because another one steers the same thing, an on /
 * off switch per blueprint (daikin_cycle_ml.set_blueprint_active: turning
 * one on turns off the ones it would fight), the changes of the last 24 h
 * and the settings that suit this house. Data: the control sensor.
 * #596: the forecast trim advice (opt-in, shadow mode) with its on / off
 * button (set_card_settings). Data: the recommended_lwt_trim sensor.
 * #645 PR2: the advice of blueprints in Advise mode (what, best time,
 * saving or loss, confidence, why), this week's advice score and Dismiss
 * (daikin_cycle_ml.dismiss_advice, an administrator). Data: the control
 * sensor's advice / advice_score. #645 PR4: Apply for a blueprint in Ask
 * mode (daikin_cycle_ml.approve_advice); approved advice waits for the
 * blueprint to apply it.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  /* M7.5: the same ref as engine/blueprint_tuning.py BLUEPRINT_REF (beta serves its own blueprints) */
  const REF = "beta";
  const GUIDE = `https://github.com/elRadix/daikin_cycle_ml/blob/${REF}/docs/BLUEPRINTS.md`;
  /* #611: the official blueprints, in the order a new user should try them,
     with Home Assistant's import link (the same URLs as docs/BLUEPRINTS.md) */
  const CATALOG = [["damped_lwt_comfort_trim", "automation"], ["room_temp_climate_start_stop", "automation"],
    ["mild_weather_turnover_guard", "automation"], ["learning_phase_guard", "automation"], ["p1p2_curve_sync", "script"],
    ["smart_hot_water", "automation"], ["solar_boost", "automation"], ["cheap_hours_preheat", "automation"]];
  const BP_SRC = `https://github.com/elRadix/daikin_cycle_ml/blob/${REF}/blueprints/`;
  const MY_BLUEPRINTS = "https://my.home-assistant.io/redirect/blueprints/";
  const DOCS = `https://github.com/elRadix/daikin_cycle_ml/blob/${REF}/docs/blueprints/`;
  const manualUrl = (id) => DOCS + encodeURIComponent(id) + "/README.md";
  const importUrl = (id, kind) => "https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url="
    + encodeURIComponent(`${BP_SRC}${kind}/daikin_cycle_ml/${id}.yaml`);
  const LVL = { act: "bad", watch: "watch", stabilizing: "info", good: "good", blocked: "info", off: "info", waiting: "info", idle: "info" };
  const ICON = { good: "✅", watch: "⚠️", bad: "⛔", info: "ℹ️" };
  const SUGG = ["cooldown_h", "deadband_k", "offset", "lwt", "hysteresis_k", "min_on_min", "min_off_min", "frost_guard_c", "turnover_c", "guard_hysteresis_k"];

  const tr = (lang) => P.ctltext.T[lang] || P.ctltext.T.en;
  const has = (lang) => !!P.ctltext.T[lang];
  /* the control sensor + names and states of the blueprint automations (from buildModel) */
  function model(hass, st, sv) {
    if (!st) return null;
    const a = st.attributes || {}, names = {};
    const autos = new Set(Object.keys(a.blueprints || {}).concat(Object.keys(a.controllers || {}), a.active || [],
      (a.advice || []).map((r) => r && r.automation).filter(Boolean)));
    for (const c of (a.changes || []).concat(a.log || [], a.held || [], a.released || [])) { if (c && c.entity) autos.add(c.entity); if (c && c.automation) autos.add(c.automation); }
    const edit = {};
    for (const id of autos) {
      const s = hass && hass.states && hass.states[id];
      names[id] = (s && s.attributes && s.attributes.friendly_name) || id;
      /* #617: where Home Assistant edits it (a YAML automation without id has none) */
      if (id.startsWith("script.")) edit[id] = "/config/script/edit/" + id.slice(7);
      else if (id.startsWith("automation.") && s && s.attributes && s.attributes.id) edit[id] = "/config/automation/edit/" + encodeURIComponent(String(s.attributes.id));
    }
    const gain = (sv && sv.attributes && sv.attributes.controllers) || {};   /* #639 / #652: the ledger per blueprint */
    return { state: st.state, a, names, edit, gain, cur: (hass && hass.config && hass.config.currency) || "EUR" };
  }

  /* the tab's dot: act -> bad, watch or a change by hand on a controlled setting -> watch */
  function level(m) {
    const c = m && m.ctl;
    if (!c) return null;
    if (c.a.verdict === "act") return "bad";
    return c.a.verdict === "watch" || c.state === "mixed" ? "watch" : null;
  }

  /* The owner of this card's configured actuator, not a recently seen controller. */
  function curveOwner(m) {
    const c = m && m.ctl;
    if (!c || !m.control) return null;
    const auto = (c.a.controlled_entities || {})[m.control.id];
    const ctrl = (c.a.controllers || {})[auto] || {};
    return auto && (ctrl.role === "lwt_offset" || ctrl.role === "curve") ? { id: auto, name: c.names[auto] || auto } : null;
  }

  /* Only the backend resolves actuator aliases and scopes these conflicts. */
  function wouldTurnOff(bps, auto) {
    return ((bps || {})[auto] || {}).activation_conflicts || [];
  }

  const val = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));
  const chg = (x) => (x.old === undefined && x.new === undefined ? "" : `${val(x.old)} → ${val(x.new)}`);

  function trimArrival(ctrl, bp, t, f) {
    const hint = ctrl.heat_arrival_shadow;
    if (!bp.enabled || bp.blueprint !== "damped_lwt_comfort_trim" || hint?.basis !== "modeled_read_only") return "";
    const range = hint.arriving_kw, age = Date.now() / 1000 - hint.as_of_ts;
    if (!Array.isArray(range) || range.length !== 2 || !range.every(Number.isFinite)
        || !Number.isFinite(age) || age < 0 || age > 1080) return "";
    const [lo, hi] = range;
    const line = f.fill(t.trim_arrival, { lo: f.n1(lo), hi: f.n1(hi), t: f.time(hint.as_of_ts * 1000) });
    return `<div class="muted" data-trim-arrival-shadow="1">${P.data.esc(line)}</div>`;
  }

  function row(c, auto, bp, t, f, ui) {
    const esc = P.data.esc, ctrl = (c.a.controllers || {})[auto] || {}, name = esc(c.names[auto] || auto);
    const lvl = LVL[bp.verdict] || "info";
    const by = (bp.blocked_by || []).map((x) => c.names[x] || x).join(", ");
    const pausedBy = Object.keys(c.a.controllers || {}).filter((g) => ((c.a.controllers[g] || {}).paused || []).includes(auto));
    let why = "";
    if (bp.verdict === "blocked") why = (P.safety && P.safety.backWhy(c, bp, f)) || f.fill(t.why[bp.reason] || "", { by });   /* #646 §3 */
    else if (bp.verdict === "off") why = pausedBy.length ? f.fill(t.paused_by, { by: pausedBy.map((g) => c.names[g] || g).join(", ") }) : t.why.off;
    else if (bp.reason_verdict) {
      const n = ctrl.reversals_48h !== undefined && bp.reason_verdict === "hunting" ? ctrl.reversals_48h : ctrl.switches_24h !== undefined && bp.reason_verdict === "flapping" ? ctrl.switches_24h : ctrl.refused_24h;
      why = f.fill(t.rs[bp.reason_verdict] || "", { n, e: ctrl.room_error_k, t: ctrl.until_ts ? f.time(ctrl.until_ts * 1000) : null });
    }
    const last = (ctrl.recent || []).slice(-1)[0];
    const lastTxt = last ? f.fill(t.last, { kind: t.kinds[last.kind] || last.kind, chg: chg(last), t: f.time(last.ts * 1000) }) : "";
    const isScript = auto.startsWith("script.");
    let btns = "";
    if (isScript) btns = `<span class="muted">${esc(t.script)}</span>`;
    else if (ui.ctlBusy === auto) btns = `<span class="muted">${esc(t.busy)}</span>`;
    else if (ui.ctlAsk === auto) {
      const list = (ui.ctlConflicts || []).map((x) => c.names[x] || x).join(", ");
      btns = `<div class="note warn">${esc(f.fill(t.ask, { name: c.names[auto] || auto, list }))}</div>`
        + `<button class="go" data-act="bp-yes" data-bp="${esc(auto)}">${esc(t.confirm)}</button> <button class="go" data-act="bp-no">${esc(t.cancel)}</button>`;
    } else if (!bp.enabled) btns = `<button class="go" data-act="bp-on" data-bp="${esc(auto)}">${esc(t.on)}</button>`;
    else {
      btns = (bp.verdict === "blocked" && bp.reason === "exclusive" ? `<button class="go" data-act="bp-on" data-bp="${esc(auto)}">${esc(t.take)}</button> ` : "")
        + `<button class="go" data-act="bp-off" data-bp="${esc(auto)}">${esc(t.off)}</button>`;
    }
    return `<li class="bp ${lvl}" data-bp-row="${esc(auto)}"><div class="bph">${ICON[lvl]} <b>${name}</b> <span class="muted">${esc(t.names[bp.blueprint] || bp.blueprint || "")}`
      + `${ctrl.version ? " · " + esc(ctrl.version) : ""}</span> <span class="bpv ${lvl}">${esc(t.vd[bp.verdict] || bp.verdict)}</span></div>`
      + (why ? `<div class="bpw">${esc(why)}</div>` : "") + (lastTxt ? `<div class="muted">${esc(lastTxt)}</div>` : "") + gainLine(c, auto, bp, t, f) + trial(c.a, bp.blueprint, t, f)
      + trimArrival(ctrl, bp, t, f)
      + (P.safety ? P.safety.ready(c, bp, f) : "")   /* #646 §4 §5 */
      + `<div class="bpb">${btns}</div>` + (P.bpsync ? P.bpsync.badge(c, auto, ui) : "") + links(c, auto, bp.blueprint, t) + `</li>`;   /* #625 */
  }

  /* #639 PR3: what the blueprint gained since it started controlling (the
     control ledger); nothing in its first 48 h, positive = saved */
  function gainLine(c, auto, bp, t, f) {
    const G = t.gain, g = (c.gain || {})[auto], tot = g && g.total;
    let txt = null;
    if (bp.reason_verdict === "first_48h") txt = G.wait;
    else if (tot && tot.days_judged && typeof tot.kwh_delta === "number") {
      const cur = new Intl.NumberFormat(c.lang, { style: "currency", currency: c.cur, maximumFractionDigits: 2 });
      const [y, mo, dd] = String(g.first_day).split("-").map(Number);
      const day = new Intl.DateTimeFormat(c.lang, { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(y, mo - 1, dd, 12)));
      txt = f.fill(tot.kwh_delta >= 0 ? G.saved : G.lost, { d: day, k: Math.abs(tot.kwh_delta), n: tot.days_judged,
        c: typeof tot.cost_delta === "number" ? " (" + cur.format(Math.abs(tot.cost_delta)) + ")" : "", conf: G.cl[tot.confidence] || tot.confidence });
    } else if (g) txt = G.none;
    return txt ? `<div class="muted" data-gain="${P.data.esc(auto)}">${P.data.esc(txt)}</div>` : "";
  }

  /* #617: open the automation in Home Assistant to change its settings, and the blueprint's manual */
  function links(c, auto, bpId, t) {
    const esc = P.data.esc, path = c && c.edit ? c.edit[auto] : null;
    return `<div class="bpl">` + (path ? `<button class="go" data-act="bp-edit" data-bp="${esc(auto)}">✏️ ${esc(t.edit)}</button>`
      : auto && auto.startsWith("automation.") ? `<span class="muted">${esc(t.no_edit)}</span> ` : "")
      + (bpId ? `<a class="go" href="${manualUrl(bpId)}" target="_blank" rel="noopener noreferrer">📘 ${esc(t.manual)}</a>` : "") + `</div>`;
  }

  /* #645 PR2: the open advice (one per automation), the "no advice" lines and this week's score */
  function advice(c, t, f, ui, admin) {
    const esc = P.data.esc, T = t.adv, list = (c.a.advice || []).filter((r) => r && r.automation && r.id)
      .sort((x, y) => (live(x) ? 0 : 1) - (live(y) ? 0 : 1));   /* open / approved advice first, then "no advice" */
    const sc = (c.a.advice_score || {})["7d"] || null;
    if (!list.length && !(sc && sc.advice)) return "";
    const cur = new Intl.NumberFormat(c.lang, { style: "currency", currency: c.cur, maximumFractionDigits: 2 });
    const money = (m) => (!m ? "" : [m.kwh !== undefined && m.kwh !== null ? f.fill("{v} kWh", { v: m.kwh }) : "",
      m.cost !== undefined && m.cost !== null ? cur.format(m.cost) : ""].filter(Boolean).join(" · "));
    const items = list.map((r) => {
      const name = esc(c.names[r.automation] || r.automation);
      if (!live(r)) return `<li class="adv none" data-adv="${esc(r.id)}"><span class="muted">${name}: ${esc(f.fill(T.none, { why: r.reason_none || "" }))}</span></li>`;
      const save = money(r.expected), lost = money(r.lost);
      const facts = [r.best_time ? f.fill(T.when, { t: r.best_time === "now" ? T.now : r.best_time }) : "", save ? f.fill(T.saves, { v: save }) : "", lost ? f.fill(T.lost, { v: lost }) : "",
        f.fill(T.conf, { c: T.cl[r.confidence] || r.confidence }), r.expires_ts ? f.fill(T.until, { t: f.time(r.expires_ts * 1000) }) : ""].filter(Boolean);
      const apply = r.ask && r.status === "open" ? `<button class="go" data-act="bp-approve" data-adv="${esc(r.id)}">✔ ${esc(T.apply)}</button> ` : "";
      const btn = ui.advBusy === r.id ? `<span class="muted">${esc(t.busy)}</span>`
        : r.status === "approved" ? `<span class="muted" data-adv-approved="1">${esc(T.approved)}</span>`
        : admin ? `${apply}<button class="go" data-act="bp-dismiss" data-adv="${esc(r.id)}">${esc(T.dismiss)}</button>` : "";
      const edit = c.edit[r.automation] ? `<button class="go" data-act="bp-edit" data-bp="${esc(r.automation)}">✏️ ${esc(T.open)}</button>` : "";
      return `<li class="adv ${esc(r.confidence || "low")}" data-adv="${esc(r.id)}"><div class="bph">💡 <b>${esc(r.action)}</b> <span class="muted">${name}</span></div>`
        + `<div class="advf">${facts.map((x) => `<span>${esc(x)}</span>`).join("")}</div>`
        + (r.why ? `<div class="bpw">${esc(r.why)}</div>` : "") + (r.comfort ? `<div class="muted">${esc(f.fill(T.comfort, { v: r.comfort }))}</div>` : "")
        + (r.confidence_reason ? `<div class="muted">${esc(r.confidence_reason)}</div>` : "")
        + (btn || edit ? `<div class="bpb">${btn} ${edit}</div>` : "") + `</li>`;
    }).join("");
    let line = "";
    if (sc && sc.advice) {
      const parts = [f.fill(T.s_n, { n: sc.advice, fol: sc.followed, dis: sc.dismissed || 0 })];
      if (sc.scored) parts.push(f.fill(T.s_right, { r: sc.right, s: sc.scored, p: sc.right_pct }));
      if (sc.saved_kwh || sc.saved_cost) parts.push(f.fill(T.s_saved, { v: money({ kwh: sc.saved_kwh || null, cost: sc.saved_cost || null }) }));
      if (sc.missed_kwh || sc.missed_cost) parts.push(f.fill(T.s_missed, { v: money({ kwh: sc.missed_kwh || null, cost: sc.missed_cost || null }) }));
      line = `<div class="advs" data-adv-score="1">${esc(T.week + ": " + parts.join(" · "))}</div>`;
    }
    const msg = ui.advMsg ? `<div class="note warn" role="status">${esc(ui.advMsg)}</div>` : "";
    return `<div class="sect" data-adv-sect="1">${esc(T.title)}</div>${msg}` + (items ? `<ul class="bps advl">${items}</ul>` : "")
      + `${line}<div class="muted advh">${esc(T.help)}</div>`;
  }

  function suggestions(sg, t, f) {
    if (!sg) return "";
    const esc = P.data.esc;
    const v = {
      cooldown_h: f.n1(sg.cooldown_h) + " h", deadband_k: f.n1(sg.deadband_k) + " K", offset: `${sg.min_offset_k} … +${sg.max_offset_k} K`,
      lwt: `${sg.min_lwt_c} … ${sg.max_lwt_c} °C`, hysteresis_k: f.n1(sg.hysteresis_k) + " K", min_on_min: sg.min_on_min + " min", min_off_min: sg.min_off_min + " min",
      frost_guard_c: f.n1(sg.frost_guard_c) + " °C", turnover_c: f.n1(sg.turnover_c) + " °C" + (sg.turnover_learned ? ` (${t.learned})` : ""),
      guard_hysteresis_k: f.n1(sg.guard_hysteresis_k) + " K",
    };
    const rows = SUGG.map((k) => `<div class="sgr"><span>${esc(t.s[k])}</span><b>${esc(v[k])}</b></div>`).join("");
    return `<div class="sg">${rows}</div><div class="note">${esc(f.fill(t.basis[sg.basis] || t.basis.default, { hs: sg.heating_system }))}</div>`;
  }

  /* #611: the blueprints to add, each with what it does, what it needs and
     Home Assistant's import link; new users see all of them first, the
     others only the ones no automation uses yet */
  /* #629: room thermostat control / fixed setpoint -> the comfort trim cannot work (fixed) or
     has less effect (#666: room thermostat, the offset is still written) */
  const unitBad = (uc) => (uc && ["room_thermostat", "fixed_setpoint"].includes(uc.trim) ? uc.trim : null);
  function trial(a, id, t, f) {
    const x = t.trial, preview = a && a.blueprint_trial, item = preview && (preview.candidates || {})[id];
    if (!item) return "";
    const esc = P.data.esc, replay = ((a.backtest || {}).blueprints || {})[id];
    const supported = item.historical_backtest === true && replay && Number.isFinite(replay.kwh_saved);
    const status = Object.hasOwn(x.status, item.status) ? x.status[item.status] : x.status.waiting;
    const valid = [item.eligible_days, item.scored_days, preview.need_days].every(Number.isInteger)
      && item.eligible_days >= item.scored_days && item.scored_days >= 0 && preview.need_days > 0;
    return `<div class="note" data-bp-trial="${esc(id)}"><b>${esc(x.title)}</b> · ${esc(status)}`
      + `<div>${esc(supported ? f.fill(x.estimate, { n: replay.kwh_saved }) : x.no_estimate)}</div>`
      + (valid ? `<div>${esc(f.fill(x.progress, { n: item.eligible_days, s: item.scored_days, goal: preview.need_days }))}</div>` : "")
      + `<div class="muted">${esc(item.reason === "no_exact_engine" ? x.no_exact : x.preview)} ${esc(x.installed)}</div></div>`;
  }
  function catalog(bps, t, fresh, uc, missed, f, lang, attrs) {
    const esc = P.data.esc, x = t.add, bad = unitBad(uc);
    const used = new Set(Object.values(bps || {}).map((b) => b.blueprint));
    const order = bad ? CATALOG.slice(1, 2).concat(CATALOG.slice(2), CATALOG.slice(0, 1)) : CATALOG;
    const todo = fresh ? order : order.filter(([id]) => !used.has(id));
    if (!todo.length) return "";
    const link = (href, txt, cls) => `<a class="${cls}" href="${href}" target="_blank" rel="noopener noreferrer">${esc(txt)}</a>`;
    const items = todo.map(([id, kind], i) => `<li class="add" data-add="${id}"><div class="bph"><b>${esc(t.names[id])}</b>`
      + (bad && id === CATALOG[0][0] ? ` <span class="bpv watch">${esc(bad === "fixed_setpoint" ? t.unit.unsuitable : t.unit.limited)}</span>` : fresh && i === 0 ? ` <span class="bpv good">${esc(x.rec)}</span>`
        : used.has(id) ? ` <span class="bpv">${esc(x.inuse)}</span>` : "") + `</div>`
      + `<div class="bpw">${esc(x.what[id])}</div><div class="muted">${esc(x.needs[id])}</div>`
      + (id === "solar_boost" && missed ? `<div class="note" data-missed="1">☀ ${esc(f.fill(x.missed, { day: new Date(missed.day + "T12:00:00").toLocaleDateString(lang, { day: "numeric", month: "short" }),
        exp: missed.export_kwh, grid: missed.grid_kwh, kwh: missed.could_kwh }))}</div>` : "")
      + trial(attrs, id, t, f) + `<div class="bpb">${link(importUrl(id, kind), "➕ " + x.btn, "imp")} ${link(manualUrl(id), "📘 " + t.manual, "go")}</div></li>`).join("");
    return (fresh ? `<div class="note">${esc(x.intro)}</div>` : "")
      + `<ul class="bps">${items}</ul><div class="note">${esc(x.steps)}</div>`
      + `<div class="note">${link(MY_BLUEPRINTS, "📂 " + x.open, "")} · ${link(GUIDE, "📘 " + t.guide, "")}</div>`;
  }

  /* #596: the forecast trim advice (opt-in): on / off, the advice, its drivers, the shadow comparison */
  function forecast(m, t, f, ui) {
    const esc = P.data.esc, st = m.trim;
    if (!st) return "";
    const a = st.attributes || {}, x = t.fc, on = a.enabled === true, mode = on ? (a.mode === "follow" ? "follow" : "advise") : "off";
    let s = `<div class="sect">${esc(x.title)} <span class="bpv${on ? " info" : ""}">${esc(t.fc_mode[mode])}</span></div><div class="fc" data-fc="${mode === "off" ? "off" : "on"}" data-fc-mode="${mode}">`;
    if (!on) s += `<div class="note">${esc(x.off)}</div>`;
    else {
      const wh = Number(a.window_h) || 0, v = Number(st.state), h = Number.isInteger(wh) ? String(wh) : f.n1(wh);
      if (st.state !== "unknown" && st.state !== "unavailable" && Number.isFinite(v)) {
        s += `<div class="fcbig"><b>${esc((v > 0 ? "+" : "") + f.n1(v) + " K")}</b> <span>${esc(f.fill(t.fc_next, { h }))}</span></div>`;
        s += `<div class="fcv"><b>${esc(v === 0 ? f.fill(x.zero, { h }) : f.fill(x.now, { v: (v > 0 ? "+" : "") + v, h }))}</b>`
          + (a.confidence !== null && a.confidence !== undefined ? ` <span class="muted">${esc(f.fill(x.conf, { c: Math.round(a.confidence * 100) }))}</span>` : "") + `</div>`;
        const dr = a.drivers || {};
        const keys = Object.keys(x.d).filter((k) => Math.abs(Number(dr[k]) || 0) >= 0.05), /* hides "-0.0 K" */ big = Math.max(1, ...keys.map((k) => Math.abs(dr[k])));
        /* #617: each reason as a bar from the middle: cooler water left, warmer right */
        s += keys.map((k) => { const w = Math.min(50, (Math.abs(dr[k]) / big) * 50);
          return `<div class="drv" data-drv="${k}"><span>${esc(x.d[k])}</span><div class="tr"><i style="left:${dr[k] < 0 ? 50 - w : 50}%;width:${w}%" class="${dr[k] < 0 ? "lo" : "hi"}"></i></div>`
            + `<b>${(dr[k] > 0 ? "+" : "") + f.n1(dr[k])} K</b></div>`; }).join("");
        if (a.held_by) s += `<div class="muted">${esc(f.fill(x.held, { r: x.r[a.held_by] || a.held_by }))}</div>`;
      } else s += `<div class="note">${esc(f.fill(x.wait, { r: x.r[a.reason_unknown] || a.reason_unknown || x.r.not_computed }))}</div>`;
      s += `<div class="note">${esc(mode === "follow" ? x.follow : x.shadow)}</div>`;
      const sh = m.ctl && m.ctl.a.shadow;
      s += `<div class="muted">${esc(!sh || !sh.steps ? x.nocmp : mode === "follow" ? f.fill(x.fcmp, { f: sh.followed || 0, n: sh.steps })
        : f.fill(x.cmp, { a: sh.agree, n: sh.steps, d: sh.disagree }))}</div>`;
    }
    const btn = (act, txt) => `<button class="go" data-act="${act}">${esc(txt)}</button>`;
    s += `<div class="bpb">${ui.fcBusy ? `<span class="muted">${esc(t.busy)}</span>`
      : mode === "off" ? btn("fc-on", x.turn_on)
        : (mode === "follow" ? btn("fc-on", x.advise_btn) : btn("fc-follow", x.follow_btn)) + btn("fc-off", x.turn_off)}</div>`;
    if (ui.fcMsg) s += `<div class="note warn" role="status">${esc(ui.fcMsg)}</div>`;
    return s + `</div>`;
  }

  /* #617: the last 10 events, newest first: what a blueprint did, what a person or something outside changed.
     beta.2: the unit reporting a blueprint's write back (readback) is folded into that blueprint's row as
     "confirmed"; names without the integration prefix or underscores; a climate's "heat/1.0" shown as 1. */
  const CONFIRM_S = 900;
  const short = (n) => String(n || "").replace(/^Daikin Cycle ML\s*[-–:]\s*/i, "").replace(/_/g, " ").replace(/\s+/g, " ").trim();
  const num = (v) => (/^-?\d+(\.\d+)?$/.test(String(v)) ? String(Number(v)) : String(v));
  function logChange(x) {
    if (x.old === undefined && x.new === undefined) return "";
    const sp = (v) => String(v === null || v === undefined || v === "" ? "—" : v).split("/");
    const o = sp(x.old), n = sp(x.new);
    if (o.length === 2 && n.length === 2) return o[0] === n[0] ? `${num(o[1])} → ${num(n[1])}` : `${o[0]} → ${n[0]}`;
    return `${num(o.join("/"))} → ${num(n.join("/"))}`;
  }
  function logList(c, t, f, lang) {
    const esc = P.data.esc, all = (c.a.log || []).filter((x) => x && x.ts);
    if (!all.length) return `<div class="note">${esc(t.nolog)}</div>`;
    const bpTs = all.filter((x) => x.by === "blueprint").map((x) => Number(x.ts));
    const confirmed = new Set(), log = [];
    for (const x of all) {
      const ts = Number(x.ts);
      const owner = x.by === "readback" ? bpTs.filter((b) => ts >= b && ts - b <= CONFIRM_S).sort((a, b) => b - a)[0] : undefined;
      if (owner !== undefined) confirmed.add(owner); else log.push(x);
    }
    const day = new Intl.DateTimeFormat(lang, { weekday: "short", hour: "2-digit", minute: "2-digit" });
    const now = Date.now() / 1000;
    const when = (ts) => (now - ts < 20 * 3600 ? f.time(ts * 1000) : day.format(new Date(ts * 1000)));
    return `<ul class="log ctl">` + log.map((x) => {
      const bp = x.by === "blueprint", ent = x.entity ? short(c.names[x.entity] || x.entity) : "";
      const head = bp ? short(c.names[x.automation] || t.names[x.blueprint] || x.automation) + (t.kinds[x.kind] ? " · " + t.kinds[x.kind] : x.kind ? " · " + x.kind : "") : ent;
      const what = [bp ? ent : "", logChange(x)].filter(Boolean).join(" · ");
      const why = [x.reason || (x.source === "room" ? t.from_room : ""), x.source === "forecast" ? t.from_fc : ""].filter(Boolean).join(" · ");
      const ok = bp && confirmed.has(Number(x.ts)) ? `<span class="lok">✓ ${esc(t.log_ok)}</span>` : "";
      return `<li data-log="${esc(x.by)}"${x.by === "user" && (c.a.controlled_entities || {})[x.entity] ? ' class="watch"' : ""}><span class="lt">${esc(when(Number(x.ts)))}</span>`
        + `<span class="lw"><span class="lh"><span class="lb ${esc(x.by)}">${esc(t.log_by[x.by] || x.by)}</span><b>${esc(head)}</b></span>`
        + (what ? `<span class="lc">${esc(what)}</span>` : "") + (why || ok ? `<span class="lr">${why ? `<span class="muted">${esc(why)}</span>` : ""}${ok}</span>` : "")
        + `</span></li>`;
    }).join("") + `</ul>`;
  }

  function addRow(bps, t, ui, fresh, uc, m, f) {
    const used = new Set(Object.values(bps || {}).map((b) => b.blueprint));
    const n = fresh ? CATALOG.length : CATALOG.filter(([id]) => !used.has(id)).length;
    const body = catalog(bps, t, fresh, uc, m && m.missed, f, m && m.lang, m && m.ctl && m.ctl.a), first = unitBad(uc) ? CATALOG[1][0] : CATALOG[0][0];
    if (!body) return `<div class="note">📘 <a href="${GUIDE}" target="_blank" rel="noopener noreferrer">${P.data.esc(t.guide)}</a></div>`;
    const ov = ui.open && typeof ui.open["ctl-add"] === "boolean" ? ui : Object.assign({}, ui, { open: Object.assign({}, ui.open, { "ctl-add": fresh }) });
    return P.ui.sec(ov, "ctl-add", fresh ? t.add.title : t.add.more, fresh ? t.add.rec + ": " + t.names[first] : String(n), "", body);
  }

  function render(m, tt, f, ui) {
    const esc = P.data.esc, c = m.ctl, lang = has(m.lang) ? m.lang : "en", t = tr(lang), U = P.ui;
    const compact = ui.ctlCompact && !ui.ctlLegacy;
    const W = U.design(lang), lead = compact ? U.lead(tt.tab_control + " · " + W.ctlKicker, W.ctlTitle, W.ctlNote) + P.bpsync.plannerLink(lang) : "";
    if (!c) return lead + U.status("info", t.who_title + ": " + t.who.manual, t.none_bp) + forecast(m, t, f, ui)
      + (compact ? "" : addRow({}, t, ui, true, null, m, f));
    c.lang = lang;
    const A = c.a, bps = A.blueprints || {}, who = c.state in t.who ? c.state : "manual";
    const n = (A.active || []).length;
    const top = A.verdict && A.verdict !== "none" ? (LVL[A.verdict] || "info") : who === "mixed" ? "watch" : "good";
    let s = lead + `<div class="dx ${top}"><div class="dh">${esc(t.who_title)}: ${esc(t.who[who])}</div>`
      + `<div class="da">${esc(f.fill(t.who_a[who], { n }))}</div>`
      + (t.overall[A.verdict] ? `<div class="db">${esc(t.overall[A.verdict])}</div>` : "") + `</div>`;
    if (ui.ctlMsg) s += `<div class="note warn" role="status">${esc(ui.ctlMsg)}</div>`;
    const bad = unitBad(A.unit_control);
    if (bad) s += `<div class="note warn" data-unit="${bad}">⚠️ ${esc(t.unit[bad])}</div>`;
    if (P.safety) s += P.safety.roomNote(c) + P.safety.seasonNote(c);   /* #659, #646 §8 */
    if (P.safety) s += P.safety.held(c, f, ui, m.admin !== false);   /* #646 §1: held values, Release all */
    const keys = Object.keys(bps).sort((x, y) => (bps[y].enabled - bps[x].enabled) || x.localeCompare(y));
    const active = keys.filter((k) => (A.active || []).includes(k));
    if (!compact) s += `<div class="sect">${esc(t.sec_active)}</div>`;
    if (!compact) s += active.length ? `<ul class="bps" data-active="1">${active.map((k) => row(c, k, bps[k], t, f, ui)).join("")}</ul>`
      : `<div class="note" data-active="0">${esc(keys.length ? t.none_active : t.none_bp + " " + t.start_tip)}`
        + (keys.length ? "" : ` <button class="go" data-act="bp-add">${esc(t.goto_add)}</button>`) + `</div>`;
    s += advice(c, t, f, ui, m.admin !== false);   /* #645 PR2 */
    s += forecast(m, t, f, ui);
    const log = (A.log || []).filter((x) => x && x.ts);
    s += U.sec(ui, "ctl-log", t.sec_log, log.length ? f.fill(t.log_sum, { t: f.time(Number(log[0].ts) * 1000) }) : "—", "", logList(c, t, f, lang));
    const rest = keys.filter((k) => !active.includes(k));
    if (!compact && rest.length) {
      const lv = rest.map((k) => LVL[bps[k].verdict] || "info");
      const worst = lv.includes("bad") ? "bad" : lv.includes("watch") ? "watch" : "";
      s += U.sec(ui, "ctl-all", t.sec_all, f.fill(t.all_sum, { n: keys.length, on: keys.filter((k) => bps[k].enabled).length }), worst,
        `<ul class="bps">${rest.map((k) => row(c, k, bps[k], t, f, ui)).join("")}</ul>`);
    }
    if (P.safety) s += P.safety.budget(c, f, ui);   /* #646 §2 */
    if (compact) return s;
    if (A.suggestions) s += U.sec(ui, "ctl-sugg", t.sec_sugg, f.fill(t.sugg_sum, { n: SUGG.length }), "", suggestions(A.suggestions, t, f));
    const upd = P.bpsync && A.blueprint_catalog ? P.bpsync.updates(c, ui) : null;   /* #625 */
    if (upd) s += U.sec(ui, "ctl-upd", P.bpsync.T[lang].sec_upd, upd.sum, upd.worst, upd.body);
    return s + addRow(bps, t, ui, !keys.length, A.unit_control, m, f);
  }

  /* the curve advice under a blueprint that steers the water: the note replaces the apply buttons */
  function ownerNote(m) {
    const o = curveOwner(m);
    if (!o) return "";
    const t = tr(has(m.lang) ? m.lang : "en");
    return `<div class="note warn" data-ctl-owner="1">🤖 ${P.data.esc(t.curve_owner.replace("{name}", o.name))}</div>`;
  }

  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);

  /* #596: fc-on (advise) / fc-follow / fc-off: the option through set_card_settings (an administrator; the integration reloads) */
  function fcClick(card, act, t) {
    const ui = card._ui;
    ui.fcBusy = true; ui.fcMsg = null;
    card._draw();
    const mode = { "fc-on": "advise", "fc-follow": "follow" }[act] || "off";
    const data = { card: "efficiency", settings: { lwt_trim_forecast: mode } };
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    const admin = !card._hass.user || card._hass.user.is_admin !== false;
    const call = admin ? card._hass.callService(P.data.DOMAIN, "set_card_settings", data) : Promise.reject(new Error(t.fc.admin));
    return Promise.resolve(call)
      .then(() => { ui.fcBusy = false; }, (err) => { ui.fcBusy = false; ui.fcMsg = t.failed.replace("{msg}", errText(err)); })
      .then(() => { card._sig = null; card._draw(); });
  }

  const live = (r) => r.status === "open" || r.status === "approved";

  /* #645 PR2: dismiss an open advice (daikin_cycle_ml.dismiss_advice); PR4: apply it (approve_advice) */
  function dismiss(card, id, t, svc) {
    const ui = card._ui;
    ui.advBusy = id; ui.advMsg = null;
    card._draw();
    const data = { advice_id: id };
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    return Promise.resolve(card._hass.callService(P.data.DOMAIN, svc || "dismiss_advice", data))
      .then(() => { ui.advBusy = null; }, (err) => { ui.advBusy = null; ui.advMsg = t.failed.replace("{msg}", errText(err)); })
      .then(() => { card._sig = null; card._draw(); });
  }

  /* #617: Home Assistant's own navigation (the frontend listens to location-changed) */
  function navigate(path) {
    if (!path) return;
    window.history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  /* data-act bp-on / bp-off / bp-yes / bp-no / fc-on / fc-follow / fc-off of the card's click handler */
  function click(card, el, act) {
    const ui = card._ui, auto = el.getAttribute("data-bp");
    const m = card._lastModel, c = m && m.ctl, t = tr(m && has(m.lang) ? m.lang : "en");
    if (act.startsWith("fc-")) return fcClick(card, act, t);
    if (act === "bp-dismiss") return dismiss(card, el.getAttribute("data-adv"), t);
    if (act === "bp-approve") return dismiss(card, el.getAttribute("data-adv"), t, "approve_advice");
    if (act === "bp-planner") return P.bpsync.openPlanner(card, has(m?.lang) ? m.lang : "en");
    if (act === "bp-edit") return navigate(c && c.edit && c.edit[auto]);
    if (act === "bp-add") {
      ui.open = Object.assign({}, ui.open, { "ctl-add": true }); P.ui.saveOpen(ui.open); card._draw();
      const el2 = card.shadowRoot && card.shadowRoot.querySelector('[data-sec="ctl-add"]');
      if (el2 && el2.scrollIntoView) el2.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    if (act === "bp-no") { ui.ctlAsk = null; ui.ctlConflicts = null; return card._draw(); }
    const conflicts = c ? wouldTurnOff(c.a.blueprints, auto) : [];
    if (act === "bp-on" && conflicts.length) {
      ui.ctlAsk = auto; ui.ctlConflicts = conflicts.slice(); ui.ctlMsg = null;
      return card._draw();
    }
    const active = act !== "bp-off";
    const confirmed = act === "bp-yes" && ui.ctlAsk === auto ? ui.ctlConflicts : null;
    ui.ctlAsk = null; ui.ctlConflicts = null; ui.ctlBusy = auto; ui.ctlMsg = null;
    card._draw();
    const data = { automation: auto, active, turn_off_conflicting: !!confirmed };
    if (confirmed) data.confirmed_conflicts = confirmed;
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    return Promise.resolve(card._hass.callService(P.data.DOMAIN, "set_blueprint_active", data))
      .then(() => { ui.ctlBusy = null; }, (err) => { ui.ctlBusy = null; ui.ctlMsg = t.failed.replace("{msg}", errText(err)); })
      .then(() => { card._sig = null; card._draw(); });
  }

  const STYLE = `
    .bps, .chg { list-style: none; margin: 0 0 8px; padding: 0; }
    .bp { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); border-left: 5px solid #1E88E5; }
    .bp.good { border-left-color: #43A047; } .bp.watch { border-left-color: #FB8C00; } .bp.bad { border-left-color: #E53935; } .bp.info { border-left-color: #9E9E9E; }
    .bpb .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; margin: 2px 6px 2px 0; }
    .bph { line-height: 1.35; } .bpw { margin: 4px 0 2px; line-height: 1.4; } .bpb { margin-top: 6px; }
    .bpv { float: right; border-radius: 10px; padding: 1px 8px; font-size: .8em; font-weight: 700; color: #fff; background: #9E9E9E; }
    .bpv.good { background: #43A047; } .bpv.watch { background: #FB8C00; } .bpv.bad { background: #E53935; }
    .chg li { padding: 4px 0; border-bottom: 1px solid var(--divider-color); } .chg li.watch { color: #E65100; }
    .sg { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; margin-bottom: 6px; } .sgr { display: contents; }
    .sgr span { color: var(--secondary-text-color); } .sgr b { text-align: right; font-variant-numeric: tabular-nums; }
    .fc { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); }
    .fc .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; margin: 2px 6px 2px 0; }
    .add { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); border-left: 5px solid var(--dcm-accent, #0097E0); }
    .add .imp { display: inline-block; border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; color: var(--dcm-accent, #0097E0); text-decoration: none; font-weight: 600; }
    .fcv { margin-bottom: 6px; line-height: 1.4; } .fc .note { background: none; padding: 0; margin: 6px 0; }
    .fcbig b { font-size: 1.9em; font-weight: 800; font-variant-numeric: tabular-nums; } .fcbig span { color: var(--secondary-text-color); font-size: .86em; }
    .bpv.info { background: #1E88E5; } .bpl { margin-top: 4px; } .bpl .go, .add .bpb .go { text-decoration: none; margin: 2px 10px 2px 0; padding: 2px 0; }
    .drv { display: grid; grid-template-columns: minmax(0,8em) minmax(0,1fr) 3.6em; gap: 6px; align-items: center; font-size: .82em; margin: 3px 0; }
    .drv .tr { position: relative; height: 8px; border-radius: 4px; background: var(--card-background-color); }
    .drv .tr::after { content: ""; position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--secondary-text-color); }
    .drv i { position: absolute; top: 0; bottom: 0; border-radius: 4px; } .drv i.lo { background: #1E88E5; } .drv i.hi { background: #FB8C00; }
    .drv b { text-align: right; font-variant-numeric: tabular-nums; }
    .log { list-style: none; margin: 0; padding: 0; font-size: .84em; }
    .log li { display: grid; grid-template-columns: auto auto minmax(0,1fr); gap: 2px 8px; align-items: baseline; padding: 5px 0; border-bottom: 1px solid var(--divider-color); }
    .log.ctl li { grid-template-columns: minmax(3.2em, auto) minmax(0,1fr); gap: 2px 10px; padding: 6px 0; }
    .log li.watch .lw { color: #E65100; } .log .lt { color: var(--secondary-text-color); white-space: nowrap; font-variant-numeric: tabular-nums; }
    .log .lb { font-size: .82em; font-weight: 700; border-radius: 8px; padding: 0 6px; background: var(--secondary-background-color); white-space: nowrap; }
    .log.ctl .lw { display: flex; flex-direction: column; gap: 1px; min-width: 0; } .log .lh { display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 8px; } .log .lw b { font-weight: 600; }
    .log .lc { font-variant-numeric: tabular-nums; } .log .lr { display: flex; flex-wrap: wrap; gap: 2px 8px; font-size: .9em; }
    .log .lok { color: #2E7D32; font-weight: 600; white-space: nowrap; } .log .lb.readback { color: #2E7D32; }
    .adv { border-left-color: #8E24AA; } .adv.none { background: none; border-left: 0; padding: 2px 0; margin: 2px 0; }
    .advf { display: flex; flex-wrap: wrap; gap: 4px 6px; margin: 4px 0 2px; }
    .advf span { font-size: .8em; font-weight: 600; border-radius: 8px; padding: 1px 8px; background: var(--card-background-color); }
    .advs { font-size: .86em; margin: 2px 0 4px; font-variant-numeric: tabular-nums; } .advh { font-size: .8em; margin-bottom: 8px; }
    .log .lb.blueprint { color: #1565C0; } .log .lb.user { color: #E65100; } .log .lb.external { color: #6A1B9A; }
  `;

  Object.assign(P, { control: { GUIDE, CATALOG, importUrl, catalog, unitBad, STYLE, model, level, curveOwner, wouldTurnOff, render, ownerNote, click, forecast, logList, manualUrl, navigate, advice } });
  Object.defineProperty(P.control, "T", { get: () => P.ctltext.T, enumerable: true });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
