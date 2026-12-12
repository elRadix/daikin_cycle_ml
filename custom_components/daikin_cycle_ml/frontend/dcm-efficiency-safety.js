/*
 * Daikin Efficiency card — what keeps the blueprints safe, in the Control tab (#646).
 *
 * §1: every value a blueprint holds away from its normal setting (which
 * automation, since when, put back at the latest when), with **Release
 * all** (daikin_cycle_ml.release_control, an administrator) and the last
 * releases with their reason. Data: the control sensor's held / released.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: {
      held: "{n} value(s) held away from their normal setting", held_v: "{v} (normal {n})", held_by: "by {name} · since {t} ({h} h)",
      held_max: "put back at {t} at the latest", rel_all: "Release all", busy: "Working…", admin: "Only an administrator can release values.",
      rel_done: "Put back: {list}.", rel_fail: "Not put back: {list}.", failed: "Not released: {msg}",
      rel_help: "Release all puts every held value back to its normal setting now. The blueprints keep running and may hold a value again later; turn a blueprint off to stop it.",
      sec_rel: "Last releases", rel_sum: "last {t}", ok: "back to {n}", ko: "failed: {e}",
      why: { service: "released by hand", source_stale: "heat pump data stale", shutdown: "Home Assistant stopped", removed: "automation removed",
        disabled: "automation turned off", max_time: "maximum hold time", silent: "automation silent" },
    },
    nl: {
      held: "{n} waarde(n) vastgehouden buiten hun normale instelling", held_v: "{v} (normaal {n})", held_by: "door {name} · sinds {t} ({h} u)",
      held_max: "uiterlijk om {t} teruggezet", rel_all: "Alles vrijgeven", busy: "Bezig…", admin: "Alleen een beheerder kan waarden vrijgeven.",
      rel_done: "Teruggezet: {list}.", rel_fail: "Niet teruggezet: {list}.", failed: "Niet vrijgegeven: {msg}",
      rel_help: "Alles vrijgeven zet elke vastgehouden waarde nu terug op haar normale instelling. De blueprints blijven draaien en kunnen later weer een waarde vasthouden; zet een blueprint uit om dat te stoppen.",
      sec_rel: "Laatste vrijgaven", rel_sum: "laatste {t}", ok: "terug naar {n}", ko: "mislukt: {e}",
      why: { service: "met de hand vrijgegeven", source_stale: "gegevens warmtepomp verouderd", shutdown: "Home Assistant gestopt", removed: "automatisering verwijderd",
        disabled: "automatisering uitgezet", max_time: "maximale vasthoudtijd", silent: "automatisering stil" },
    },
    fr: {
      held: "{n} valeur(s) maintenue(s) hors de leur réglage normal", held_v: "{v} (normal {n})", held_by: "par {name} · depuis {t} ({h} h)",
      held_max: "remise au plus tard à {t}", rel_all: "Tout libérer", busy: "En cours…", admin: "Seul un administrateur peut libérer les valeurs.",
      rel_done: "Remis : {list}.", rel_fail: "Non remis : {list}.", failed: "Non libéré : {msg}",
      rel_help: "Tout libérer remet tout de suite chaque valeur maintenue à son réglage normal. Les blueprints continuent et peuvent maintenir une valeur plus tard ; désactivez un blueprint pour l'arrêter.",
      sec_rel: "Dernières libérations", rel_sum: "dernière {t}", ok: "remis à {n}", ko: "échec : {e}",
      why: { service: "libéré à la main", source_stale: "données de la pompe à chaleur périmées", shutdown: "Home Assistant arrêté", removed: "automatisation supprimée",
        disabled: "automatisation désactivée", max_time: "durée maximale de maintien", silent: "automatisation muette" },
    },
    it: {
      held: "{n} valore/i mantenuto/i fuori dall'impostazione normale", held_v: "{v} (normale {n})", held_by: "da {name} · dalle {t} ({h} h)",
      held_max: "ripristinato entro le {t}", rel_all: "Rilascia tutto", busy: "In corso…", admin: "Solo un amministratore può rilasciare i valori.",
      rel_done: "Ripristinati: {list}.", rel_fail: "Non ripristinati: {list}.", failed: "Non rilasciato: {msg}",
      rel_help: "Rilascia tutto riporta subito ogni valore mantenuto alla sua impostazione normale. I blueprint continuano e possono mantenere di nuovo un valore più tardi; disattiva un blueprint per fermarlo.",
      sec_rel: "Ultimi rilasci", rel_sum: "ultimo {t}", ok: "riportato a {n}", ko: "non riuscito: {e}",
      why: { service: "rilasciato a mano", source_stale: "dati della pompa di calore non aggiornati", shutdown: "Home Assistant arrestato", removed: "automazione rimossa",
        disabled: "automazione disattivata", max_time: "tempo massimo di mantenimento", silent: "automazione silenziosa" },
    },
  };
  const tx = (lang) => T[lang] || T.en;
  const val = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));

  /* §1: the held values with Release all, and the last releases */
  function held(c, f, ui, admin) {
    const esc = P.data.esc, t = tx(c.lang), H = (c.a.held || []).filter((h) => h && h.entity);
    const R = (c.a.released || []).filter((r) => r && r.entity && r.ts);
    const name = (id) => c.names[id] || id;
    let s = "";
    if (H.length) {
      const items = H.map((h) => `<li data-held="${esc(h.entity)}"><b>${esc(name(h.entity))}</b>: ${esc(f.fill(t.held_v, { v: val(h.value), n: val(h.normal) }))}`
        + `<div class="muted">${esc([f.fill(t.held_by, { name: name(h.automation), t: f.time(Number(h.since) * 1000), h: h.held_h }),
          h.max_until ? f.fill(t.held_max, { t: f.time(Number(h.max_until) * 1000) }) : ""].filter(Boolean).join(" · "))}</div></li>`).join("");
      const btn = ui.sfBusy ? `<span class="muted">${esc(t.busy)}</span>`
        : admin ? `<button class="go" data-act="sf-rel">🔓 ${esc(t.rel_all)}</button>` : `<span class="muted">${esc(t.admin)}</span>`;
      s += `<div class="dx watch" data-held-n="${H.length}"><div class="dh">🔒 ${esc(f.fill(t.held, { n: H.length }))}</div>`
        + `<ul class="sfl">${items}</ul><div class="bpb">${btn}</div><div class="muted sfh">${esc(t.rel_help)}</div></div>`;
    }
    if (ui.sfMsg) s += `<div class="note${ui.sfMsg.ok ? "" : " warn"}" role="status" data-sf-msg="1">${esc(ui.sfMsg.text)}</div>`;
    if (R.length) {
      const body = `<ul class="log">${R.map((r) => `<li class="${r.ok ? "" : "watch"}" data-rel="${esc(r.entity)}"><span class="lt">${esc(f.time(Number(r.ts) * 1000))}</span>`
        + `<span class="lb">${esc(t.why[r.reason] || r.reason || "")}</span><span class="lw">${esc(name(r.entity))}: `
        + `${esc(r.ok ? f.fill(t.ok, { n: val(r.normal) }) : f.fill(t.ko, { e: r.error || "?" }))}</span></li>`).join("")}</ul>`;
      s += P.ui.sec(ui, "ctl-rel", t.sec_rel, f.fill(t.rel_sum, { t: f.time(Number(R[0].ts) * 1000) }), R.some((r) => !r.ok) ? "watch" : "", body);
    }
    return s;
  }

  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);

  /* data-act sf-rel: Release all (daikin_cycle_ml.release_control, with its response) */
  function click(card, el, act) {
    const m = card._lastModel, c = m && m.ctl;
    if (act !== "sf-rel" || !c) return null;
    const ui = card._ui, t = tx(c.lang), name = (id) => c.names[id] || id;
    ui.sfBusy = true; ui.sfMsg = null;
    card._draw();
    const data = {};
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    return Promise.resolve(card._hass.callService(P.data.DOMAIN, "release_control", data, undefined, true, true))
      .then((res) => {
        const r = (res && res.response) || {}, ok = (r.released || []).map(name), bad = (r.failed || []).map((x) => name(x.entity));
        ui.sfMsg = bad.length ? { ok: false, text: f2(t.rel_fail, bad) + (ok.length ? " " + f2(t.rel_done, ok) : "") }
          : { ok: true, text: f2(t.rel_done, ok.length ? ok : ["—"]) };
      }, (err) => { ui.sfMsg = { ok: false, text: t.failed.replace("{msg}", errText(err)) }; })
      .then(() => { ui.sfBusy = false; card._sig = null; card._draw(); });
  }
  const f2 = (s, list) => s.replace("{list}", list.join(", "));

  const STYLE = `
    .sfl { list-style: none; margin: 6px 0 0; padding: 0; } .sfl li { padding: 3px 0; line-height: 1.35; }
    .dx .bpb .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; } .sfh { font-size: .8em; margin-top: 4px; }
  `;

  Object.assign(P, { safety: { T, held, click, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
