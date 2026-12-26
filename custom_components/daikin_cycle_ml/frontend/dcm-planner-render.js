/*
 * Daikin Cycle ML — Planner card: HTML and the day's timeline (SVG). Part
 * of custom:daikin-planner-card (see daikin-planner-card.js). Pure string
 * building, no DOM: tested under Node.
 *
 * The timeline stacks lanes on one time axis (price, sun, outside, tank,
 * planned heat pump power, runs, plan). Before the now line everything is
 * measured (solid, full colour); after it forecast and plan (dashed,
 * lighter). Every hour is a tap target that opens its values below.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  /* drawing width: 640 units, 400 on a narrow card (a phone) so the
     labels keep a readable size once the SVG is scaled to the card */
  let W = 640, L = 78, PW = W - L - 10;
  function geometry(narrow) { W = narrow ? 400 : 640; L = narrow ? 70 : 78; PW = W - L - 8; }
  const C = { cheap: "#43A047", normal: "#90A4AE", expensive: "#E53935", solar: "#FFB300", t_out: "#0097E0", tank: "#8E24AA",
    hp: "#26A69A", heating: "#FB8C00", dhw: "#8E24AA", cooling: "#29B6F6", other: "#8E8E93", defrost: "#4FC3F7",
    preheat: "#F4511E", coast: "#5C6BC0", dhw_reheat: "#8E24AA", solar_boost: "#7CB342", spare: "#7CB342", none: "#B0BEC5" };
  const f1 = (v) => (Math.round(v * 10) / 10).toFixed(1);

  function lanes(m) {
    const tl = m.tl, out = [{ key: "price", h: 54 }];
    if (tl.solarMax > 0) out.push({ key: "solar", h: 30 });
    if (tl.tMin !== null) out.push({ key: "t_out", h: 44 });
    if (tl.tank.length || tl.tankPlan.length) out.push({ key: "tank", h: 44 });
    if (tl.hp.length) out.push({ key: "hp", h: 30 });
    out.push({ key: "runs", h: 16 }, { key: "plan", h: 20 });
    let y = 18;
    for (const ln of out) { ln.y = y; y += ln.h + 8; }
    return { list: out, height: y + 14 };
  }

  const X = (fx) => L + fx * PW;

  /* a line in two parts: measured (solid) up to now, forecast (dashed) after */
  function line(pts, y0, h, lo, hi, color, nowX, dashedOnly, markForecastPoint = false) {
    if (!pts.length) return "";
    const span = hi - lo || 1;
    const Y = (v) => y0 + h - 3 - ((v - lo) / span) * (h - 6);
    const path = (list) => list.map((p, i) => (i ? "L" : "M") + X(p.x).toFixed(1) + " " + Y(p.v).toFixed(1)).join("");
    const past = dashedOnly ? [] : pts.filter((p) => nowX === null || p.x <= nowX + 1e-9);
    const fut = dashedOnly ? pts : pts.filter((p) => nowX !== null && p.x >= nowX - 1e-9);
    let s = "";
    if (past.length > 1) s += `<path d="${path(past)}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>`;
    if (past.length === 1) s += `<circle cx="${X(past[0].x).toFixed(1)}" cy="${Y(past[0].v).toFixed(1)}" r="2" fill="${color}"/>`;
    if (fut.length > 1) s += `<path d="${path(fut)}" fill="none" stroke="${color}" stroke-width="2" stroke-dasharray="5 3" opacity=".85"/>`;
    if (fut.length === 1 && markForecastPoint) s += `<circle cx="${X(fut[0].x).toFixed(1)}" cy="${Y(fut[0].v).toFixed(1)}" r="2" fill="none" stroke="${color}" opacity=".85"/>`;
    return s;
  }

  /* Keep a gap wherever there is no value. Join adjacent measured and
     forecast runs only at their boundary, with a dashed transition. */
  function outdoorLines(rows, n, y0, h, lo, hi) {
    const groups = [];
    let prior = null;
    for (const r of rows) {
      if (r.v === null || (r.src !== "measured" && r.src !== "forecast")) {
        prior = null;
        continue;
      }
      const point = { x: (r.i + 0.5) / n, v: r.v };
      const adjacent = prior !== null && r.i === prior.i + 1;
      if (!adjacent || r.src !== prior.src) {
        const points = adjacent && r.src === "forecast" ? [prior.point] : [];
        groups.push({ src: r.src, points });
      }
      groups.at(-1).points.push(point);
      prior = { i: r.i, src: r.src, point };
    }
    return groups.map((g) => line(g.points, y0, h, lo, hi, C.t_out, null, g.src === "forecast", true)).join("");
  }

  function laneSvg(ln, m) {
    const tl = m.tl, T = m.T, n = tl.price.length || tl.t_out.length || 24, bw = PW / n;
    const y0 = ln.y, h = ln.h, now = tl.nowX;
    const past = (i) => now !== null && (i + 1) / n <= now + 1e-9;
    let s = `<text class="ln" x="4" y="${y0 + 11}">${P.model.esc(T.lanes[ln.key])}</text>`;
    const scale = (txt) => `<text class="sc" x="4" y="${y0 + 23}">${P.model.esc(txt)}</text>`;
    s += `<rect class="bg" x="${L}" y="${y0}" width="${PW}" height="${h}" rx="3"/>`;
    if (ln.key === "price" && tl.displayPriceMax !== null) {
      const lo = Math.min(0, tl.displayPriceMin), span = Math.max(0, tl.displayPriceMax) - lo || 1;
      for (const r of tl.displayPrice) {
        if (r.v === null) continue;
        const bh = Math.max(2, ((r.v - lo) / span) * (h - 4));
        s += `<rect x="${(L + r.i * bw + 0.8).toFixed(1)}" y="${(y0 + h - bh).toFixed(1)}" width="${Math.max(1, bw - 1.6).toFixed(1)}" height="${bh.toFixed(1)}" `
          + `rx="1.5" fill="${C[r.level || "none"]}" opacity="${past(r.i) ? 0.45 : 1}"/>`;
      }
      s += scale(m.cash(tl.displayPriceMin) + "–" + m.cash(tl.displayPriceMax));
    } else if (ln.key === "price") {
      s += `<text class="sc" x="${L + 6}" y="${y0 + h / 2 + 3}">${P.model.esc(T.none)}</text>`;
    } else if (ln.key === "solar") {
      for (const r of tl.solar) {
        if (!r.kw) continue;
        const bh = Math.max(1.5, (r.kw / tl.solarMax) * (h - 4));
        s += `<rect x="${(L + r.i * bw + 0.8).toFixed(1)}" y="${(y0 + h - bh).toFixed(1)}" width="${Math.max(1, bw - 1.6).toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${C.solar}" opacity="${past(r.i) ? 0.45 : 0.9}"/>`;
        /* #641: the spare part (after the house, the heat pump and the battery) as an inner bar */
        if (r.spare > 0) {
          const sh = Math.max(1, (Math.min(r.spare, r.kw) / tl.solarMax) * (h - 4));
          s += `<rect x="${(L + r.i * bw + bw * 0.3).toFixed(1)}" y="${(y0 + h - sh).toFixed(1)}" width="${Math.max(1, bw * 0.4).toFixed(1)}" height="${sh.toFixed(1)}" fill="${C.spare}"/>`;
        }
      }
      s += scale(f1(tl.solarMax) + " kW");
    } else if (ln.key === "t_out") {
      const lo = Math.floor(tl.tMin - 0.5), hi = Math.ceil(tl.tMax + 0.5);
      s += outdoorLines(tl.t_out, n, y0, h, lo, hi);
      s += scale(lo + "…" + hi + " °C");
    } else if (ln.key === "tank") {
      const lo = Math.floor(tl.tankMin - 1), hi = Math.ceil(tl.tankMax + 1);
      const plan = tl.tankPlan.slice();
      if (tl.tank.length && plan.length) plan.unshift(tl.tank[tl.tank.length - 1]);
      s += line(tl.tank, y0, h, lo, hi, C.tank, null, false) + line(plan, y0, h, lo, hi, C.tank, null, true);
      s += scale(lo + "…" + hi + " °C");
    } else if (ln.key === "hp") {
      for (const r of tl.hp) {
        const i = Math.round(r.x * n), bh = tl.hpMax > 0 ? Math.max(1, (r.kw / tl.hpMax) * (h - 4)) : 0;
        if (bh) s += `<rect x="${(L + i * bw + 0.8).toFixed(1)}" y="${(y0 + h - bh).toFixed(1)}" width="${Math.max(1, bw - 1.6).toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${C.hp}" opacity=".75"/>`;
      }
      s += scale(f1(tl.hpMax) + " kW");
    } else if (ln.key === "runs") {
      for (const r of tl.runs) {
        const x0 = X(r.x0), w = Math.max(1.5, X(r.x1) - x0);
        s += `<rect x="${x0.toFixed(1)}" y="${y0 + 2}" width="${w.toFixed(1)}" height="${h - 4}" rx="2" fill="${C[r.mode] || C.other}"/>`;
        if (r.defrost) s += `<rect x="${x0.toFixed(1)}" y="${y0}" width="${w.toFixed(1)}" height="3" fill="${C.defrost}"/>`;
      }
    } else {
      for (const p of tl.plan) {
        const x0 = X(p.x0), w = Math.max(3, X(p.x1) - x0);
        const done = now !== null && p.x1 <= now + 1e-9;
        s += `<rect x="${x0.toFixed(1)}" y="${y0 + 2}" width="${w.toFixed(1)}" height="${h - 4}" rx="3" fill="${C[p.kind]}" opacity="${done ? 0.4 : 0.9}"/>`;
        if (w > 44) s += `<text class="pl" x="${(x0 + w / 2).toFixed(1)}" y="${y0 + h / 2 + 3.5}">${P.model.esc(T.legend[p.kind])}</text>`;
      }
    }
    return s;
  }

  function timelineSvg(m) {
    geometry(!!m.narrow);
    const tl = m.tl, T = m.T, lay = lanes(m), H = lay.height, n = m.hours.length || 24, bw = PW / n;
    const step = m.narrow ? 6 : 3;
    let s = `<svg class="tl" viewBox="0 0 ${W} ${H}" role="img" aria-label="${P.model.esc(T.today)}">`;
    for (let i = 0; i <= n; i += step) {
      const x = (L + i * bw).toFixed(1);
      s += `<line class="gl" x1="${x}" y1="14" x2="${x}" y2="${H - 14}"/>`;
      if (i < n && m.hours[i]) s += `<text class="ax" x="${x}" y="${H - 3}">${P.model.esc(m.hours[i].label)}</text>`;
    }
    for (const ln of lay.list) s += laneSvg(ln, m);
    if (m.hour) s += `<rect class="sel" x="${(L + m.hour.i * bw).toFixed(1)}" y="14" width="${bw.toFixed(1)}" height="${H - 28}"/>`;
    if (tl.nowX !== null && tl.nowX > 0 && tl.nowX < 1) {
      const x = X(tl.nowX).toFixed(1);
      s += `<line class="now" x1="${x}" y1="12" x2="${x}" y2="${H - 14}"/><text class="nowt" x="${x}" y="10">${P.model.esc(T.legend.now)}</text>`;
    }
    for (let i = 0; i < n; i++) s += `<rect class="hit" data-h="${i}" x="${(L + i * bw).toFixed(1)}" y="14" width="${bw.toFixed(1)}" height="${H - 28}"/>`;
    return s + "</svg>";
  }

  function legend(m) {
    const T = m.T.legend, tl = m.tl;
    const it = (cls, color, txt) => `<span><i class="${cls}" style="${cls ? "border-color" : "background"}:${color}"></i>${P.model.esc(txt)}</span>`;
    const parts = [it("line", "var(--primary-text-color)", T.measured), it("dash", "var(--primary-text-color)", T.forecast)];
    if (tl.price.some((r) => r.level)) parts.push(it("", C.cheap, T.cheap), it("", C.expensive, T.expensive));
    if (tl.solar.some((r) => r.spare > 0)) parts.push(it("", C.spare, T.spare));
    const modes = [...new Set(tl.runs.map((r) => r.mode))].filter((x) => C[x]);
    for (const md of modes) parts.push(it("", C[md], T[md] || md));
    if (tl.runs.some((r) => r.defrost)) parts.push(it("", C.defrost, T.defrost));
    for (const k of [...new Set(tl.plan.map((p) => p.kind))]) parts.push(it("", C[k], T[k]));
    return `<div class="lg">${[...new Set(parts)].join("")}</div>`
      + [tl.historicalPrices && m.T.td.historical_prices, tl.missingHistoricalPrices && m.T.td.historical_prices_missing]
        .filter(Boolean).map((text) => `<p class="muted">${P.model.esc(text)}</p>`).join("");
  }

  function tiles(m) {
    return `<div class="tiles">` + m.tiles.map((t) => `<div class="tile${t.wide ? " wide" : ""}${t.level ? " lv-" + t.level : ""}">`
      + `<div class="tk">${P.model.esc(t.k)}</div><div class="tv">${P.model.esc(t.v)}</div>`
      + (t.sub ? `<div class="ts">${P.model.esc(t.sub)}</div>` : "") + `</div>`).join("") + `</div>`;
  }

  function hourBox(m) {
    if (!m.hour) return `<div class="muted hint">${P.model.esc(m.T.tap_hint)}</div>`;
    return `<div class="hour"><div class="hh">${P.model.esc(m.hour.title)}<button class="x" data-act="close" aria-label="close">×</button></div>`
      + `<div class="kvs">` + m.hour.rows.map((r) => `<div class="kv"><span>${P.model.esc(r[0])}</span><b>${P.model.esc(r[1])}</b></div>`).join("")
      + `</div></div>`;
  }

  function notes(m) {
    return m.notes.map((n) => `<div class="note ${n.cls}">${P.model.esc(n.text)}</div>`).join("");
  }

  function cost(m) {                     /* #643: yesterday's cost against its usual hours */
    if (!m.cost) return "";
    return `<div class="note cost" data-cost="${m.cost.saved === null ? "none" : m.cost.saved >= 0 ? "saved" : "lost"}">`
      + m.cost.lines.map((l) => `<div>${P.model.esc(l)}</div>`).join("") + `</div>`;
  }

  function actionList(m) {
    const items = m.planned.slice().sort((a, b) => (a.past - b.past) || (a.start - b.start));
    const row = (a) => `<div class="act k-${a.kind}${a.past ? " past" : ""}"><div class="ah"><b>${P.model.esc(a.title)}</b>`
      + (a.basis ? `<span class="bs">${P.model.esc(a.basis)}</span>` : "") + `</div>`
      + (a.why ? `<div class="aw">${P.model.esc(a.why)}</div>` : "")
      + (a.saving ? `<div class="sv">${P.model.esc(a.saving)}</div>` : "") + `</div>`;
    const bands = m.bands.filter((b) => !b.past).map((b) => `<span class="chip k-${b.kind}" title="${P.model.esc(b.why)}">${P.model.esc(b.title)}</span>`);
    return `<div class="acts">${items.length ? items.map(row).join("") : `<div class="note">${P.model.esc(m.T.nothing_next)}</div>`}</div>`
      + (bands.length ? `<div class="chips">${bands.join("")}</div>` : "");
  }

  function savingsTable(m, label = (r) => r.name) {
    const T = m.T;
    if (!m.savings.length) return `<div class="note">${P.model.esc(T.sv_none)}</div>`;
    const cols = ["week", "month", "season", "total"];
    return `<h4>${P.model.esc(T.sv_head)}</h4><div class="tw"><table><tr><th>${P.model.esc(T.sv_cols.name)}</th>`
      + cols.map((c) => `<th class="r">${P.model.esc(T.sv_cols[c])}</th>`).join("") + `</tr>`
      + m.savings.map((r) => `<tr><td>${P.model.esc(label(r))}</td>` + cols.map((c) => `<td class="r${r[c].cost !== null && r[c].cost < 0 ? " neg" : ""}">`
        + `${P.model.esc(r.fmt(r[c]))}${r[c].kwh !== null ? `<br><small>${P.model.esc(P.model.fmt(r[c].kwh, 1, m.lang))} ${T.sv_kwh}</small>` : ""}</td>`).join("") + `</tr>`).join("")
      + `</table></div><div class="muted">${P.model.esc(T.sv_basis)}</div>`;
  }

  const controlIcons = {
    calendar: "M5 4h14a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm2-2v4m10-4v4M3 9h18m-13 5h3m3 0h3m-9 3h3",
    settings: "M5 3v18m7-18v18m7-18v18M2 9h6m1 6h6m1-8h6",
  };
  const topIcon = (name) => `<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${controlIcons[name]}"/></svg>`;
  const nativeCopy = {
    en: ["DCM off", "DCM asks first", "DCM automatic", "Control status unavailable", "Recommendations are not commands.",
      "View who is in control", "Native status", "Commissioning guide"],
    pl: ["DCM wyłączone", "DCM najpierw pyta", "DCM automatycznie", "Stan sterowania niedostępny", "Zalecenia nie są poleceniami.",
      "Zobacz, kto steruje", "Stan sterowania wbudowanego", "Instrukcja uruchamiania"],
    nl: ["DCM uit", "DCM vraagt eerst", "DCM automatisch", "Regelstatus niet beschikbaar", "Adviezen zijn geen opdrachten.",
      "Bekijk wie regelt", "Native status", "Gids voor inbedrijfstelling"],
    fr: ["DCM désactivé", "DCM demande", "DCM automatique", "État du pilotage indisponible", "Les conseils ne sont pas des commandes.",
      "Voir qui pilote", "État du pilotage natif", "Guide de mise en service"],
    it: ["DCM spento", "DCM chiede", "DCM automatico", "Stato del controllo non disponibile", "I consigli non sono comandi.",
      "Vedi chi controlla", "Stato del controllo integrato", "Guida alla messa in servizio"],
    de: ["DCM aus", "DCM fragt", "DCM automatisch", "Steuerungsstatus nicht verfügbar", "Empfehlungen sind keine Befehle.",
      "Sehen, wer steuert", "Status der integrierten Steuerung", "Anleitung zur Inbetriebnahme"],
  };

  function nativePresentation(m) {
    const words = nativeCopy[m.lang] || nativeCopy.en, state = P.control?.nativeStatus(m);
    const mode = P.control?.overallMode?.(state) || state?.mode || "unknown";
    const advice = ({en:"Native Advise",
    pl:"Zalecenia wbudowane", nl:"Native advies", fr:"Conseil natif", it:"Consiglio integrato",
    de:"Integrierte Empfehlung"})[m.lang] || "Native Advise";
    return { mode, label: mode === "advise" ? advice : words[["off", "ask", "act", "unknown"].indexOf(mode)], advice: words[4],
      owner: words[5], heading: words[6], guide: words[7] };
  }

  function header(m) {
    const T = m.T, esc = P.model.esc, td = m.today, native = nativePresentation(m);
    const dev = m.hass?.entities?.[m.ids.cycle_state]?.device_id;
    const model = m.hass?.devices?.[dev]?.model || m.hass?.states?.[m.ids.cycle_state]?.attributes?.configured_model;
    const sub = ["Daikin Cycle ML"];
    if (typeof model === "string" && model.trim()) sub.push(model.trim());
    if (m.day) sub.push(m.day);
    if (td?.updated) sub.push(td.updated);
    return `<div class="head control-head"><div class="ic" aria-hidden="true">${topIcon("calendar")}</div><div class="hm"><div class="ht">${esc(m.title)}</div>`
      + `<div class="hs">${esc(sub.join(" · "))}${td?.stale ? ` · <span class="stale">${esc(T.td.stale)}</span>` : ""}</div></div>`
      + (m.status === "ok" ? `<span class="advo planner-native-mode" data-planner-native-mode="${native.mode}">${esc(native.label)}</span>` : "")
      + (m.status === "ok" || m.settingsAvailable ? `<button type="button" class="planner-gear" data-planner-settings data-card-settings aria-label="${esc(T.tabs.settings)}" title="${esc(T.tabs.settings)}" aria-expanded="${m.tab === "settings"}">${topIcon("settings")}</button>` : "") + "</div>";
  }

  const connectionBroken = b => b?.status === "unavailable" && b.shared_status !== "changed" && b.api_connected !== true;
  const brokenIcon = '<span class="ti" aria-hidden="true">⛓️‍💥</span>';
  const visibleTabs = (m) => [...m.tabs.filter((t) => t !== "settings"), "settings"];
  function tabBar(m) {
    const T = m.T, esc = P.model.esc;
    const tabs = visibleTabs(m);
    return `<div class="tabs control-tabs" role="tablist" aria-label="${esc(m.title)}" style="--n:${tabs.length}">` + tabs.map((t) => {
      const current = t === m.tab;
      const broken = t === "emhass" && !m.emhassStreamOffline && connectionBroken(m.emhass);
      const label = esc(T.tabs[t]);
      const accessible = broken ? label + " · " + esc(T.em.offline) : label;
      return `<button class="tab${current ? " on" : ""}" type="button" role="tab" id="planner-tab-${t}" `
        + `aria-selected="${current}" aria-controls="planner-tabpanel" aria-label="${accessible}" tabindex="${current ? 0 : -1}" `
        + `data-tab="${t}"${t === "settings" ? ' data-planner-settings' : ""}>${broken ? brokenIcon : ""}<span class="tn">${label}</span></button>`;
    }).join("") + `</div>`;
  }

  function inputFreshness(m) {
    const t = m.T.inputFreshness, { esc, fill } = P.model;
    const inputs = m.inputFreshness || [];
    if (!inputs.length) return "";
    return `<section class="input-freshness" aria-label="${esc(t.title)}"><strong>${esc(t.title)}</strong><ul>`
      + inputs.map((x) => {
        const details = [x.updated ? fill(t.updated, { date: x.updated }) : null,
          x.through ? fill(t.through, { date: x.through }) : null].filter(Boolean);
        return `<li><b>${esc(t.sources[x.kind])}:</b> ${esc(x.scopeAmbiguous ? t.scopeAmbiguous : x.partlyCached ? t.partlyCached : t.status[x.status])}`
          + (details.length ? `<small>${esc(details.join(" · "))}</small>` : "") + "</li>";
      }).join("") + "</ul></section>";
  }

  const exchange = {
    en:["Export only. The diagnostic sensor provides local data. No EMHASS plan is linked.",
        "The bridge compares planned pump power with available meter readings. A plan alone cannot confirm a change.",
        "Fresh power request. Check Control for permission and device confirmation.",
        "No current power request to Comfort Trim."],
    pl:["Tylko eksport. Czujnik diagnostyczny udostępnia dane lokalnie. Nie połączono planu EMHASS.",
        "Mostek porównuje planowaną moc pompy z dostępnymi odczytami licznika. Sam plan nie potwierdza zmiany.",
        "Nowe żądanie mocy. Zgodę i potwierdzenie z urządzenia sprawdzisz na karcie Sterowanie.",
        "Brak aktualnego żądania mocy dla korekty komfortu."],
    nl:["Alleen export. De diagnosesensor levert lokale gegevens. Er is geen EMHASS-plan gekoppeld.",
        "De verbinding vergelijkt het geplande vermogen met beschikbare metingen. Een plan alleen bevestigt geen wijziging.",
        "Actueel vermogensverzoek. Controleer bij Regeling de toestemming en bevestiging door het toestel.",
        "Geen actueel vermogensverzoek aan Comfort Trim."],
    fr:["Export uniquement. La sonde de diagnostic fournit des données locales. Aucun plan EMHASS lié.",
        "Le pont compare la puissance prévue aux mesures disponibles. Un plan seul ne confirme aucun changement.",
        "Demande de puissance récente. Vérifiez le consentement et la confirmation de l’appareil dans Pilotage.",
        "Aucune demande de puissance actuelle pour Comfort Trim."],
    it:["Solo esportazione. Il sensore diagnostico fornisce dati locali. Nessun piano EMHASS collegato.",
        "Il collegamento confronta la potenza prevista con le misure disponibili. Il piano da solo non conferma una modifica.",
        "Richiesta di potenza recente. Controlla il consenso e la conferma del dispositivo in Controllo.",
        "Nessuna richiesta di potenza attuale per Comfort Trim."],
    de:["Nur Export. Der Diagnosesensor stellt lokale Daten bereit. Kein EMHASS-Plan verknüpft.",
        "Die Verbindung vergleicht die geplante Leistung mit verfügbaren Messwerten. Ein Plan allein bestätigt keine Änderung.",
        "Aktuelle Leistungsanforderung. Prüfe Freigabe und Gerätebestätigung in der Steuerung.",
        "Keine aktuelle Leistungsanforderung für Comfort Trim."]
  };

  function exportNote(m) {
    const id = m.ids.emhass, entity = id && m.hass?.states?.[id];
    return entity?.state === "not_configured" && entity.attributes?.bridge_configured === false
      && !entity.attributes.restored && !m.hass.entities?.[id]?.disabled_by
      ? `<p class="note" data-em-export>EMHASS · ${(exchange[m.lang] || exchange.en)[0]}</p>` : "";
  }

  const emhassStreamCopy = {
    en: ["Home Assistant disconnected", "Live EMHASS data is hidden. Any comparison shown is from the last update."],
    pl: ["Home Assistant rozłączony", "Bieżące dane EMHASS są ukryte. Widoczne porównanie pochodzi z ostatniej aktualizacji."],
    nl: ["Verbinding met Home Assistant verbroken", "Live EMHASS-gegevens zijn verborgen. Een getoonde vergelijking komt uit de laatste update."],
    fr: ["Home Assistant déconnecté", "Les données EMHASS en direct sont masquées. La comparaison affichée provient de la dernière mise à jour."],
    it: ["Home Assistant disconnesso", "I dati EMHASS in tempo reale sono nascosti. I confronti mostrati risalgono all’ultimo aggiornamento."],
    de: ["Home Assistant getrennt", "EMHASS-Livedaten sind ausgeblendet. Angezeigte Vergleiche stammen aus der letzten Aktualisierung."],
  };

  function emhassView(m) {
    const b = m.emhass, t = m.T.em, fmt = (v, unit = " kWh") =>
      Number.isFinite(v) ? v.toLocaleString(m.lang, {maximumFractionDigits: 3}) + unit : "—";
    const metric = (label, value) => `<div><small>${label}</small><strong>${value}</strong></div>`;
    const validTime = P.model.emhassValidTime;
    const rows = Array.isArray(b.series) ? b.series.slice(-288)
      .filter(r => validTime(r?.start)).sort((a, b) => a.start - b.start) : [];
    const hh = ts => validTime(ts) ? m.hhmm(ts) : "—";
    const historyTimes = new Map();
    for (const {start} of rows) {
      const hour = hh(start);
      const entry = historyTimes.get(hour) || {count:0, days:new Set()};
      entry.count++;
      entry.days.add(m.hhmm.day(start));
      historyTimes.set(hour,entry);
    }
    const historyLabel = ts => {
      const hour = hh(ts), entry = historyTimes.get(hour);
      if (!entry || entry.count <= 1) return hour;
      const date = entry.days.size > 1 ? m.hhmm.day(ts) + " · " : "";
      return P.model.esc(date + hour + " " + m.hhmm.offset(ts));
    };
    const step = [300,600,900,1800,3600].includes(b.mapping?.step_seconds) ? b.mapping.step_seconds : 1800;
    const first = rows[0]?.start, span = rows.at(-1)?.start - first + step;
    const max = Math.max(.001, ...rows.flatMap(r => [r.plan, r.meter, r.reference]).filter(Number.isFinite));
    const bar = (v, cls) => v > 0 && Number.isFinite(v) ? `<i class="${cls}" style="height:${100*v/max}%"></i>`
      : v === 0 ? `<i class="${cls} em-zero"></i>` : "";
    const disclosure = id => `data-emhass-disclosure="${id}"${m.emhassOpen?.has(id) ? " open" : ""}`;
    const graph = rows.map(r => {
      const label = `${historyLabel(r.start)} · ${t.plan} ${fmt(r.plan)} · ${r.exact ? t.actual : t.estimate} ${fmt(r.meter)} · ${t.base} ${fmt(r.reference)}`;
      return `<div class="em-slot" style="left:${100*(r.start-first)/span}%;width:${100*step/span}%" title="${label}" aria-label="${label}" role="img">${bar(r.plan,"em-plan")}${bar(r.meter,r.exact ? "em-meter":"em-est")}${Number.isFinite(r.reference) ? `<b style="bottom:${100*r.reference/max}%"></b>` : ""}</div>`;
    }).join("");
    const offline = m.emhassStreamOffline === true;
    const [offlineStatus, offlineHint] = emhassStreamCopy[m.lang] || emhassStreamCopy.en;
    const broken = !offline && connectionBroken(b), drift = b.shared_status === "changed";
    const mode = ["monitor","enrich","legacy","append"].includes(b.shared_mode) ? t[b.shared_mode]
      : b.sync_enabled ? t.sync : t.read;
    const unverified = b.validation && !["inactive","matched","monitored"].includes(b.validation);
    const plan = m.emhassPlan;
    const matched = plan.length && b.validation === "matched";
    const status = offline ? offlineStatus : drift ? t.drift : broken ? brokenIcon + " " + t.offline : unverified ? t.unverified
      : matched ? t.matched : plan.length ? t.connected : t.noPlan;
    const hint = offline ? offlineHint : drift ? t.review : broken ? t.retry : b.validation === "rollback" ? t.pause
      : ["pending","checking"].includes(b.validation) ? t.pending
      : unverified ? (b.shared_mode === "monitor" ? t.check : t.prepare) : plan.length ? "" : t.solve;
    const stamp = ts => m.hhmm.day(ts) + " · " + hh(ts);
    const action = b.action === "dayahead-optim" ? t.day : b.action === "naive-mpc-optim" ? "MPC" : "";
    const meta = [mode, plan.length ? action : "", b.mapping?.step_seconds ? step/60 + " min" : "",
      plan.length && validTime(b.generated) ? t.last + " " + stamp(b.generated) : ""].filter(Boolean).join(" · ");
    const head = `<div class="em-head"><strong>EMHASS</strong><span role="status" class="${broken ? "em-broken" : hint ? "em-warn" : "em-ok"}">${status}</span></div>
      <small>${meta}</small>${hint ? `<p class="em-hint">${hint}</p>` : ""}`;

    const cfg = b.setup, map = b.mapping;
    const others = Array.isArray(cfg?.other_loads) ? cfg.other_loads.filter(Number.isInteger) : [];
    const split = others.length || plan.some(r => Number.isFinite(r.heating_watts) && r.heating_watts !== r.watts);
    const range = r => hh(r.start_utc) + " – " + hh(r.end_utc);
    function upcoming() {
      if (!plan.length) return "";
      const first = plan[0], last = plan.at(-1), duration = last.end_utc - first.start_utc;
      const peak = Math.max(1, ...plan.map(r => r.watts));
      const strip = plan.map(r => `<i title="${stamp(r.start_utc)} · ${fmt(r.watts," W")}"
        style="left:${100*(r.start_utc-first.start_utc)/duration}%;width:${100*(r.end_utc-r.start_utc)/duration}%;height:${100*Math.max(0,r.watts)/peak}%"></i>`).join("");
      const schedule = plan.map(r => `<tr><td>${m.hhmm.day(r.start_utc)}<br>${range(r)} <small>${m.hhmm.offset(r.start_utc)}</small></td>
        <td>${fmt(r.watts," W")}</td>${split ? `<td>${fmt(r.heating_watts," W")}</td>` : ""}</tr>`).join("");
      return `<div class="em-future"><div class="em-head"><div><small>${t.plan} · ${t.power}</small>
        <strong class="em-watts">${fmt(first.watts," W")}</strong></div><b>${range(first)}</b></div>
        ${Number.isFinite(first.tank_watts) ? `<small>${t.tankPower} · ${fmt(first.tank_watts," W")}</small>` : ""}
        ${split ? `<small>${t.space} · ${fmt(first.heating_watts," W")}</small>` : ""}
        <div class="em-strip" aria-hidden="true">${strip}</div>
        <div class="em-axis"><span>${stamp(first.start_utc)}</span><span>${stamp(last.end_utc)}</span></div>
        <details ${disclosure("upcoming")}><summary>${t.next} (${plan.length})</summary>
        <div class="em-scroll"><table><thead><tr><th>${t.slots}</th><th>${t.power}</th>${split ? `<th>${t.space}</th>` : ""}</tr></thead><tbody>${schedule}</tbody></table></div></details></div>`;
    }
    const signal = b.feedback;
    const asking = Number.isFinite(m.emhassFeedbackExpiry);
    const direction = asking && !broken && !drift ? signal.step : 0;
    const words = exchange[m.lang] || exchange.en;
    const effect = offline || broken || drift ? "" : `<p data-em-effect>${words[1]} ${words[direction === 1 || direction === -1 ? 2 : 3]}</p>`;
    const feedback = !offline && signal ? `<div class="em-feedback"><div class="em-head"><b>${t.feedback}</b>
      <strong>${asking ? fmt(signal.watts," W") : "—"}</strong></div>
      <small>${direction === 1 ? t.increase : direction === -1 ? t.decrease : t.steady}</small></div>` : "";
    const cost = b.forecast_cost;
    const forecast = matched && Number.isFinite(cost?.original) && Number.isFinite(cost.proposed)
      ? `<div class="em-cost"><div class="em-head"><b>${t.forecast}</b><strong>${fmt(cost.original,"")} → ${fmt(cost.proposed,"")}</strong></div><small>${t.currency}</small></div>` : "";
    const paired = b.paired_slots > 0 && Number.isFinite(b.planned_paired_kwh) && Number.isFinite(b.observed_paired_kwh);
    const delta = paired ? b.observed_paired_kwh - b.planned_paired_kwh : null;
    const signed = n => (n >= .0005 ? "+" : "") + fmt(Number.isFinite(n) && Math.abs(n)<.0005 ? 0 : n);
    const totals = paired ? `<div class="em-grid em-totals">${metric(t.plan,fmt(b.planned_paired_kwh))}${metric(t.actual,fmt(b.observed_paired_kwh))}${metric(t.delta,signed(delta))}</div>` : "";
    const coverage = `<div class="em-head"><small>${t.pairs} <b>${fmt(b.paired_slots,"")} / ${fmt(b.planned_slots,"")}</b></small>
      ${paired ? `<small>${t.error} <b>${fmt(b.energy_mae_kwh_per_slot)}</b></small>` : ""}</div>
      <small>${paired ? t.exact : t.missing}</small>`;
    const money = b.verified_slots>0 ? metric(t.verified,fmt(b.saved_kwh)) + metric(t.value,fmt(b.saved_eur," €"))
      + metric(t.slots,fmt(b.verified_slots,"")) : `<p>${t.none}</p>`;
    const series = graph ? `<div class="em-key"><span class="em-plan">${t.plan}</span><span class="em-meter">${t.actual}</span><span class="em-est">${t.estimate}</span><span>${t.base}</span></div>
      <div class="em-bars">${graph}</div><div class="em-axis"><span>${historyLabel(rows[0].start)}</span><span>${fmt(max)}</span><span>${historyLabel(rows.at(-1).start)}</span></div>
      <details ${disclosure("intervals")}><summary>${t.details}</summary><div class="em-scroll"><table><thead><tr><th></th><th>${t.plan}</th><th>${t.actual}*</th><th>${t.base}</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${historyLabel(r.start)}</td><td>${fmt(r.plan,"")}</td><td>${!r.exact && Number.isFinite(r.meter)?"≈ ":""}${fmt(r.meter,"")}</td><td>${fmt(r.reference,"")}</td></tr>`).join("")}</tbody></table></div><small>* ≈ ${t.estimate}</small></details>` : `<p>${t.wait}</p>`;
    const toggle = v => v ? t.on : t.off;
    const setup = typeof map?.meter === "string" ? `<details ${disclosure("setup")}><summary>${t.setup}</summary>
      <div class="em-grid">${metric(t.load,fmt(map.load_index,""))}${others.length ? metric(t.extra,others.join(", ")) : ""}
      ${cfg && b.shared_mode === "enrich" ? metric(t.tank,toggle(cfg.tank)) + metric(t.profile,toggle(cfg.profile)) : ""}
      ${cfg && ["enrich","legacy","append"].includes(b.shared_mode) ? metric(t.guard,toggle(cfg.restricted)) : ""}
      ${b.control ? metric(t.preheatBand,toggle(b.control.proactive)) + metric(t.tankSlots,toggle(b.control.execute_dhw)) : ""}
      ${typeof signal?.power === "string" ? metric(t.feedback,P.model.esc(signal.power)) : ""}
      </div><small>${t.meter} · ${P.model.esc(map.meter)}</small></details>` : "";
    const history = b.reference_slots > 0 ? `<h3>${t.history}</h3>
      <div class="em-head"><span>${t.diff} · ${fmt(b.reference_slots,"")} ${t.slots}</span><b>${signed(b.reference_delta_kwh)}</b></div>
      <small>${t.explain}</small>` : "";
    return `<section class="em-section">${head}${effect}${upcoming()}${feedback}${forecast}
      ${graph || !hint ? `<h3>${t.title}</h3>${totals}${graph ? coverage : ""}${series}
      ${history}<h3>${t.study}</h3><div class="em-grid">${money}</div>` : ""}
      <div class="em-footer">${setup}<a href="https://github.com/elRadix/daikin_cycle_ml/blob/beta/docs/EMHASS_BRIDGE.md" target="_blank" rel="noopener noreferrer">${t.guide}</a></div></section>`;
  }

  function render(m) {
    const T = m.T, esc = P.model.esc;
    let h = header(m);
    if (m.status !== "ok") {
      const note = m.status === "no_entity" ? T.no_entity : T.waiting;
      const body = m.tab === "emhass" && m.emhass ? emhassView(m)
        : m.tab === "settings" && m.settingsAvailable ? P.settings.render(m)
        : `<div class="note${m.status === "no_entity" ? " warn" : ""}" role="status">${esc(note)}</div>` + (P.health?.render(m) || "");
      if (!m.settingsAvailable) return m.tab === "emhass" ? h + body + (P.health?.render(m) || "") : h + `<div class="body">${body}</div>`;
      return h + tabBar(m) + `<div class="body" id="planner-tabpanel" role="tabpanel" aria-labelledby="planner-tab-${m.tab}">${body}</div>`;
    }
    // The slot stays mounted so an asynchronous invitation cannot replace a focused tab panel.
    h += tabBar(m) + `<div class="dcm-tour-slot">${P.tour?.render(m) || ""}</div><div class="body" id="planner-tabpanel" role="tabpanel" aria-labelledby="planner-tab-${m.tab}"${m.tab === "control" ? ' data-control-panel tabindex="-1"' : ""}>`;
    if (m.tab === "water") h += inputFreshness(m);
    if (m.tab === "today") h += (P.asks?.render(m) || "") + (P.health?.render(m) || "") + (m.today ? P.today.render(m) : tiles(m));
    else if (m.tab === "plan") h += m.plan ? (P.plan?.render(m) ?? P.views.renderPlan(m)) : actionList(m) + notes(m);
    else if (m.tab === "water") h += P.water.render(m);
    else if (m.tab === "emhass") h += emhassView(m);
    else if (m.tab === "savings") h += m.sv ? P.views.renderSavings(m) : savingsTable(m);
    else if (m.tab === "advice") h += P.views.renderAdvice(m);
    else if (m.tab === "control") h += P.control.render(m);
    else h += P.settings.render(m) + exportNote(m) + P.control.diagnostics(m);
    if (["today", "plan"].includes(m.tab)) {
      if (m.powerLimitBlocked) h += `<div class="note warn" data-power-limit-warning>${esc(T.powerLimitWarning)}</div>`;
      const info = inputFreshness(m) + (m.heatingSchedule
        ? `<div class="note" data-heating-schedule>${esc(m.heatingSchedule)}</div>` : "");
      if (info) {
        const labels = { en: "Sources and schedule",
        pl: "Źródła i harmonogram", nl: "Bronnen en schema",
          fr: "Sources et programme", it: "Fonti e programma" ,
          de: "Quellen und Zeitplan" };
        h += `<details class="tlx planner-context" data-planner-context${m.plannerContextOpen ? " open" : ""}>`
          + `<summary>${esc(labels[m.lang] || labels.en)}</summary>${info}</details>`;
      }
    }
    return h + `<div class="muted ro planner-footer"><span>${esc(T.read_only)}</span>${P.tour?.footer(m) || ""}</div></div>`;
  }

  P.render = { render, topIcon, header, tabBar, visibleTabs, nativePresentation, timelineSvg, lanes, legend, hourBox, notes, cost, tiles, actionList, savingsTable, COLORS: C };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
