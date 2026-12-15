/* #1008: one immutable, elapsed-time window for every Efficiency Live chart.
 * Times are epoch seconds; local time is presentation only.
 */
(() => {
  "use strict";
  const scope = typeof window === "undefined" ? globalThis : window;
  const P = scope.DaikinEfficiencyCardParts = scope.DaikinEfficiencyCardParts || {};
  const presets = Object.freeze({ "30m": 1800, "1h": 3600, "3h": 10800, "6h": 21600, "12h": 43200, "24h": 86400 });
  const maxSampleGap = 300;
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

  function intervals(changes, latest) {
    const out = [];
    let prior = null, start = null, startKnown = false, observed = null;
    for (const { t, on } of orderedChanges(changes, latest)) {
      if (on === true) {
        if (start === null) {
          start = t;
          startKnown = prior === false;
        }
        observed = t;
      } else if (start !== null) {
        out.push({ from: start, to: t, startKnown, endKnown: on === false });
        start = null;
      }
      prior = on;
    }
    // Recorder has not verified what happened after the last ON observation.
    if (start !== null) out.push({ from: start, to: observed, startKnown, endKnown: false });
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
      intervals(buf?.spans?.[role], win.latest)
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

  P.liveWindow = Object.freeze({ presets, maxSampleGap, isSelectable, bounds, window: makeWindow, selectRange, goLive, shift, jump, events, slice, segments });
})();
