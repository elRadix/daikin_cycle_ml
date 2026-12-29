/* #1008: synchronized Live history controls and recorded observation selection. */
(() => {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  function displayInputs(state, attrs, now) {
    const out = {};
    if (state === "unavailable" || !attrs?.report_hold) return out;
    for (const key of ["input_power_w", "input_rps", "reported_heat_kw", "input_flow_lmin", "lwt_c", "return_c", "outdoor_c", "lw_setpoint_c"]) {
      const pair = attrs.display_readings?.[key];
      if (!Array.isArray(pair)) continue;
      const [value, ts] = pair;
      if (Number.isFinite(value) && Number.isFinite(ts) && ts <= now && now - ts <= 120) out[key] = value;
    }
    return out;
  }

  function appendPhaseObservation(list, row) {
    const prev = list.at(-1);
    // A changed timestamp with the same state implies missing transitions.
    if (prev?.recorded && row.t > prev.t && row.state === (prev.on ? "on" : "off"))
      list.push({ t: prev.t, on: prev.on });
    list.push(row);
  }


  const binaryValue = (x) => x === "on" ? true : x === "off" ? false : null;
  const recorderTime = (r) => {
    const t = r.lu ?? r.lc;
    return typeof t === "number" && Number.isFinite(t) ? t : null;
  };
  const stateTime = (text) => typeof text === "string" ? Date.parse(text) / 1000 : NaN;

  /* history/history_during_period (compressed) -> samples + on/off spans.
     ``hist`` = {entity_id: [{s, a?, lu}]}; times in seconds. */
  function parseHistory(hist, ids, roomId, haTempUnit) {
    const { num, roomC, sampleOf } = P.data;
    const out = { samples: [], spans: {} };
    if (!hist || typeof hist !== "object") return out;
    /* #623: the card's own room entity (sensor or thermostat) over time */
    const rr = roomId && hist[roomId];
    if (Array.isArray(rr)) {
      const th = roomId.startsWith("climate.");
      let unit = th ? haTempUnit : undefined, roomAttrs = {};
      out.room = rr.filter(Boolean).map((r) => {
        const t = recorderTime(r);
        if (t === null) return null;
        const unavailable = ["unknown", "unavailable"].includes(r.s);
        if (unavailable) roomAttrs = {};
        else if (r.a) roomAttrs = r.a;
        if (r.a && !unavailable) unit = th ? r.a.temperature_unit ?? haTempUnit : r.a.unit_of_measurement;
        return { t, room: unavailable ? null : roomC(th ? roomAttrs.current_temperature : r.s, unit) };
      }).filter(Boolean);
    }
    const tp = ids.thermal_power_live && hist[ids.thermal_power_live];
    if (Array.isArray(tp)) {
      let lastA = {}, unit;
      for (const r of tp) {
        if (!r) continue;
        /* Compressed rows can omit unchanged attributes; keep the latest
           historical unit even across an unavailable reading. */
        if (r.a) unit = r.a.unit_of_measurement;
        if (num(r.s) === null) lastA = r.a?.report_hold || r.a?.split_power ? r.a : {};
        else if (r.a) lastA = r.a;
        const t = recorderTime(r);
        if (t !== null) out.samples.push(sampleOf(t, r.s, lastA, unit));
      }
    }
    for (const role of ["compressor_running", "defrost_active", "dhw_active", "buh_active"]) {
      const rows = ids[role] && hist[ids[role]];
      out.spans[role] = Array.isArray(rows) ? rows.filter(Boolean).map((r) => ({ t: recorderTime(r), on: binaryValue(r.s), recorded: binaryValue(r.s) !== null }))
        .filter((r) => r.t !== null) : [];
    }
    return out;
  }

  /* live buffer: append the current thermal_power_live state (once per update) */
  function appendLive(buf, hass, ids, now) {
    const { num, sampleOf, RANGES } = P.data;
    if (hass.connected === false) {
      const changed = Object.keys(buf.on || {}).length > 0;
      buf.on = {};
      return changed;
    }
    const id = ids.thermal_power_live, st = id && hass.states[id];
    const t = stateTime(st?.last_updated || st?.last_changed);
    const last = buf.samples.at(-1), keep = now - RANGES["24h"] - 600;
    let changed = false;
    const stale = ids.source_stale && hass.states[ids.source_stale]?.state === "on";
    buf.on = {};      /* event -> still on at this moment (#1564) */
    if (Number.isFinite(t) && t <= now && (!last || last.t < t)) {
      buf.samples.push(sampleOf(t, st.state, num(st.state) === null && !st.attributes?.report_hold && !st.attributes?.split_power ? {} : st.attributes));
      changed = true;
    }
    for (const role of ["compressor_running", "defrost_active", "dhw_active", "buh_active"]) {
      const b = ids[role] && hass.states[ids[role]];
      if (!b) continue;
      const list = buf.spans[role] = buf.spans[role] || [];
      const v = binaryValue(b.state), prev = list.at(-1);
      const changedAt = stateTime(b.last_changed);
      if (Number.isFinite(changedAt) && changedAt <= now && (!prev || prev.t < changedAt)) {
        appendPhaseObservation(list, { t: changedAt, on: v, state: b.state });
        changed = true;
      }
      if (v === true && !stale) buf.on[role] = now;
      while (list.length > 1 && list[1].t < keep) list.shift();
    }
    while (buf.samples.length && buf.samples[0].t < keep) buf.samples.shift();
    return changed;
  }

  const LIVE_STYLE = `
    .live-window { border:1px solid var(--divider-color); border-radius:14px; padding:12px; margin:12px 0; min-width:0; }
    .live-window h3 { margin:0 0 4px; font-size:1.04em; }
    .live-window p { margin:5px 0; }
    .live-window .wins,.live-nav { display:flex; flex-wrap:wrap; gap:5px; margin:8px 0; }
    .live-window .win,.live-event { min-height:36px; }
    .live-window time { font-variant-numeric:tabular-nums; }
    .live-overview { display:block; width:100%; min-height:34px; touch-action:pan-y; cursor:grab; }
    .live-hit { cursor:crosshair; touch-action:pan-y; }
    .live-pan { cursor:grab; touch-action:pan-y; }
    .live-scrub { cursor:grabbing; }
    .live-hit:focus-visible { outline:none; stroke:var(--primary-color,#0097e0); stroke-width:2; }
    circle.pt:focus-visible { outline:none; stroke:var(--primary-color,#0097e0); stroke-width:2.5; }
    .live-cursor { stroke:var(--primary-text-color); stroke-dasharray:3 3; }
    .live-events { margin-top:10px; }
    .live-events summary { cursor:pointer; padding:7px 0; font-weight:650; }
    .live-events ul { margin:4px 0 0; padding:0; list-style:none; max-height:15rem; overflow:auto; }
    .live-event { display:flex; width:100%; text-align:start; align-items:center; justify-content:space-between; gap:8px; }
    .live-event time { white-space:nowrap; }
    .legend button { font:inherit; color:inherit; background:none; border:0; padding:6px 2px; min-height:32px; cursor:pointer; }
    .legend button[aria-pressed="false"] { opacity:.5; text-decoration:line-through; }
    .legend button:focus-visible { outline:2px solid var(--primary-color,#0097e0); border-radius:6px; }
    .legend:has(button) { align-items:center; }
    .chart .peak { font-size:8.5px; font-weight:700; fill:var(--primary-text-color); paint-order:stroke; stroke:var(--card-background-color,#fff); stroke-width:3px; }
    .live-reading { color:var(--secondary-text-color); }
  `;
  const LT = {
    en: ["Live timeline","Following now","Inspecting a past window","Earlier","Later","Back to now","Jump to event","No recorded events in the last 24 hours.","This window is outside the retained history.","Select a recorded sample","Recorded sample","Event end not recorded","Tap a line in a legend to hide or show it."],
    pl: ["Oś czasu na żywo","Teraz na żywo","Podgląd wcześniejszego okresu","Wcześniej","Później","Wróć do teraz","Przejdź do zdarzenia","Brak zapisanych zdarzeń w ostatnich 24 godzinach.","Ten okres wykracza poza zachowaną historię.","Wybierz zapisany pomiar","Zapisany pomiar","Nie zapisano końca zdarzenia","Dotknij pozycji w legendzie, aby ukryć lub pokazać linię."],
    nl: ["Live tijdlijn","Volgt nu","Historisch venster","Eerder","Later","Terug naar nu","Naar gebeurtenis","Geen vastgelegde gebeurtenissen in de afgelopen 24 uur.","Dit venster valt buiten de bewaarde geschiedenis.","Kies een gemeten punt","Gemeten punt","Einde niet vastgelegd","Tik in een legenda op een lijn om die te verbergen of te tonen."],
    fr: ["Chronologie en direct","Suit le direct","Période passée","Plus tôt","Plus tard","Retour au direct","Aller à un événement","Aucun événement enregistré dans les dernières 24 heures.","Cette période est hors de l’historique conservé.","Choisir un point mesuré","Point mesuré","Fin non enregistrée","Touchez une ligne dans une légende pour la masquer ou l’afficher."],
    it: ["Cronologia in diretta","Segue il presente","Intervallo passato","Prima","Dopo","Torna al presente","Vai a un evento","Nessun evento registrato nelle ultime 24 ore.","Intervallo fuori dallo storico conservato.","Seleziona un campione registrato","Campione registrato","Fine non registrata","Tocca una linea in una legenda per nasconderla o mostrarla."],
    de: ["Live-Verlauf","Folgt der Gegenwart","Vergangener Zeitraum","Früher","Später","Zurück zur Gegenwart","Zu einem Ereignis springen","Keine Ereignisse in den letzten 24 Stunden.","Zeitraum außerhalb des gespeicherten Verlaufs.","Einen gespeicherten Messwert wählen","Gespeicherter Messwert","Ende nicht aufgezeichnet","Tippen Sie in einer Legende auf eine Linie, um sie aus- oder einzublenden."],
  };
  function renderTimeline(m, t, f, ui) {
    const w = m.win, esc = P.data.esc, L = LT[m.lang] || LT.en;
    if (!Number.isFinite(w.earliest)) return "";
    const x = t0 => 320 * Math.max(0, Math.min(1, (t0 - w.earliest) / (w.latest - w.earliest)));
    const locale = m.lang;
    const fmtDate = new Intl.DateTimeFormat(locale, { month:"short", day:"numeric", hour:"2-digit",
      minute:"2-digit", hourCycle: "h23", timeZoneName:"shortOffset", ...(m.liveTimeZone ? { timeZone:m.liveTimeZone } : {}) });
    const text = ts => esc(fmtDate.format(ts * 1000));
    const time = ts => `<time datetime="${new Date(ts*1000).toISOString()}">${text(ts)}</time>`;
    const picked = w.samples.find(p => p.t === m.liveSample);
    const eName = { defrost_active:t.defrost, dhw_active:t.dhw, buh_active:t.buh };
    const eColor = { defrost_active:P.charts.C.defrost, dhw_active:P.charts.C.dhw, buh_active:P.charts.C.buh };
    const nav = (act,label,disabled) => `<button class="win" data-act="${act}"${disabled ? " disabled" : ""}>${esc(label)}</button>`;
    let s = `<section class="live-window" aria-label="${esc(L[0])}"><h3>${esc(L[0])}</h3>`
      + `<p class="live-window-status" aria-live="polite">${esc(w.historical ? L[2] : L[1])} · ${time(w.from)} – ${time(w.to)}</p>`
      + `<div class="wins" role="group" aria-label="${esc(L[0])}">` + Object.keys(P.data.RANGES).map(r =>
        `<button class="win${r === ui.range ? " on" : ""}" data-act="range" data-range="${r}" aria-pressed="${r === ui.range}">${esc(r)}</button>`).join("") + `</div>`
      + `<div class="live-nav">${nav("live-back",L[3],!w.canBack)}${nav("live-forward",L[4],!w.canForward)}${nav("live-now",L[5],!w.historical)}</div>`
      + `<svg class="live-overview" viewBox="0 0 320 22" preserveAspectRatio="none" role="img" aria-label="${esc(L[0])}">`
      + `<rect x="0" y="3" width="320" height="16" rx="4" fill="var(--divider-color,#999)"/>`
      + m.liveEvents.map(e => `<line x1="${x(e.from)}" x2="${x(e.from)}" y1="3" y2="19" stroke="${eColor[e.role]}" stroke-width="2"/>`).join("")
      + `<rect x="${x(w.from)}" width="${Math.max(0,x(w.to)-x(w.from))}" y="2" height="18" rx="3" fill="var(--primary-color,#0097e0)" fill-opacity=".26" stroke="var(--primary-color,#0097e0)"/>`
      + `<rect width="320" height="22" fill="transparent" data-live-plot="overview" data-live-from="${w.earliest}" data-live-to="${w.latest}"/></svg>`;
    if (w.expired) s += `<p class="note">${esc(L[8])}</p>`;
    s += `<details class="live-events" data-sec="live-events"${ui.open?.["live-events"] ? " open" : ""}><summary>${esc(L[6])} (${m.liveEvents.length})</summary>`
      + (m.liveEvents.length ? `<ul>` + m.liveEvents.map(e => `<li><button class="win live-event" data-act="live-event" data-key="${esc(e.id)}" aria-pressed="${e.id === w.eventId}">`
        + `<span>${esc(eName[e.role])}</span><span>${time(e.from)}${e.to === null ? ` · ${esc(L[11])}` : ""}</span></button></li>`).join("") + `</ul>`
        : `<p>${esc(L[7])}</p>`) + `</details>`;
    const liquidDelta = picked && Number.isFinite(picked.liquid) && Number.isFinite(picked.lwt) && picked.kw > 0
      ? picked.liquid - picked.lwt : null;
    const values = picked ? [[picked.lwt,t.lwt,"°C"],[picked.ret,t.ret,"°C"],[picked.sp,t.setpoint,"°C"],
      [picked.rps,t.rps," rps"],[picked.power,t.power," W"],[picked.flow,t.flow," l/min"],[picked.dt,t.dt," K"],
      [picked.room,t.room,"°C"],[picked.roomSp,t.room_sp,"°C"],[picked.out,t.outdoor,"°C"],[liquidDelta,t.ch_liquid," K"]]
      .filter(([v]) => Number.isFinite(v)).map(([v,label,unit]) => esc(label + " " + f.n1(v) + unit)) : [];
    return s + `<p class="live-reading" aria-live="polite">${picked ? esc(L[10]) + " · " + time(picked.t) + " · " + values.join(" · ") : esc(L[9])}</p><p class="live-reading">${esc(L[12])}</p></section>`;
  }

  const methods = {
      _prepareHistory() {
        const ids = P.data.resolveEntities(this._hass, this._config);
        const room = typeof this._config.room_entity === "string" ? this._config.room_entity : null;
        // The Recorder request belongs to both the selected sensor binding and
        // current HA actor. Identical entity IDs can be reassigned to another entry.
        const binding = id => {
          const e = this._hass.entities?.[id], device = this._hass.devices?.[e?.device_id];
          return [id, e?.device_id, e?.config_entry_id, e?.unique_id, device?.config_entry_id,
            Array.isArray(device?.config_entries) ? [...device.config_entries].sort() : null];
        };
        const key = JSON.stringify([this._config.device_id, binding(room), binding(this._config.climate_entity), this._hass.config?.unit_system?.temperature,
          this._hass.user?.id, this._hass.user?.is_admin === true, ...P.data.HISTORY_ROLES.map(r => binding(ids[r]))]);
        if (key !== this._historyKey) {
          this._historyKey = key;
          this._historyGeneration = (this._historyGeneration || 0) + 1;
          this._histAsked = false;
          this._buf = { samples: [], spans: {} };
          // An edited curve and command results belong to the old actor and
          // device binding, not to the next view using the same DOM nodes.
          this._ui = { ...this._ui, historyFailed: false, lwtRequest: null,
            uc: null, fcBusy: false, fcMsg: null, advBusy: null, advMsg: null,
            ctlBusy: null, ctlMsg: null, sfBusy: false, sfMsg: null,
            liveEnd: null, liveEventId: null, liveSample: null };
          this.shadowRoot?.getElementById("root")?.replaceChildren();
          this._livePointer = null;
          this._sig = null;
        }
        this._ids = ids;
        const connected = this._hass.connected !== false;
        if (connected !== this._historyConnected) {
          this._historyConnected = connected;
          this._historyGeneration = (this._historyGeneration || 0) + 1;
          this._histAsked = false;
          this._ui.historyFailed = false;
          if (!connected) {
            this._ui = { ...this._ui,
              lwtRequest: this._ui.lwtRequest?.state === "pending" ? {state:"uncertain"} : this._ui.lwtRequest,
              uc: null, fcBusy: false, fcMsg: null, advBusy: null, advMsg: null,
              ctlBusy: null, ctlMsg: null, sfBusy: false, sfMsg: null };
          }
          this._sig = null;
        }
        if (connected && !this._histAsked) this._loadHistory(ids, room, this._historyGeneration);
      },

      async _loadHistory(entities, room, generation) {
        this._histAsked = true;
        const hass = this._hass;
        const ids = [...new Set(P.data.HISTORY_ROLES.map(r => entities[r]).concat(room ? [room] : []).filter(Boolean))];
        if (!ids.length || typeof hass.callWS !== "function") { this._ui.historyFailed = true; return; }
        const now = Date.now();
        try {
          const res = await hass.callWS({
            type: "history/history_during_period", entity_ids: ids,
            start_time: new Date(now - 86400000).toISOString(), end_time: new Date(now).toISOString(),
            minimal_response: false, no_attributes: false, significant_changes_only: false, include_start_time_state: false,
          });
          if (generation !== this._historyGeneration) return;
          const parsed = P.data.parseHistory(res, entities, room, hass.config?.unit_system?.temperature);
          const live = this._buf.samples.filter(s => !parsed.samples.length || s.t > parsed.samples.at(-1).t);
          parsed.samples = parsed.samples.concat(live);
          P.assess.retainLivePhases(parsed, this._buf);
          P.data.appendLive(parsed, this._hass, entities, Date.now() / 1000);
          this._buf = parsed;
        } catch (err) {
          if (generation !== this._historyGeneration) return;
          this._ui.historyFailed = true;
          console.debug("daikin-efficiency-card: history unavailable", err);
        }
        this._sig = null;
        this._draw();
      },

      _liveState() {
        return { range:this._ui.range, end:this._ui.liveEnd, eventId:this._ui.liveEventId };
      },
      _setLive(state) {
        this._ui.range = state.range;
        this._ui.liveEnd = state.end;
        this._ui.liveEventId = state.eventId;
        this._ui.liveSample = null;
      },
      _liveSamples(el) {
        const plot = el.getAttribute("data-live-plot");
        return this._lastModel.win.samples.filter(p => P.liveWindow.isSelectable(plot, p));
      },
      _selectLiveSample(el, at, direction = 0, maxDistance = Infinity) {
        const samples = this._liveSamples(el);
        if (!samples.length) return;
        const selected = this._ui.liveSample;
        const i = samples.findIndex(p => p.t === selected);
        const index = direction && i !== -1 ? Math.min(samples.length - 1, Math.max(0, i + direction))
          : !Number.isFinite(at) ? samples.length - 1
          : samples.reduce((best,p,j) => Math.abs(p.t-at) < Math.abs(samples[best].t-at) ? j : best, 0);
        const sample = samples[index];
        // A pointer in missing history must not select a distant reading or
        // freeze the following-now window. Keyboard navigation is unrestricted.
        if (Number.isFinite(at) && Math.abs(sample.t - at) > maxDistance) return;
        this._ui.liveSample = sample.t;
        if (!this._lastModel.win.historical) this._ui.liveEnd = this._lastModel.win.to;
      },
      _liveKey(ev) {
        const el = ev.target?.closest?.("[data-act]");
        const act = el?.getAttribute("data-act");
        if (act === "live-sample" && ["ArrowLeft","ArrowRight","Enter"," "].includes(ev.key)) {
          ev.preventDefault();
          this._selectLiveSample(el, this._ui.liveSample ?? NaN, ev.key === "ArrowLeft" ? -1 : ev.key === "ArrowRight" ? 1 : 0);
          this._draw();
        } else if (act === "cop-hour" && ["Enter"," "].includes(ev.key)) {
          ev.preventDefault();
          this._onClick(ev);
        } else if (act === "bucket" && el.matches("circle.pt") && ["Enter"," ","Escape"].includes(ev.key)) {
          ev.preventDefault();
          const key = el.getAttribute("data-key");
          if (ev.key === "Escape") { this._ui.bucket = "off"; this._draw(); }
          else this._onClick(ev);
          [...this.shadowRoot.querySelectorAll("circle.pt")].find(p => p.getAttribute("data-key") === key)?.focus();
        }
      },
      _liveDown(ev) {
        const el = ev.target?.closest?.("[data-live-plot]");
        if (!el || !this._lastModel?.win || (ev.pointerType === "mouse" && ev.button !== 0) || ev.isPrimary === false) return;
        const rect = el.getBoundingClientRect();
        if (!rect.width) return;
        this._livePointer = { id:ev.pointerId, x:ev.clientX, y:ev.clientY, el,
          width:rect.width, span:Number(el.getAttribute("data-live-to")) - Number(el.getAttribute("data-live-from")),
          end:this._lastModel.win.to, drag:false };
      },
      _liveMove(ev) {
        const p = this._livePointer;
        if (!p || p.id !== ev.pointerId) return;
        const dx = Math.abs(ev.clientX-p.x), dy = Math.abs(ev.clientY-p.y);
        if (!p.drag && dy > 10 && dy >= dx) { this._livePointer = null; return; }
        if (!p.drag && dx > 10 && dx > 1.25 * dy) {
          p.drag = true;
          try { p.el.setPointerCapture?.(ev.pointerId); } catch (err) { /* pointer already ended */ }
          p.el.classList.add("live-scrub");
        }
      },
      _liveUp(ev, cancelled = false) {
        const p = this._livePointer;
        if (!p || p.id !== ev.pointerId) return;
        this._livePointer = null;
        p.el.classList.remove("live-scrub");
        if (!p.drag) return;
        this._liveNoClickUntil = Date.now() + 400;
        if (cancelled) return;
        const L = P.liveWindow, bounds = L.bounds(Date.now()/1000), range = this._ui.range;
        if (range === "24h") return;
        const delta = (ev.clientX - p.x) / p.width * p.span;
        const sign = p.el.getAttribute("data-live-plot") === "overview" ? 1 : -1;
        const end = Math.max(bounds.earliest + L.presets[range], Math.min(bounds.latest, p.end + sign * delta));
        this._setLive({ range, end, eventId:null });
        this._draw();
      },
      _liveClick(ev, el, act) {
            const L = P.liveWindow, state = this._liveState(), bounds = L.bounds(Date.now()/1000);
            if (el.disabled) return;
            if (act === "range") this._setLive(L.selectRange(state, el.getAttribute("data-range"), bounds));
            else if (act === "live-now") this._setLive(L.goLive(state));
            else if (act === "live-back" || act === "live-forward") this._setLive(L.shift(state, act === "live-back" ? -1 : 1, bounds));
            else if (act === "live-event") this._setLive(L.jump(state, this._lastModel.liveEvents.find(e => e.id === el.getAttribute("data-key")), bounds));
            else if (act === "live-sample") {
              if (ev.detail && this._liveNoClickUntil > Date.now()) return;
              const rect = el.getBoundingClientRect(), from = Number(el.getAttribute("data-live-from")), to = Number(el.getAttribute("data-live-to"));
              const secondsPerPixel = rect.width > 0 ? (to-from)/rect.width : 0;
              const at = ev.detail && secondsPerPixel > 0 ? from + (ev.clientX-rect.left)*secondsPerPixel : NaN;
              // A full-day narrow plot can put minutes into one CSS pixel.
              // Keep the visible dot hittable, but don't search farther into a blank span.
              this._selectLiveSample(el, at, 0, Math.max(L.maxSampleGap / 2, 2 * secondsPerPixel));
            } else if (act === "live-line") {
              const key = el.getAttribute("data-key"), hidden = this._ui.hidden || (this._ui.hidden = {});
              if (hidden[key]) delete hidden[key]; else hidden[key] = true;
            } else return false;
        return true;
      },
  };
  function preserveEventFocus(root, patch) {
    const active = root.activeElement;
    const key = active?.matches?.(".live-events [data-act='live-event']") && active.getAttribute("data-key");
    patch();
    if (!key || root.activeElement?.getAttribute("data-key") === key) return;
    // The positional DOM patch can reuse a focused button for a different
    // event when a newer row is inserted or retained history rolls forward.
    const list = root.querySelector(".live-events");
    const sameEvent = list?.open && [...list.querySelectorAll("[data-act='live-event']")]
      .find(button => button.getAttribute("data-key") === key);
    (sameEvent || list?.querySelector("summary"))?.focus({ preventScroll:true });
  }

  function bind(card) {
    card.shadowRoot.addEventListener("keydown", (ev) => card._liveKey(ev));
    card.shadowRoot.addEventListener("pointerdown", (ev) => card._liveDown(ev));
    card.shadowRoot.addEventListener("pointermove", (ev) => card._liveMove(ev));
    card.shadowRoot.addEventListener("pointerup", (ev) => card._liveUp(ev));
    card.shadowRoot.addEventListener("pointercancel", (ev) => card._liveUp(ev, true));
  }
  P.liveUI = { displayInputs, appendPhaseObservation, STYLE: LIVE_STYLE, pick: lang => (LT[lang] || LT.en)[9], methods, bind, preserveEventFocus, renderTimeline, parseHistory, appendLive };
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
