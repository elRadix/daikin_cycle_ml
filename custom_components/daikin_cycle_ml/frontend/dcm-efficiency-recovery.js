/*
 * Daikin Cycle ML — Efficiency card: what a hot-water run costs the room (#1570).
 * Part of custom:daikin-efficiency-card (see daikin-efficiency-card.js).
 * Rows come from dhw_usage.room_recovery (engine/dhw_room.py). Pure strings.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const C = { lost: "#BF360C", before: "#43A047", expected: "#5C6BC0" };
  const T = {
    en: { title: "Room during and after hot water", before: "Before the run", low: "Lowest", lost: "Temperature loss", expect: "Expected recovery", real: "Real recovery",
      at: "at {t}", range: "usually {a} to {b}", open: "{a} or longer; back after {k} of {n} runs", learn: "after {n} comparable runs, now {have}", after: "after the run, at {t}", total: "{d} after hot water started",
      busy: "{d} so far", late: "{d} so far, longer than expected", wait: "starts after the run", none: "The room did not cool down.", gone: "The room sensor was unavailable during this run, so the loss and the recovery are not known.", never: "not back at {v} °C",
      earlier: "Earlier runs", col: ["Run", "Room", "Expected", "Real"], l_before: "Room before hot water", l_expect: "Expected back", min: "min", h: "h" },
    pl: { title: "Pomieszczenie podczas i po przygotowaniu CWU", before: "Przed cyklem", low: "Najniżej", lost: "Spadek temperatury", expect: "Oczekiwany powrót", real: "Rzeczywisty powrót",
      at: "o {t}", range: "zwykle od {a} do {b}", open: "{a} lub dłużej; powrót po {k} z {n} cykli", learn: "po {n} porównywalnych cyklach, teraz {have}", after: "po cyklu, o {t}", total: "{d} od rozpoczęcia przygotowania CWU",
      busy: "dotąd {d}", late: "dotąd {d}, dłużej niż oczekiwano", wait: "zacznie się po cyklu", none: "Pomieszczenie nie wystygło.", gone: "Czujnik pokojowy był niedostępny podczas tego cyklu, więc spadek i czas powrotu temperatury nie są znane.", never: "nie wróciło do {v} °C",
      earlier: "Wcześniejsze cykle", col: ["Cykl", "Pokój", "Oczekiwany", "Rzeczywisty"], l_before: "Pokój przed CWU", l_expect: "Oczekiwany powrót", min: "min", h: "h" },
    nl: { title: "Kamer tijdens en na warm water", before: "Voor de run", low: "Laagste", lost: "Temperatuurverlies", expect: "Verwacht herstel", real: "Echt herstel",
      at: "om {t}", range: "meestal {a} tot {b}", open: "{a} of langer; na {k} van {n} runs terug", learn: "na {n} vergelijkbare runs, nu {have}", after: "na de run, om {t}", total: "{d} na de start van warm water",
      busy: "{d} tot nu toe", late: "{d} tot nu toe, langer dan verwacht", wait: "begint na de run", none: "De kamer koelde niet af.", gone: "De kamersensor was weg tijdens deze run. Verlies en herstel zijn daardoor niet bekend.", never: "niet terug op {v} °C",
      earlier: "Eerdere runs", col: ["Run", "Kamer", "Verwacht", "Echt"], l_before: "Kamer voor warm water", l_expect: "Verwacht terug", min: "min", h: "u" },
    fr: { title: "Pièce pendant et après l’eau chaude", before: "Avant le cycle", low: "Minimum", lost: "Baisse", expect: "Retour prévu", real: "Retour réel",
      at: "à {t}", range: "en général {a} à {b}", open: "{a} ou plus ; revenue après {k} cycles sur {n}", learn: "après {n} cycles comparables, {have} pour l’instant", after: "après le cycle, à {t}", total: "{d} après le début de l’eau chaude",
      busy: "{d} jusqu’ici", late: "{d} jusqu’ici, plus long que prévu", wait: "commence après le cycle", none: "La pièce n’a pas refroidi.", gone: "Le capteur de la pièce était indisponible pendant ce cycle : la baisse et le retour ne sont pas connus.", never: "pas revenue à {v} °C",
      earlier: "Cycles précédents", col: ["Cycle", "Pièce", "Prévu", "Réel"], l_before: "Pièce avant l’eau chaude", l_expect: "Retour prévu", min: "min", h: "h" },
    it: { title: "Stanza durante e dopo l’acqua calda", before: "Prima del ciclo", low: "Minimo", lost: "Calo", expect: "Recupero previsto", real: "Recupero reale",
      at: "alle {t}", range: "di solito da {a} a {b}", open: "{a} o più; tornata dopo {k} cicli su {n}", learn: "dopo {n} cicli comparabili, ora {have}", after: "dopo il ciclo, alle {t}", total: "{d} dall’inizio dell’acqua calda",
      busy: "{d} finora", late: "{d} finora, più del previsto", wait: "inizia dopo il ciclo", none: "La stanza non si è raffreddata.", gone: "Il sensore della stanza non era disponibile durante questo ciclo: calo e recupero non sono noti.", never: "non tornata a {v} °C",
      earlier: "Cicli precedenti", col: ["Ciclo", "Stanza", "Previsto", "Reale"], l_before: "Stanza prima dell’acqua calda", l_expect: "Rientro previsto", min: "min", h: "h" },
    de: { title: "Raum während und nach Warmwasser", before: "Vor dem Lauf", low: "Tiefstwert", lost: "Temperaturverlust", expect: "Erwartete Erholung", real: "Tatsächliche Erholung",
      at: "um {t}", range: "meist {a} bis {b}", open: "{a} oder länger; nach {k} von {n} Läufen zurück", learn: "nach {n} vergleichbaren Läufen, jetzt {have}", after: "nach dem Lauf, um {t}", total: "{d} nach Beginn der Warmwasserbereitung",
      busy: "bisher {d}", late: "bisher {d}, länger als erwartet", wait: "beginnt nach dem Lauf", none: "Der Raum kühlte nicht ab.", gone: "Der Raumsensor war während dieses Laufs nicht verfügbar. Verlust und Erholung sind daher nicht bekannt.", never: "nicht zurück auf {v} °C",
      earlier: "Frühere Läufe", col: ["Lauf", "Raum", "Erwartet", "Tatsächlich"], l_before: "Raum vor Warmwasser", l_expect: "Erwartet zurück", min: "min", h: "Std." },
  };
  const fill = (s, v) => s.replace(/\{(\w+)\}/g, (_, k) => String(v[k]));
  const fin = (x) => typeof x === "number" && Number.isFinite(x);
  const tx = (m) => T[m.lang] || T.en;
  const span = (min, L) => min < 90 ? `${Math.round(min)} ${L.min}` : `${Math.floor(Math.round(min) / 60)} ${L.h} ${String(Math.round(min) % 60).padStart(2, "0")}`;

  /* rows with everything the drawing needs, oldest first */
  function rows(room) {
    return (Array.isArray(room && room.runs) ? room.runs : []).filter((r) => r && fin(r.start_ts) && fin(r.before_c)
      && fin(r.low_c) && fin(r.loss_k) && typeof r.status === "string").slice(-4);
  }
  const expectedAt = (r) => fin(r.expected_min) && fin(r.end_ts) ? r.end_ts + r.expected_min * 60 : null;

  /* in the comfort graph: the room before the run, the area lost below it,
     when it was expected back and when it really was */
  function overlay(m) {
    return ({ x, y, top, bottom, win }) => {
      let s = "";
      for (const r of rows(m.room)) {
        if (r.status === "no_drop" || r.status === "unknown") continue;
        const due = expectedAt(r);
        const from = Math.max(r.start_ts, win.from), stop = fin(r.recovered_ts) ? r.recovered_ts : Math.min(win.latest || win.to, (r.end_ts || win.to) + 43200);
        const to = Math.min(stop, win.to);
        if (to <= from) continue;
        const line = y(r.before_c, "l").toFixed(1);
        const pts = win.samples.filter((p) => p.t >= from && p.t <= to && fin(p.room));
        if (pts.length > 1) s += `<path data-room-lost="${r.start_ts}" d="M${x(pts[0].t).toFixed(1)},${line}`
          + pts.map((p) => `L${x(p.t).toFixed(1)},${y(Math.min(p.room, r.before_c), "l").toFixed(1)}`).join("") + `L${x(pts.at(-1).t).toFixed(1)},${line}Z" fill="${C.lost}" opacity=".32"/>`;
        s += `<line data-room-before="${r.start_ts}" x1="${x(from).toFixed(1)}" x2="${x(to).toFixed(1)}" y1="${line}" y2="${line}" stroke="${C.before}" stroke-width="2" stroke-dasharray="6 3"/>`;
        if (due !== null && due > win.from && due < win.to) s += `<line data-room-expected="${r.start_ts}" x1="${x(due).toFixed(1)}" x2="${x(due).toFixed(1)}" y1="${top}" y2="${bottom}" stroke="${C.expected}" stroke-width="1.6" stroke-dasharray="3 3"/>`;
        if (fin(r.recovered_ts) && r.recovered_ts > win.from && r.recovered_ts <= win.to) s += `<circle data-room-back="${r.start_ts}" cx="${x(r.recovered_ts).toFixed(1)}" cy="${line}" r="6" fill="${C.before}" stroke="var(--card-background-color,#fff)" stroke-width="1.5"/>`;
      }
      return s;
    };
  }

  const legend = (m) => rows(m.room).some((r) => r.status !== "no_drop" && r.status !== "unknown")
    ? [{ c: C.before, l: tx(m).l_before, s: "dash" }, { c: C.lost, l: tx(m).lost }, { c: C.expected, l: tx(m).l_expect, s: "dash" }] : [];

  function real(r, L, tm, now, f) {
    if (r.status === "running") return ["—", L.wait];
    if (r.status === "recovered") return [span(r.recovery_min, L), fill(L.after, { t: tm(r.recovered_ts * 1000) })];
    if (r.status === "not_recovered") return ["—", fill(L.never, { v: f.n1(r.before_c) })];
    const sofar = Math.max(0, (now - r.end_ts) / 60), late = fin(r.expected_to_min) && sofar > r.expected_to_min;
    return ["…", fill(late ? L.late : L.busy, { d: span(sofar, L) })];
  }

  /* under the graph: the latest run in tiles, the earlier ones in a table */
  function block(m, now, tm, f, tile, ui) {
    const all = rows(m.room), r = all.at(-1), esc = P.data.esc;
    if (!r) return "";
    const L = tx(m), needed = fin(m.room.needed_runs) ? m.room.needed_runs : 3;
    const day = new Intl.DateTimeFormat(m.lang, { weekday: "short", ...(m.liveTimeZone ? { timeZone: m.liveTimeZone } : {}) });
    const when = (q) => `${day.format(q.start_ts * 1000)} ${tm(q.start_ts * 1000)}${fin(q.end_ts) ? "–" + tm(q.end_ts * 1000) : ""}`;
    let s = `<section class="room-recovery" data-room-status="${esc(r.status)}"><div class="sect">${esc(L.title)} <span class="muted">${esc(when(r))}</span></div>`;
    if (r.status === "no_drop" || r.status === "unknown") s += `<div class="note">${esc(r.status === "unknown" ? L.gone : L.none)}</div>`;
    else {
      const [value, sub] = real(r, L, tm, now, f);
      s += `<div class="cells">` + tile(L.before, f.n1(r.before_c) + " °C")
        + tile(L.lost, "−" + f.n1(r.loss_k) + " K", `${L.low} ${f.n1(r.low_c)} °C ${fill(L.at, { t: tm(r.low_ts * 1000) })}`, C.lost)
        + tile(L.expect, fin(r.expected_min) ? span(r.expected_min, L) : "—", fin(r.expected_min)
          ? fill(fin(r.expected_to_min) ? L.range : L.open, { a: span(r.expected_from_min, L), b: span(r.expected_to_min, L), k: r.expected_runs_back, n: r.expected_runs }) : fill(L.learn, { n: needed, have: r.expected_runs || 0 }), C.expected)
        + tile(L.real, value, sub + (fin(r.total_min) ? " · " + fill(L.total, { d: span(r.total_min, L) }) : ""), r.status === "recovered" ? C.before : null) + `</div>`;
    }
    const old = all.slice(0, -1).reverse();
    if (old.length) s += `<details data-sec="room-runs"${ui && ui.open && ui.open["room-runs"] ? " open" : ""}><summary>${esc(L.earlier)}</summary><table class="room-runs"><tr>${L.col.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`
      + old.map((q) => `<tr><td>${esc(when(q))}</td><td>${q.status === "unknown" ? "—" : `${esc(f.n1(q.before_c))} → ${esc(f.n1(q.low_c))} °C`}</td><td>${esc(fin(q.expected_min) ? span(q.expected_min, L) : "—")}</td>`
        + `<td>${esc(q.status === "recovered" ? span(q.recovery_min, L) : "—")}</td></tr>`).join("") + `</table></details>`;
    return s + "</section>";
  }
  const STYLE = `.room-recovery{margin:8px 0 4px}.room-recovery summary{cursor:pointer;padding:8px 0;font-size:.86em;font-weight:600}
    .room-runs{width:100%;border-collapse:collapse;font-size:.82em}.room-runs th,.room-runs td{text-align:start;padding:5px 4px;border-top:1px solid var(--divider-color)}`;

  Object.assign(P, { recovery: { rows, overlay, legend, block, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
