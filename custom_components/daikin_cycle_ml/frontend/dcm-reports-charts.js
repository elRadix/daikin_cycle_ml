/*
 * Daikin Cycle ML — Reports card: charts (inline SVG, no library).
 * Part of custom:daikin-reports-card. One builder for every tab: bars on
 * the left axis, lines on the left or right axis (COP), an optional band
 * (coldest–warmest), gridlines with values, an average line, the shown
 * period highlighted and up to six labels under the chart. Pure functions:
 * tested under Node.
 */
(function () {
  "use strict";

  const P = (window.DaikinReportsCardParts = window.DaikinReportsCardParts || {});
  const COL = { bar: "#7FB8DA", hi: "#0097E0", cop: "#43A047", out: "#0097E0", lwt: "#FB8C00", ret: "#C2185B",
    band: "rgba(0,151,224,0.14)", run: "#8E24AA", buh: "#E53935", defrost: "#29B6F6" };

  const ok = (v) => v !== null && v !== undefined && isFinite(v);

  /* round axis: min / max widened to a "nice" step, three gridlines */
  function axis(vals, zero) {
    const v = vals.filter(ok);
    if (!v.length) return null;
    let lo = Math.min(...v), hi = Math.max(...v);
    if (zero) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    if (hi === lo) { hi += 1; lo = zero || lo >= 0 ? Math.max(0, lo - 1) : lo - 1; }
    const raw = (hi - lo) / 2, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((x) => x * mag).find((x) => x >= raw) || raw;
    const nonneg = v.every((x) => x >= 0);
    lo = zero && lo >= 0 ? 0 : Math.floor(lo / step) * step;
    if (nonneg && lo < 0) lo = 0;            /* minutes, COP, kWh never below 0 */
    hi = lo + step * Math.max(2, Math.ceil((hi - lo) / step));
    return { lo, hi, step };
  }

  /* decimals that show the axis step: 0.5 steps need one, 0.25 two */
  function stepDec(a, dec) {
    const exp = Math.floor(Math.log10(a.step));
    const normal = a.step / Math.pow(10, exp);
    // The nice step can be fractional even above one (2.5), or below 0.01.
    const places = -exp + (Math.abs(normal - 2.5) < 1e-8 ? 1 : 0);
    return Math.max(dec, Math.min(20, places));
  }

  function runs(n, measured, adjacent) {
    const out = [];
    let run = [];
    for (let i = 0; i < n; i++) {
      const present = measured(i);
      if (run.length && (!present || !adjacent(i))) {
        out.push(run);
        run = [];
      }
      if (present) run.push(i);
    }
    if (run.length) out.push(run);
    return out;
  }

  /* opts: { title, labels, bars: {values, name, color, dec}, lines: [{values,
     name, color, dec, right, dash}], band: {lo, hi, name}, hi: index, avg,
     f: number formatter, unitL, unitR, hourlyTs: optional epoch seconds,
     civilDates: optional ISO dates for daily spacing independent of DST } */
  function chart(opts) {
    const E = P.model.esc, f = opts.f, labels = opts.labels || [];
    const n = labels.length;
    if (!n) return "";
    const lines = opts.lines || [];
    const left = [].concat(opts.bars ? opts.bars.values : [], ...lines.filter((l) => !l.right).map((l) => l.values),
      opts.band ? [].concat(opts.band.lo, opts.band.hi) : []);
    const right = [].concat(...lines.filter((l) => l.right).map((l) => l.values));
    const aL = axis(left, !!opts.bars), aR = axis(right, false);
    if (!aL && !aR) return "";
    const W = 340, H = 158, pl = 30, pr = aR ? 30 : 8, pt = 16, pb = 20;
    const decR = Math.max(0, ...lines.filter((l) => l.right).map((l) => (l.dec === undefined ? 1 : Math.min(1, l.dec))));
    const daily = Array.isArray(opts.civilDates);
    const stepSecs = daily ? 86400 : 3600;
    const times = daily ? opts.civilDates.map((date) =>
      typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date) ? Date.parse(date + "T00:00:00Z") / 1000 : NaN)
      : opts.hourlyTs;
    const timed = Array.isArray(times) && times.length === n
      && times.every((ts, i) => Number.isFinite(ts) && (!i || ts > times[i - 1])) ? times : null;
    const slot = (i) => timed ? (timed[i] - timed[0]) / stepSecs : i;
    const adjacent = (i) => !timed || timed[i] - timed[i - 1] <= stepSecs;
    const iw = W - pl - pr, ih = H - pt - pb, bw = iw / (slot(n - 1) + 1);
    const x = (i) => pl + bw * (slot(i) + 0.5);
    const yOf = (a, v) => pt + ih - ((v - a.lo) / (a.hi - a.lo)) * ih;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${E(opts.title)}" class="chart">`;
    /* gridlines + left / right values */
    const grid = aL || aR;
    for (let k = 0; k <= Math.round((grid.hi - grid.lo) / grid.step); k++) {
      const v = grid.lo + k * grid.step, y = yOf(grid, v);
      s += `<line x1="${pl}" x2="${W - pr}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" class="gl"/>`;
      if (aL) s += `<text x="${pl - 4}" y="${(y + 3).toFixed(1)}" text-anchor="end" class="ax">${E(f(v, stepDec(aL, opts.decL === undefined ? 0 : opts.decL)))}</text>`;
      if (aR) {
        const vr = aR.lo + ((v - grid.lo) / (grid.hi - grid.lo)) * (aR.hi - aR.lo);
        s += `<text x="${W - pr + 4}" y="${(y + 3).toFixed(1)}" class="ax r">${E(f(vr, stepDec(aR, decR)))}</text>`;
      }
    }
    /* units above the plot, clear of the top gridline value */
    if (opts.unitL) s += `<text x="${pl - 4}" y="8" text-anchor="end" class="ax u">${E(opts.unitL)}</text>`;
    if (aR && opts.unitR) s += `<text x="${W - pr + 4}" y="8" class="ax u r">${E(opts.unitR)}</text>`;
    /* band (coldest – warmest) */
    if (opts.band && aL) {
      const { lo, hi, name } = opts.band;
      for (const run of runs(n, (i) => ok(lo[i]) && ok(hi[i]), adjacent)) {
        if (run.length === 1) {
          const i = run[0], xx = x(i).toFixed(1);
          s += `<line class="band-point" x1="${xx}" x2="${xx}" y1="${yOf(aL, lo[i]).toFixed(1)}" y2="${yOf(aL, hi[i]).toFixed(1)}"`
            + ` stroke="${COL.out}" stroke-opacity=".55" stroke-width="3" stroke-linecap="round"><title>${E(labels[i])} · ${E(name)}: ${E(f(lo[i], 1))}–${E(f(hi[i], 1))}</title></line>`;
        } else {
          const point = (i, v) => x(i).toFixed(1) + " " + yOf(aL, v).toFixed(1);
          const top = run.map((i) => point(i, hi[i]));
          const bot = [...run].reverse().map((i) => point(i, lo[i]));
          s += `<path d="M${top.concat(bot).join(" L")} Z" fill="${COL.band}"><title>${E(name)}</title></path>`;
        }
      }
    }
    /* bars */
    if (opts.bars && aL) {
      const b = opts.bars, base = yOf(aL, Math.max(aL.lo, 0));
      b.values.forEach((v, i) => {
        if (!ok(v)) return;
        const y = yOf(aL, v), cls = i === opts.hi ? ' class="hi"' : "";
        s += `<rect x="${(x(i) - bw * 0.36).toFixed(1)}" y="${Math.min(y, base).toFixed(1)}" width="${(bw * 0.72).toFixed(1)}" height="${Math.max(1, Math.abs(base - y)).toFixed(1)}" rx="2" fill="${b.color || COL.bar}"${cls}>`
          + `<title>${E(labels[i])}: ${E(f(v, b.dec || 0))}${b.unit ? " " + E(b.unit) : ""}</title></rect>`;
      });
      const vals = b.values.filter(ok);
      if (opts.avg && vals.length > 1) {
        const avg = vals.reduce((p, c) => p + c, 0) / vals.length, y = yOf(aL, avg);
        s += `<line x1="${pl}" x2="${W - pr}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" class="avg"><title>${E(opts.avgLabel || "")} ${E(f(avg, b.dec || 0))}</title></line>`
          + `<text x="${pl + 3}" y="${(y - 3).toFixed(1)}" class="ax avgt">${E(opts.avgLabel || "")} ${E(f(avg, b.dec || 0))}</text>`;
      }
    }
    /* lines (left or right axis) */
    for (const l of lines) {
      const a = l.right ? aR : aL;
      if (!a) continue;
      const paths = runs(n, (i) => ok(l.values[i]), adjacent).filter((run) => run.length > 1)
        .map((run) => "M" + run.map((i) => x(i).toFixed(1) + " " + yOf(a, l.values[i]).toFixed(1)).join(" L"));
      if (paths.length) s += `<path d="${paths.join(" ")}" fill="none" stroke="${l.color}" stroke-width="2"${l.dash ? ' stroke-dasharray="4 3"' : ""} stroke-linejoin="round"/>`;
      l.values.forEach((v, i) => {
        if (!ok(v)) return;
        s += `<circle cx="${x(i).toFixed(1)}" cy="${yOf(a, v).toFixed(1)}" r="${i === opts.hi ? 3.6 : 2.4}" fill="${l.color}">`
          + `<title>${E(labels[i])} · ${E(l.name)}: ${E(f(v, l.dec === undefined ? 1 : l.dec))}</title></circle>`;
      });
    }
    /* up to six labels under the chart, first and last always */
    const every = Math.max(1, Math.ceil(n / 6));
    labels.forEach((t, i) => {
      if (i % every && i !== n - 1) return;
      if (i !== n - 1 && n - 1 - i < every) return;   /* no crowding next to the last */
      s += `<text x="${x(i).toFixed(1)}" y="${H - 6}" text-anchor="middle" class="ax${i === opts.hi ? " hl" : ""}">${E(t)}</text>`;
    });
    s += `</svg>`;
    const lg = [].concat(opts.bars ? [[opts.bars.color || COL.bar, opts.bars.name, "box"]] : [],
      opts.band ? [[COL.band, opts.band.name, "box"]] : [],
      lines.filter((l) => l.values.some(ok))       /* no legend for a line without data */
        .map((l) => [l.color, l.name + (l.right && opts.unitR && !l.name.includes(opts.unitR) ? " (" + opts.unitR + ")" : ""), l.dash ? "dash" : "line"]));
    return s + `<div class="lg">${lg.map(([c, t, k]) => `<span><i class="${k}" style="${k === "box" ? "background:" + c : "border-top-color:" + c}"></i>${E(t)}</span>`).join("")}</div>`;
  }

  /* labels of the days of a period: weekday in a week, day number in a month */
  function dayLabel(day, type, lang) {
    const [y, m, d] = String(day).split("-").map(Number);
    if (!y || !m || !d) return String(day);
    const dt = new Date(Date.UTC(y, m - 1, d, 12));
    try {
      if (type === "week") return new Intl.DateTimeFormat(lang, { weekday: "short", timeZone: "UTC" }).format(dt);
      if (type === "month") return String(d);
      return new Intl.DateTimeFormat(lang, { day: "numeric", month: "short", timeZone: "UTC" }).format(dt);
    } catch (e) { return String(day).slice(5); }
  }

  P.charts = { chart, axis, dayLabel, COL };
  if (window.__dcmReportsBoot) window.__dcmReportsBoot();
})();
