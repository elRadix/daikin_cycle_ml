/* #1008: one immutable, elapsed-time window for every Efficiency Live chart.
 * Times are epoch seconds; local time is presentation only.
 */
(() => {
  "use strict";
  const scope = typeof window === "undefined" ? globalThis : window;
  const P = scope.DaikinEfficiencyCardParts = scope.DaikinEfficiencyCardParts || {};
  const presets = Object.freeze({ "30m": 1800, "1h": 3600, "3h": 10800, "6h": 21600, "12h": 43200, "24h": 86400 });
  const maxSampleGap = 300;
  /* #1590: a restart of Home Assistant leaves minutes without a reading. The
     drawing goes on to the next one; a longer silence stays open. */
  const maxBridge = 1800;
  const measured = ["kw", "lwt", "ret", "sp", "rps", "power", "flow", "dt", "out", "liquid"];
  const roles = Object.freeze(["compressor_running", "defrost_active", "dhw_active", "buh_active"]);
  const eventRoles = Object.freeze(["defrost_active", "dhw_active", "buh_active"]);
  const valid = value => typeof value === "number" && Number.isFinite(value);
  const sampleFields = {
    water: ["lwt", "ret", "sp"], compressor: ["rps", "power"], hydraulics: ["flow", "dt"],
    comfort: ["room", "roomSp", "out"], liquid: ["liquid", "lwt", "kw"],
  };

  function isSelectable(plot, sample) {
    if (!Object.hasOwn(sampleFields, plot) || !valid(sample?.t)) return false;
    const keys = sampleFields[plot];
    return plot === "liquid"
      ? keys.every(key => valid(sample[key])) && sample.kw > 0 && valid(sample.liquid - sample.lwt)
      : keys.some(key => valid(sample[key]));
  }

  const preset = key => Object.hasOwn(presets, key) ? key : "3h";
  const clamp = (n, min, max) => Math.min(max, Math.max(min, n));

  function bounds(now) {
    return valid(now) ? { earliest: now - presets["24h"], latest: now } : null;
  }

  function makeWindow(state, limits) {
    if (!limits) return null;
    const range = preset(state?.range), length = presets[range];
    const historical = valid(state?.end);
    // Keep an inspected x-axis fixed even as live data arrives or history ages
    // out. Expired portions remain empty; do not silently slide the axis.
    const to = historical ? state.end : limits.latest;
    const from = to - length;
    return {
      from, to, historical, earliest: limits.earliest, latest: limits.latest,
      expired: to <= limits.earliest, eventId: historical ? (state.eventId ?? null) : null,
      canBack: from > limits.earliest,
      canForward: historical && to < limits.latest,
    };
  }

  function selectRange(state, range, limits) {
    const next = preset(range);
    const prior = valid(state?.end) ? state.end : null;
    const end = prior !== null && limits ? clamp(prior, limits.earliest + presets[next], limits.latest) : prior;
    return { range: next, end, eventId: null };
  }

  function goLive(state) {
    return { range: preset(state?.range), end: null, eventId: null };
  }

  function shift(state, direction, limits) {
    const current = makeWindow(state, limits);
    const same = { range: preset(state?.range), end: valid(state?.end) ? state.end : null, eventId: state?.eventId ?? null };
    if (!current || (direction !== -1 && direction !== 1)
      || (direction === -1 && !current.canBack) || (direction === 1 && !current.canForward)) return same;
    const end = clamp(current.to + direction * presets[same.range], limits.earliest + presets[same.range], limits.latest);
    return { range: same.range, end, eventId: null };
  }

  function jump(state, event, limits) {
    if (!limits || !eventRoles.includes(event?.role) || typeof event?.id !== "string"
      || !valid(event?.from) || event.from < limits.earliest || event.from > limits.latest) return state;
    // Keep the exact start visible even for a long event. A full-day view
    // otherwise has no room to move, so an event always opens a 30-minute view.
    const range = "30m", half = presets[range] / 2;
    return { range, end: clamp(event.from + half, limits.earliest + presets[range], limits.latest), eventId: event.id };
  }

  function orderedChanges(changes, latest) {
    const found = new Map();
    for (const change of changes || []) {
      if (!valid(change?.t) || change.t > latest) continue;
      const on = typeof change.on === "boolean" ? change.on : null;
      const prior = found.get(change.t);
      found.set(change.t, prior === undefined || prior === on ? on : null);
    }
    return [...found].sort(([a], [b]) => a - b).map(([t, on]) => ({ t, on }));
  }

  /* `now` is when Home Assistant still reported this sensor as on. The
     recorder stores a value only when it changes, so a run in progress
     has no later record (#1564). */
  function intervals(changes, latest, now) {
    const out = [];
    let prior = null, start = null, startKnown = false, observed = null, lost = null;
    const close = (to, endKnown) => { out.push({ from: start, to, startKnown, endKnown }); start = lost = null; };
    for (const { t, on } of orderedChanges(changes, latest)) {
      if (start !== null && lost !== null && t - lost > maxBridge) close(lost, false);
      if (on === true) {
        lost = null;
        if (start === null) {
          start = t;
          startKnown = prior === false;
        }
        observed = t;
      } else if (start !== null) {
        if (on === null) lost ??= t;                       // the same run when it is on again soon
        else close(lost ?? t, lost === null);
      }
      prior = on;
    }
    // Without a live reading nothing is known after the last ON observation.
    if (start !== null && lost !== null) close(lost, false);
    if (start !== null) out.push({ from: start, to: valid(now) ? Math.max(observed, Math.min(now, latest)) : observed, startKnown, endKnown: false });
    return out;
  }

  function events(buf, limits) {
    if (!limits) return [];
    return eventRoles.flatMap(role => intervals(buf?.spans?.[role], limits.latest)
      .filter(s => s.startKnown && s.from >= limits.earliest)
      .map(s => ({ id: role + ":" + s.from, role, from: s.from, to: s.endKnown ? s.to : null })))
      .sort((a, b) => b.from - a.from || a.role.localeCompare(b.role));
  }

  function slice(buf, win) {
    if (!win) return null;
    const from = Math.max(win.from, win.earliest), to = Math.min(win.to, win.latest);
    const samples = (buf?.samples || []).filter(s => valid(s?.t) && s.t >= from && s.t <= to).sort((a, b) => a.t - b.t);
    const spans = Object.fromEntries(roles.map(role => [
      role,
      intervals(buf?.spans?.[role], win.latest, buf?.on?.[role])
        .filter(s => from < to && s.from < to && s.to > from && s.to > s.from)
        .map(s => ({ from: Math.max(s.from, from), to: Math.min(s.to, to),
          startKnown: s.startKnown && s.from >= from, endKnown: s.endKnown && s.to <= to })),
    ]));
    return { ...win, samples, spans };
  }

  // Runs have only actual finite values. A renderer may show singleton dots;
  // it must not extrapolate their value to the next run or viewport edge.
  function segments(samples, get, maxGap = maxSampleGap) {
    const result = [];
    let run = [];
    const flush = () => {
      if (run.length) result.push(run);
      run = [];
    };
    for (const sample of samples || []) {
      if (!valid(sample?.t) || !valid(get(sample))) { flush(); continue; }
      const gap = run.length ? sample.t - run.at(-1).t : 0;
      if (run.length && (gap <= 0 || gap > maxGap)) flush();
      run.push(sample);
    }
    flush();
    return result;
  }

  /* The samples to draw: without those in which nothing at all was measured
     (unavailable, or unknown right after a restart). A single value that is
     missing next to others stays a gap. */
  const drawn = samples => (samples || []).filter(s => measured.some(k => valid(s?.[k])));

  /* The drawn line only: short averages (up to 5 minutes) without the steps
     of the sensor. Numbers, minimum, maximum and the picked point stay as
     measured. Runs keep their first and last sample. */
  function smooth(run, get, span) {
    const bin = Math.min(300, span / 90);
    if (run.length < 3) return run.map(p => [p.t, get(p)]);
    const bins = new Map();
    for (const p of run) {
      const k = Math.floor((p.t - run[0].t) / bin), b = bins.get(k) || [0, 0, 0];
      bins.set(k, [b[0] + p.t, b[1] + get(p), b[2] + 1]);
    }
    const mean = [...bins.values()].map(([t, v, n]) => [t / n, v / n]);
    const soft = mean.map(([t, v], i) => i && i < mean.length - 1 ? [t, (mean[i - 1][1] + 2 * v + mean[i + 1][1]) / 4] : [t, v]);
    const first = run[0], last = run.at(-1);
    return [[first.t, get(first)], ...soft.filter(([t]) => t > first.t && t < last.t), [last.t, get(last)]];
  }

  /* Monotone cubic curve through pixel points: it never overshoots a value. */
  function curve(pts) {
    const n = pts.length, f = v => v.toFixed(1);
    let d = `M${f(pts[0][0])},${f(pts[0][1])}`;
    if (n < 3) return d + pts.slice(1).map(p => `L${f(p[0])},${f(p[1])}`).join("");
    const h = [], m = [];
    for (let i = 0; i < n - 1; i++) { h[i] = Math.max(1e-6, pts[i + 1][0] - pts[i][0]); m[i] = (pts[i + 1][1] - pts[i][1]) / h[i]; }
    const g = [m[0]];
    for (let i = 1; i < n - 1; i++) g[i] = m[i - 1] * m[i] <= 0 ? 0 : (h[i - 1] + h[i]) * 3 / ((2 * h[i] + h[i - 1]) / m[i - 1] + (h[i] + 2 * h[i - 1]) / m[i]);
    g[n - 1] = m[n - 2];
    for (let i = 0; i < n - 1; i++) {
      const [x0, y0] = pts[i], [x1, y1] = pts[i + 1], k = h[i] / 3;
      d += `C${f(x0 + k)},${f(y0 + g[i] * k)} ${f(x1 - k)},${f(y1 - g[i + 1] * k)} ${f(x1)},${f(y1)}`;
    }
    return d;
  }

  P.liveWindow = Object.freeze({ presets, maxSampleGap, maxBridge, drawn, isSelectable, bounds, window: makeWindow, selectRange, goLive, shift, jump, events, slice, segments, smooth, curve });
  if (globalThis.__dcmEffBoot) globalThis.__dcmEffBoot();
})();
