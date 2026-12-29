/*
 * Daikin Cycle ML — Efficiency card: SVG charts.
 * Part of custom:daikin-efficiency-card (see daikin-efficiency-card.js).
 * Pure string builders: tested under Node, no DOM.
 */
(function () {
  "use strict";

  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  /* #466: charts are drawn at the card's own width (setWidth), so text and
     lines keep their size on a wide desktop card instead of being scaled up
     from a 360-unit drawing. 360 under Node and before the first layout. */
  let W = 360;
  function setWidth(px) {
    const w = Math.round(Number(px));
    W = isFinite(w) && w > 0 ? Math.max(300, Math.min(1400, w)) : 360;
    return W;
  }
  const C = {
    lwt: "#E53935", ret: "#FB8C00", target: "#8E24AA", rps: "#1E88E5", power: "#43A047",
    flow: "#0097A7", dt: "#F4511E", room: "#E53935", roomSp: "#8E24AA", out: "#1E88E5",
    /* The solid liquid trace must stay readable over tinted event bands. */
    liquid: "var(--primary-text-color, #6D4C41)", cop: "#2E7D32", defrost: "#42A5F5", dhw: "#29B6F6", buh: "#FB8C00",
    good: "#43A047", watch: "#FB8C00", bad: "#E53935", info: "#1E88E5",
  };

  const esc = (s) => P.data.esc(s);
  const fin = (x) => x !== null && x !== undefined && isFinite(x);

  function niceRange(vals, padMin, step) {
    const v = vals.filter(fin);
    if (!v.length) return null;
    let lo = Math.min(...v), hi = Math.max(...v);
    if (hi - lo < padMin) { const c = (lo + hi) / 2; lo = c - padMin / 2; hi = c + padMin / 2; }
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    return { lo, hi };
  }

  function timeTicks(from, to, fmtTime) {
    const span = to - from, step = span <= 2400 ? 600 : span <= 3600 ? 900 : span <= 12000 ? 1800 : span <= 43200 ? span / 6 : 6 * 3600;
    const out = [];
    for (let t = Math.ceil(from / step) * step; t <= to; t += step) out.push({ t, label: fmtTime(t * 1000) });
    return out;
  }

  /* line chart over time: series [{get, color, axis, dash, label}] */
  /* colour of a measured heating-curve point by its COP (legend: curveLegend) */
  const PT = { hi: "#2E7D32", mid: "#9CCC65", lo: "#FFB300", none: "var(--secondary-text-color, #8a8a8a)" };
  const RING = "#5C6BC0";      /* last 48 h: hourly heating points (rings) */
  const ptColor = (cop) => (!fin(cop) ? PT.none : cop >= 5 ? PT.hi : cop >= 3.5 ? PT.mid : PT.lo);

  /* #1590: the highest and lowest measured value of the main line */
  function peaks(samples, se, fmt, x, y, [left, right, top, bottom]) {
    const pts = samples.filter((p) => fin(se.get(p)));
    if (pts.length < 3) return "";
    const best = (sign) => pts.reduce((a, p) => (sign * se.get(p) > sign * se.get(a) ? p : a));
    const hi = best(1), lo = best(-1);
    if (fmt(se.get(hi)) === fmt(se.get(lo))) return "";
    return [[hi, "max", -6], [lo, "min", 12]].map(([p, name, dy]) => {
      const cx = x(p.t), cy = y(se.get(p), se.axis), ty = Math.max(top + 8, Math.min(bottom - 3, cy + dy));
      const anc = cx > right - 34 ? "end" : cx < left + 34 ? "start" : "middle";
      return `<g data-peak="${name}" pointer-events="none"><circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3" fill="var(--card-background-color, #fff)" stroke="${se.color}" stroke-width="2"/>`
        + `<text x="${cx.toFixed(1)}" y="${ty.toFixed(1)}" class="peak" text-anchor="${anc}">${name} ${esc(fmt(se.get(p)))}</text></g>`;
    }).join("");
  }

  function lineChart(win0, opts0, fmtTime) {
    /* #1590: a line switched off in the legend takes its own bands along */
    const on = (o) => !o.key || !(opts0.off || {})[opts0.live + ":" + o.key];
    const opts = { ...opts0, series: opts0.series.filter(on), refs: (opts0.refs || []).filter(on), refBands: (opts0.refBands || []).filter(on) };
    /* #466: a little taller on wide cards; units above the axes; when the
       history starts inside the window, the time axis starts there too */
    const units = !!((opts.yL && opts.yL.unit) || (opts.yR && opts.yR.unit));
    const h = Math.round((opts.height || 150) * Math.min(1.6, Math.max(1, W / 360)));
    const top = units ? 18 : 10, bottom = h - 18, left = 30, right = W - (opts.yR ? 30 : 6);
    const first = win0.samples.length ? win0.samples[0].t : null;
    const win = !opts.live && first !== null && first - win0.from > 0.05 * (win0.to - win0.from) && first < win0.to - 60
      ? Object.assign({}, win0, { from: first }) : win0;
    const x = (t) => left + ((t - win.from) / Math.max(1, win.to - win.from)) * (right - left);
    const ranges = {};
    for (const ax of ["l", "r"]) {
      const cfg = ax === "l" ? opts.yL : opts.yR;
      if (!cfg) continue;
      const vals = [];
      for (const se of opts.series) if ((se.axis || "l") === ax) for (const s of win.samples) vals.push(se.get(s));
      for (const r of opts.refs || []) if ((r.axis || "l") === ax) vals.push(r.y);
      const st = cfg.step || 1, nr = niceRange(vals, cfg.pad || 2, st);
      if (opts.live && !cfg.fixed && !nr && ax === "r") continue;      /* its line is off: no scale */
      let r = cfg.fixed || (nr ? { lo: nr.lo - st, hi: nr.hi + st } : { lo: 0, hi: 1 });
      if (!cfg.fixed && nr) {
        /* one step of margin so lines and the ±1 K band never touch the frame,
           never below 0 for positive data, 4 equal whole-step intervals */
        if (Math.min(...vals.filter(fin)) >= 0) r.lo = Math.max(0, r.lo);
        while (Math.round((r.hi - r.lo) / st) % 4) r.hi += st;
      }
      ranges[ax] = r;
    }
    const y = (v, ax) => { const r = ranges[ax || "l"]; return bottom - ((v - r.lo) / Math.max(1e-9, r.hi - r.lo)) * (bottom - top); };
    let s = "";
    /* mode bands */
    for (const b of opts.bands || []) {
      for (const sp of (win.spans[b.role] || [])) {
        const x0 = x(sp.from), x1 = Math.max(x0 + 1.5, x(sp.to));
        s += `<rect x="${x0.toFixed(1)}" y="${top}" width="${(x1 - x0).toFixed(1)}" height="${bottom - top}" fill="${b.color}" opacity="0.2" data-band="${b.role}"/>`;
      }
    }
    /* grid + ticks */
    const rl = ranges.l;
    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
      const v = rl.lo + ((rl.hi - rl.lo) * i) / ticks, yy = y(v, "l");
      s += `<line x1="${left}" x2="${right}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" class="grid"/>`
        + `<text x="${left - 3}" y="${(yy + 3).toFixed(1)}" class="tick" text-anchor="end">${esc(opts.yL.fmt ? opts.yL.fmt(v) : Math.round(v))}</text>`;
      if (ranges.r) {
        const vr = ranges.r.lo + ((ranges.r.hi - ranges.r.lo) * i) / ticks;
        s += `<text x="${right + 3}" y="${(yy + 3).toFixed(1)}" class="tick" text-anchor="start">${esc(opts.yR.fmt ? opts.yR.fmt(vr) : Math.round(vr))}</text>`;
      }
    }
    if (opts.yL && opts.yL.unit) s += `<text x="${left - 3}" y="9" class="tick unit" text-anchor="end">${esc(opts.yL.unit)}</text>`;
    if (opts.yR && opts.yR.unit) s += `<text x="${right + 3}" y="9" class="tick unit" text-anchor="start">${esc(opts.yR.unit)}</text>`;
    for (const tk of timeTicks(win.from, win.to, fmtTime)) {
      const xx = x(tk.t), anc = xx > right - 18 ? "end" : xx < left + 18 ? "start" : "middle";
      s += `<text x="${xx.toFixed(1)}" y="${h - 5}" class="tick" text-anchor="${anc}">${esc(tk.label)}</text>`;
    }
    const live = opts.live && P.liveWindow, shown = live ? P.liveWindow.drawn(win.samples) : win.samples;
    /* the last reading still holds: draw it up to now, like the recorder does */
    const last = live && win.holds && win.samples.at(-1) === shown.at(-1) ? shown.at(-1) : null;
    const held = last && win.to > last.t && win.to - last.t <= P.liveWindow.maxBridge ? last : null;
    /* reference band (±k around a line) and reference lines */
    for (const r of opts.refBands || []) {
      shown.forEach((p, i) => {
        const v = r.get(p);
        if (!fin(v)) return;
        const next = shown[i + 1];
        if (live && p !== held && (!next || next.t - p.t > P.liveWindow.maxBridge || !fin(r.get(next)))) return;
        const x0 = x(p.t), x1 = x(next ? next.t : win.to);
        if (x1 <= x0) return;
        s += `<rect x="${x0.toFixed(1)}" y="${y(v + r.k, r.axis).toFixed(1)}" width="${(x1 - x0).toFixed(1)}" height="${(y(v - r.k, r.axis) - y(v + r.k, r.axis)).toFixed(1)}" fill="${r.color}" opacity="0.12"/>`;
      });
    }
    for (const r of opts.refs || []) {
      if (!fin(r.y)) continue;
      const yy = y(r.y, r.axis);
      if (yy < top - 0.5 || yy > bottom + 0.5) continue;
      s += `<line x1="${left}" x2="${right}" y1="${yy.toFixed(1)}" y2="${yy.toFixed(1)}" stroke="${r.color}" stroke-width="1.2" stroke-dasharray="5 3"/>`
        + (r.label ? `<text x="${right - 2}" y="${(yy - 3).toFixed(1)}" class="rl" text-anchor="end" fill="${r.color}">${esc(r.label)}</text>` : "");
    }
    if (opts.overlay) s += opts.overlay({ x, y, top, bottom, win });   /* #1570 */
    /* series: a value holds until the next sample (step line); the
       line breaks where the value is unknown */
    for (const se of opts.series) {
      if (live) {
        const main = se === opts.series.at(-1), fade = `fade-${esc(opts.live)}`;
        if (main) s += `<defs><linearGradient id="${fade}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${se.color}" stop-opacity=".2"/><stop offset="1" stop-color="${se.color}" stop-opacity="0"/></linearGradient></defs>`;
        for (const run of P.liveWindow.segments(shown, se.get, P.liveWindow.maxBridge)) {
          const xy = ([t, v]) => [x(t), y(v, se.axis)];
          if (run.length === 1 && run[0] !== held) {
            const [cx, cy] = xy([run[0].t, se.get(run[0])]);
            s += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="2.5" fill="${se.color}"/>`;
            continue;
          }
          /* a target is a setting: drawn as it was, not averaged */
          const pts = (se.dash ? run.map(p => [p.t, se.get(p)]) : P.liveWindow.smooth(run, se.get, win.to - win.from))
            .concat(run.at(-1) === held ? [[win.to, se.get(held)]] : []).map(xy);
          const d = se.dash ? "M" + pts.map(p => p.map(n => n.toFixed(1)).join(",")).join("L") : P.liveWindow.curve(pts);
          if (main) s += `<path d="${d}L${pts.at(-1)[0].toFixed(1)},${bottom}L${pts[0][0].toFixed(1)},${bottom}Z" fill="url(#${fade})"/>`;
          s += `<path class="ln" d="${d}" fill="none" stroke="${se.color}" stroke-width="${main ? 3 : se.dash ? 2 : 2.5}"${se.dash ? ` stroke-dasharray="${se.dash}"` : ""} stroke-linejoin="round" stroke-linecap="${se.dash ? "butt" : "round"}"/>`;
        }
        if (main && opts.peak) s += peaks(shown, se, opts.peak, x, y, [left, right, top, bottom]);
        continue;
      }
      let seg = [];
      const flush = () => {
        if (seg.length > 1) s += `<polyline points="${seg.join(" ")}" fill="none" stroke="${se.color}" stroke-width="${se.width || 2}"${se.dash ? ` stroke-dasharray="${se.dash}"` : ""} stroke-linejoin="round"/>`;
        seg = [];
      };
      win.samples.forEach((p, i) => {
        const v = se.get(p);
        if (!fin(v)) { flush(); return; }
        const end = i + 1 < win.samples.length ? win.samples[i + 1].t : win.to;
        const yy = y(v, se.axis).toFixed(1);
        seg.push(`${x(p.t).toFixed(1)},${yy}`, `${x(end).toFixed(1)},${yy}`);
      });
      flush();
    }
    /* start / stop markers */
    for (const sp of (opts.markers && win.spans[opts.markers]) || []) {
      if ((!opts.live || sp.startKnown) && sp.from > win.from) s += `<path d="M${x(sp.from).toFixed(1)} ${bottom} l-3.5 6 h7z" fill="${C.good}"><title>start</title></path>`;
      if ((!opts.live || sp.endKnown) && sp.to < win.to) s += `<path d="M${x(sp.to).toFixed(1)} ${bottom} l-3.5 6 h7z" fill="${C.bad}"><title>stop</title></path>`;
    }
    const present = opts.live
      ? win.samples.some(p => P.liveWindow ? P.liveWindow.isSelectable(opts.live, p) : opts.series.some(se => fin(se.get(p))))
      : win.samples.length > 0;
    if (!present) s += `<text x="${(left + right) / 2}" y="${(top + bottom) / 2}" class="empty" text-anchor="middle">${esc(opts.empty || "")}</text>`;
    if (opts.live) {
      if (Number.isFinite(win.selected) && win.selected >= win.from && win.selected <= win.to) {
        const xx = x(win.selected).toFixed(1);
        s += `<line class="live-cursor" x1="${xx}" x2="${xx}" y1="${top}" y2="${bottom}" aria-hidden="true"/>`;
        const picked = win.samples.find(p => p.t === win.selected);
        if (picked) for (const se of opts.series) {
          const v = se.get(picked);
          if (fin(v)) s += `<circle cx="${xx}" cy="${y(v, se.axis).toFixed(1)}" r="3.5" fill="${se.color}" aria-hidden="true"/>`;
        }
      }
      const selection = present
        ? ` data-act="live-sample" tabindex="0" role="button" aria-label="${esc(opts.title + ": " + opts.pick)}" aria-keyshortcuts="ArrowLeft ArrowRight Enter Space"`
        : ' aria-hidden="true"';
      s += `<rect class="${present ? "live-hit" : "live-pan"}" x="${left}" y="${top}" width="${right-left}" height="${bottom-top}" fill="transparent" data-live-plot="${opts.live}" data-live-from="${win.from}" data-live-to="${win.to}"`
        + selection + "/>";
    }
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="${opts.live ? "group" : "img"}" aria-label="${esc(opts.title || "")}">${s}</svg>`;
  }

  /* heating curve: outdoor (x) vs LWT (y) */
  const INK = "var(--primary-text-color, #212121)";
  /* the best-fit line in words, and how far 4 of 5 measured days lie from it (null under 5 days) */
  function fitLine(Cv) {
    const F = Cv.fit;
    if (!F || !fin(F.a) || !fin(F.b)) return null;
    const off = (((Cv.two || {}).points) || []).filter((d) => fin(d.t_out) && fin(d.lwt)).map((d) => Math.abs(d.lwt - F.a - F.b * d.t_out)).sort((p, q) => p - q);
    return { lo: F.lo, hi: F.hi, atLo: F.a + F.b * F.lo, atHi: F.a + F.b * F.hi, near: off.length < 5 ? null : off[Math.ceil(off.length * 0.8) - 1] };
  }

  function curveChart(m, sel, t, f, pop) {
    const dotKey = (key, label) => `tabindex="0" role="button" aria-pressed="${sel === key}" aria-label="${esc(label)}"`;
    const at = {};      /* centre of every tappable dot, for the pop-up */
    const S = m.specs, Cv = m.curve, L = m.live;
    const h = W < 520 ? 284 : 324, top = 22, bottom = h - 26, left = 30, right = W - 6;
    const xLo = -15, xHi = 20, two = Cv.two || {}, K = P.curve2;
    /* #1572: the water axis fits what is drawn; limits far above it are named, not drawn */
    const seen = Cv.pts.map((p) => p.y).concat(Cv.recent.map((p) => P.data.num(p.lwt_mean)), (two.points || []).map((d) => d.lwt), [L.lwt]).filter((v) => fin(v) && v > 5 && v < 90);
    const yLo = Math.floor(((seen.length ? Math.min(...seen) : 25) - 2) / 5) * 5, yHi = Math.max(yLo + 10, Math.ceil(((seen.length ? Math.max(...seen) : 40) + 1) / 5) * 5);
    const x = (o) => left + ((o - xLo) / (xHi - xLo)) * (right - left);
    const y = (v) => bottom - ((v - yLo) / (yHi - yLo)) * (bottom - top);
    const clampX = (o) => Math.max(xLo, Math.min(xHi, o));
    let s = `<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="${C.defrost}" stroke-width="2" opacity="0.35"/></pattern></defs>`;
    if (S.defrostBelow !== null) {
      s += `<rect x="${left}" y="${top}" width="${(x(clampX(S.defrostBelow)) - left).toFixed(1)}" height="${bottom - top}" fill="url(#hatch)"/>`
        + `<text x="${left + 4}" y="${top + 10}" class="rl" fill="${C.defrost}">${esc(t.defrost_zone)} &lt; ${esc(S.defrostBelow)}°</text>`;
    }
    if (S.offAbove !== null && S.offAbove < xHi) {
      s += `<rect x="${x(S.offAbove).toFixed(1)}" y="${top}" width="${(right - x(S.offAbove)).toFixed(1)}" height="${bottom - top}" fill="var(--secondary-text-color)" opacity="0.08"/>`;
    }
    for (let v = yLo; v <= yHi; v += yHi - yLo > 30 ? 10 : 5) {
      s += `<line x1="${left}" x2="${right}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="grid"/><text x="${left - 3}" y="${(y(v) + 3).toFixed(1)}" class="tick" text-anchor="end">${v}°</text>`;
    }
    for (let o = -15; o <= 20; o += 5) s += `<text x="${x(o).toFixed(1)}" y="${bottom + 11}" class="tick" text-anchor="middle">${o}</text>`;
    s += `<text x="${(left + right) / 2}" y="${h - 3}" class="tick" text-anchor="middle">${esc(t.outdoor_axis)}</text>`;
    const lim = [[S.lwtMax, C.bad, t.lim_max], [S.buhAbove, C.buh, t.lim_buh], [S.lwtMin, C.out, t.lim_min]];
    for (const [v, col, lab] of lim) {
      if (!fin(v) || v < yLo || v > yHi) continue;
      s += `<line x1="${left}" x2="${right}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="${col}" stroke-width="1.2" stroke-dasharray="5 3"/>`
        + `<text x="${right - 2}" y="${(y(v) - 3).toFixed(1)}" class="rl" text-anchor="end" fill="${col}">${esc(lab)} ${esc(v)}°</text>`;
    }
    const far = lim.filter(([v]) => fin(v) && (v < yLo || v > yHi)).map(([v, , lab]) => `${lab} ${v}°`);
    if (far.length) s += `<text x="${right - 2}" y="${top - 10}" class="tick" text-anchor="end">${esc(K.T[m.lang in K.T ? m.lang : "en"].off + ": " + far.join(" · "))}</text>`;
    /* recent hourly points (48 h, heating) */
    /* every dot has a pop-up: a wider invisible ring makes the small grey
       ones easy to tap; the explanation is drawn under the chart */
    Cv.recent.forEach((p, i) => {
      const o = P.data.num(p.outdoor_mean), l = P.data.num(p.lwt_mean);
      if (o === null || l === null) return;
      /* hollow rings (one per hour of heating), newest darkest: never
         mistaken for the filled band averages or a band without COP */
      const cx = x(clampX(o)).toFixed(1), cy = y(l).toFixed(1), key = P.data.recentKey(p, i), on = sel === key;
      at[key] = [+cx, +cy];
      const age = Cv.recent.length > 1 ? i / (Cv.recent.length - 1) : 1;
      s += `<circle cx="${cx}" cy="${cy}" r="${on ? 5 : 3.5}" fill="none" stroke="${on ? "#AD1457" : RING}" stroke-width="${on ? 2.5 : 1.5}" opacity="${on ? 1 : (0.3 + 0.7 * age).toFixed(2)}"/>`
        + `<circle cx="${cx}" cy="${cy}" r="7" fill="transparent" data-act="bucket" data-key="${key}" class="pt" ${dotKey(key, t.pt_hour_title + " · " + f.n1(o) + "° → " + f.n1(l) + "°")}><title>${esc(f.n1(o))}° → ${esc(f.n1(l))}°</title></circle>`;
    });
    /* #660: daily points (squares). The curves are in the controller's graph below (curve2, #1572) */
    for (const d of two.points || []) if (fin(d.t_out) && fin(d.lwt)) s += `<rect x="${(x(clampX(d.t_out)) - 2.5).toFixed(1)}" y="${(y(d.lwt) - 2.5).toFixed(1)}" width="5" height="5" fill="${C2[d.room] || C2.ok}" opacity="0.7" data-room="${esc(d.room || "")}"><title>${esc(d.day)}: ${esc(Number(d.t_out).toFixed(1))}° → ${esc(Number(d.lwt).toFixed(1))}°</title></rect>`;
    /* the line through all points: shaded band behind the dots, the line itself on top of them */
    const line = fitLine(Cv), clip = (v) => Math.max(yLo, Math.min(yHi, v));
    let trend = "";
    if (line) {
      const { a, b, lo, hi } = Cv.fit, X = (o) => x(clampX(o)).toFixed(1), Y = (o, d) => y(clip(a + b * clampX(o) + d)).toFixed(1);
      if (line.near !== null) s += `<polygon data-curve-band points="${X(lo)},${Y(lo, line.near)} ${X(hi)},${Y(hi, line.near)} ${X(hi)},${Y(hi, -line.near)} ${X(lo)},${Y(lo, -line.near)}" fill="${INK}" opacity="0.1"/>`;
      const part = (from, to, extrapolated) => {
        if (from >= to) return "";
        const at4 = `x1="${X(from)}" y1="${Y(from, 0)}" x2="${X(to)}" y2="${Y(to, 0)}" stroke-linecap="round"`;
        return `<line ${at4} stroke="var(--card-background-color, #fff)" stroke-width="${extrapolated ? 4 : 6}" opacity="0.85"/>`
          + `<line data-curve-fit="${extrapolated ? "extrapolated" : "supported"}" ${at4} stroke="${INK}"`
          + (extrapolated ? ` stroke-width="2" stroke-dasharray="1 6"><title>${esc(t.fit_extrap)}</title></line>` : ` stroke-width="3"/>`);
      };
      trend = `<g pointer-events="none">${part(xLo, clampX(lo), true)}${part(clampX(hi), xHi, true)}${part(clampX(lo), clampX(hi), false)}</g>`;
    }
    Cv.pts.forEach((p) => {
      const on = sel === p.key;
      const col = ptColor(p.cop);
      at[p.key] = [x(clampX(p.x)), y(p.y)];
      s += `<circle cx="${x(clampX(p.x)).toFixed(1)}" cy="${y(p.y).toFixed(1)}" r="${on ? 8 : 6}" fill="${col}" stroke="${on ? "#AD1457" : "var(--card-background-color, #fff)"}" stroke-width="2" data-act="bucket" data-key="${esc(p.key)}" class="pt" ${dotKey(p.key, t.bucket_detail + " " + p.key + "°")}><title>${esc(p.key)}°: ${esc(f.n1(p.y))}° · COP ${esc(f.n2(p.cop))} · n ${esc(p.n)}</title></circle>`;
    });
    s += trend;
    if (fin(L.out) && fin(L.lwt)) {
      const lx = x(clampX(L.out)), ly = y(L.lwt);
      const flip = lx > right - 110;
      at.now = [lx, ly];
      s += `<circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="${sel === "now" ? 8 : 6}" fill="${C.out}" stroke="${sel === "now" ? "#AD1457" : "#fff"}" stroke-width="2" data-act="bucket" data-key="now" class="pt" ${dotKey("now", t.now + " · " + f.n1(m.live.lwt) + "°")}/>`
        + (sel === "now" && pop ? "" : `<line x1="${lx.toFixed(1)}" x2="${lx.toFixed(1)}" y1="${(ly + 7).toFixed(1)}" y2="${bottom}" stroke="${C.out}" stroke-width="1" stroke-dasharray="2 3"/>`
        + `<rect x="${(flip ? lx - 104 : lx + 8).toFixed(1)}" y="${bottom - 32}" width="96" height="26" rx="5" class="callout"/>`
        + `<text x="${(flip ? lx - 98 : lx + 14).toFixed(1)}" y="${bottom - 21}" class="ct">${esc(t.now)} · ${esc(f.n1(L.out))}° ${esc(t.out_short)}</text>`
        + `<text x="${(flip ? lx - 98 : lx + 14).toFixed(1)}" y="${bottom - 10}" class="ct b">${esc(f.n1(L.lwt))}° · ${esc(f.n2(L.kw))} kW</text>`);
    }
    const svg = `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img" aria-label="${esc(t.curve_title)}">${s}</svg>`;
    const p = pop && at[sel];
    if (!p) return svg;
    /* the pop-up sits in the chart next to its dot, on the side with room */
    const lx = (p[0] / W) * 100, ty = (p[1] / h) * 100;
    const pos = (W < 520 ? "left:4%;right:4%" : lx > 50 ? `right:${(100 - lx + 2).toFixed(1)}%` : `left:${(lx + 2).toFixed(1)}%`)
      + (ty > 45 ? `;bottom:${(100 - ty + 4).toFixed(1)}%` : `;top:${(ty + 4).toFixed(1)}%`);
    return `<div class="cwrap">${svg}<div class="pop" style="${pos};cursor:default" data-key="${esc(sel)}" role="region" aria-label="${esc(t.curve_title)}">`
      + `${pop}<button type="button" class="px go" data-act="bucket" data-key="${esc(sel)}" aria-label="${esc(t.pt_close_button)}">✕</button></div></div>`;
  }

  const C2 = { adv: "#00897B", cur: "#AB47BC", cool: "#1E88E5", ok: "#7CB342", warm: "#E53935" };   /* #660: curves + room colour of a day */

  /* 24 h strip with backup-heater and defrost spans */
  function strip24(win, t, fmtTime) {
    const h = 40, left = 30, right = W - 6;
    const x = (tt) => left + ((tt - win.from) / Math.max(1, win.to - win.from)) * (right - left);
    let s = "";
    const rows = [["buh_active", C.buh, t.buh_short, 6], ["defrost_active", C.defrost, t.def_short, 20]];
    for (const [role, col, lab, yy] of rows) {
      s += `<text x="${left - 3}" y="${yy + 8}" class="tick" text-anchor="end">${esc(lab)}</text><rect x="${left}" y="${yy}" width="${right - left}" height="10" rx="3" class="track"/>`;
      for (const sp of win.spans[role] || []) {
        const x0 = x(sp.from);
        s += `<rect x="${x0.toFixed(1)}" y="${yy}" width="${Math.max(2, x(sp.to) - x0).toFixed(1)}" height="10" rx="2" fill="${col}"/>`;
      }
    }
    for (const tk of timeTicks(win.from, win.to, fmtTime)) s += `<text x="${x(tk.t).toFixed(1)}" y="${h - 1}" class="tick" text-anchor="middle">${esc(tk.label)}</text>`;
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img">${s}</svg>`;
  }

  /* Time buckets are persisted as UTC epoch hours. Display the HA clock and
     its UTC offset so two repeated local hours cannot be mistaken for one. */
  function copClock(lang, timeZone, details = false) {
    const format = (zone) => new Intl.DateTimeFormat(lang, {
      timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      ...(details ? { month: "short", day: "numeric", timeZoneName: "shortOffset" } : {}),
    });
    try { return format(timeZone); } catch { return format(undefined); }
  }

  /* Only persisted hourly aggregates are shown here, never the Live buffer. */
  const COP_MODES = ["heating", "dhw", "cooling"];
  function copBars(points, now, t, f, opts) {
    const { selected, lang, timeZone } = opts;
    const h = 120, top = 8, bottom = h - 16, left = 30, right = W - 6, hour = 3600;
    const latest = Math.floor(now / hour) * hour, from = latest - 23 * hour, to = from + 24 * hour;
    const ticks = copClock(lang, timeZone), clock = copClock(lang, timeZone, true);
    const byHour = new Map();
    for (const p of Array.isArray(points) ? points : []) {
      if (!p || !COP_MODES.includes(p.mode) || !Number.isFinite(p.ts) || p.ts % hour !== 0
          || p.ts < from || p.ts > now || !Number.isFinite(p.cop_mean) || p.cop_mean < 0) continue;
      if (!byHour.has(p.ts)) byHour.set(p.ts, new Map());
      byHour.get(p.ts).set(p.mode, p);
    }
    const size = (right - left) / 24;
    const max = Math.max(6, ...Array.from(byHour.values()).flatMap((b) => Array.from(b.values(), (p) => p.cop_mean)));
    const x = (ts) => left + ((ts - from) / hour) * size;
    const y = (v) => bottom - (v / max) * (bottom - top);
    let s = "";
    for (let i = 0; i <= 3; i++) {
      const v = (i / 3) * max, yy = y(v).toFixed(1);
      s += `<line x1="${left}" x2="${right}" y1="${yy}" y2="${yy}" class="grid"/><text x="${left - 3}" y="${(y(v) + 3).toFixed(1)}" class="tick" text-anchor="end">${esc(f.n0(v))}</text>`;
    }
    let detail = "", modes = new Set();
    for (const [ts, rows] of Array.from(byHour.entries()).sort((a, b) => a[0] - b[0])) {
      const day = clock.format(new Date(ts * 1000)) + " – " + clock.format(new Date((ts + hour) * 1000));
      const slot = size / rows.size;
      COP_MODES.filter((mode) => rows.has(mode)).forEach((mode, i) => {
        modes.add(mode);
        const p = rows.get(mode), key = mode + ":" + ts, on = key === selected;
        const col = mode === "dhw" ? C.dhw : mode === "cooling" ? C.out : C.lwt;
        const bx = x(ts) + i * slot, bh = Math.max(1, bottom - y(p.cop_mean));
        const name = `${day} · ${t[mode]} · COP ${f.n2(p.cop_mean)}${ts === latest ? " · " + t.cop_hour_partial : ""}`;
        s += `<g role="button" tabindex="0" aria-pressed="${on}" aria-label="${esc(name)}" class="pt cop-hour" data-act="cop-hour" data-key="${key}"><title>${esc(name)}</title>`
          + `<rect x="${(bx + slot * 0.1).toFixed(1)}" y="${(bottom - bh).toFixed(1)}" width="${(slot * 0.8).toFixed(1)}" height="${bh.toFixed(1)}" rx="1.5" fill="${col}"${on ? ' stroke="currentColor" stroke-width="1.5"' : ""}/>`
          + `<rect x="${bx.toFixed(1)}" y="${top}" width="${slot.toFixed(1)}" height="${bottom - top}" fill="transparent"/></g>`;
        if (!on) return;
        const extra = [
          [t.samples, p.n_samples, f.n0, ""], ["COP P50", p.cop_p50, f.n2, ""], ["COP P90", p.cop_p90, f.n2, ""],
          [t.lwt, p.lwt_mean, f.n1, " °C"], [t.outdoor, p.outdoor_mean, f.n1, " °C"],
        ].filter(([, value]) => Number.isFinite(value)).map(([label, value, fmt, unit]) => `${label}: ${fmt(value)}${unit}`);
        detail = `<div class="note" data-cop-hour-detail="${key}"><strong>${esc(name)}</strong>`
          + (extra.length ? `<div>${esc(extra.join(" · "))}</div>` : "")
          + `<div class="muted">${esc(t.cop_hour_rollup)}</div></div>`;
      });
    }
    for (const tk of timeTicks(from, to, (ms) => ticks.format(new Date(ms)))) {
      if (tk.t > from && tk.t < to) s += `<text x="${x(tk.t).toFixed(1)}" y="${h - 3}" class="tick" text-anchor="middle">${esc(tk.label)}</text>`;
    }
    if (!byHour.size) s += `<text x="${(left + right) / 2}" y="${h / 2}" class="empty" text-anchor="middle">${esc(t.no_history)}</text>`;
    const html = `<svg viewBox="0 0 ${W} ${h}" class="chart" role="group" aria-label="${esc(t.cop_hourly)}">${s}</svg>`
      + `<div role="status" aria-atomic="true">${detail}</div>`;
    return { html, modes: COP_MODES.filter((mode) => modes.has(mode)) };
  }

  /* horizontal bar 0..max with a marker */
  function gauge(value, max, color, mark) {
    const pct = fin(value) && max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
    const mk = fin(mark) && max > 0 ? `<i class="mk" style="left:${Math.max(0, Math.min(100, (mark / max) * 100)).toFixed(1)}%"></i>` : "";
    return `<div class="gauge"><span style="width:${pct.toFixed(1)}%;background:${color}"></span>${mk}</div>`;
  }

  Object.assign(P, { charts: { get W() { return W; }, setWidth, C, C2, PT, RING, ptColor, lineChart, curveChart, fitLine, INK, strip24, copBars, copClock, gauge, niceRange, timeTicks } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
