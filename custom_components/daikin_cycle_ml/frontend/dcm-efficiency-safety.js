/*
 * Daikin Efficiency card — what keeps the blueprints safe, in the Control tab (#646).
 *
 * §1: every value a blueprint holds away from its normal setting (which
 * automation, since when, put back at the latest when), with **Release
 * all** (daikin_cycle_ml.release_control, an administrator) and the last
 * releases with their reason. Data: the control sensor's held / released.
 * §2 + §3: the write budget per connection (used, left, the reserve for
 * the fail-safe release, each blueprint's share) and, in a blueprint's
 * row, why it is held back (priority, its share used, the reserve) and
 * until when. Data: budget / held_back and blueprints.<automation>.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: {
      back: { priority: "Held back: {by} comes first (higher priority).", budget: "Held back: it used its share of the {by} writes for today.",
        reserve: "Held back: the {by} writes left today are kept for the fail-safe release.",
        account: "Held back: the {by} account has too few calls left today; the last {k} stay for its own polling and the app." }, again: "Again from {t}.",
      sec_bud: "Write budget", bud_line: "{name}: {used} of {limit} writes in 24 h · {left} left, {res} kept for the fail-safe release",
      bud_next: "The oldest write leaves the 24 h window at {t}.", bud_share: "{name}: {n} of its {s}", bud_full: "full", bud_acc: "Account: {n} calls left today (Daikin allows 200 a day).",
      bud_help: "Each connection to the heat pump allows a number of writes per 24 h. A few are always kept to put held values back; the rest is shared by priority: safety first, hot water last. ESPAltherma has no budget: its firmware protects the unit's memory itself.",
      held: "{n} value(s) held away from their normal setting", held_v: "{v} (normal {n})", held_by: "by {name} · since {t} ({h} h)",
      held_max: "put back at {t} at the latest", rel_all: "Release all", busy: "Working…", admin: "Only an administrator can release values.",
      rel_done: "Put back: {list}.", rel_fail: "Not put back: {list}.", failed: "Not released: {msg}",
      rel_help: "Release all puts every held value back to its normal setting now. The blueprints keep running and may hold a value again later; turn a blueprint off to stop it.",
      sec_rel: "Last releases", rel_sum: "last {t}", ok: "back to {n}", ko: "failed: {e}",
      why: { service: "released by hand", source_stale: "heat pump data stale", shutdown: "Home Assistant stopped", removed: "automation removed",
        disabled: "automation turned off", max_time: "maximum hold time", silent: "automation silent" },
    },
    nl: {
      back: { priority: "Tegengehouden: {by} gaat voor (hogere prioriteit).", budget: "Tegengehouden: het gebruikte zijn deel van de {by}-schrijfacties voor vandaag.",
        reserve: "Tegengehouden: de {by}-schrijfacties die vandaag over zijn, blijven voor het terugzetten bij een storing.",
        account: "Tegengehouden: het {by}-account heeft vandaag te weinig oproepen over; de laatste {k} blijven voor zijn eigen polling en de app." }, again: "Weer vanaf {t}.",
      sec_bud: "Schrijfbudget", bud_line: "{name}: {used} van {limit} schrijfacties in 24 u · {left} over, {res} bewaard voor het terugzetten",
      bud_next: "De oudste schrijfactie valt om {t} uit het venster van 24 u.", bud_share: "{name}: {n} van zijn {s}", bud_full: "op", bud_acc: "Account: nog {n} oproepen vandaag (Daikin staat er 200 per dag toe).",
      bud_help: "Elke verbinding met de warmtepomp staat een aantal schrijfacties per 24 u toe. Een paar blijven altijd bewaard om vastgehouden waarden terug te zetten; de rest wordt verdeeld op prioriteit: veiligheid eerst, warm water laatst. ESPAltherma heeft geen budget: de firmware beschermt het geheugen van de unit zelf.",
      held: "{n} waarde(n) vastgehouden buiten hun normale instelling", held_v: "{v} (normaal {n})", held_by: "door {name} · sinds {t} ({h} u)",
      held_max: "uiterlijk om {t} teruggezet", rel_all: "Alles vrijgeven", busy: "Bezig…", admin: "Alleen een beheerder kan waarden vrijgeven.",
      rel_done: "Teruggezet: {list}.", rel_fail: "Niet teruggezet: {list}.", failed: "Niet vrijgegeven: {msg}",
      rel_help: "Alles vrijgeven zet elke vastgehouden waarde nu terug op haar normale instelling. De blueprints blijven draaien en kunnen later weer een waarde vasthouden; zet een blueprint uit om dat te stoppen.",
      sec_rel: "Laatste vrijgaven", rel_sum: "laatste {t}", ok: "terug naar {n}", ko: "mislukt: {e}",
      why: { service: "met de hand vrijgegeven", source_stale: "gegevens warmtepomp verouderd", shutdown: "Home Assistant gestopt", removed: "automatisering verwijderd",
        disabled: "automatisering uitgezet", max_time: "maximale vasthoudtijd", silent: "automatisering stil" },
    },
    fr: {
      back: { priority: "Retenu : {by} passe avant (priorité plus haute).", budget: "Retenu : il a utilisé sa part des écritures {by} pour aujourd'hui.",
        reserve: "Retenu : les écritures {by} restantes aujourd'hui sont gardées pour la remise de sécurité.",
        account: "Retenu : le compte {by} a trop peu d'appels restants aujourd'hui ; les {k} derniers restent pour son propre relevé et l'app." }, again: "De nouveau à partir de {t}.",
      sec_bud: "Budget d'écriture", bud_line: "{name} : {used} sur {limit} écritures en 24 h · {left} restantes, {res} gardées pour la remise de sécurité",
      bud_next: "L'écriture la plus ancienne sort de la fenêtre de 24 h à {t}.", bud_share: "{name} : {n} sur sa part de {s}", bud_full: "épuisée", bud_acc: "Compte : {n} appels restants aujourd'hui (Daikin en permet 200 par jour).",
      bud_help: "Chaque connexion à la pompe à chaleur permet un nombre d'écritures par 24 h. Quelques-unes sont toujours gardées pour remettre les valeurs maintenues ; le reste est partagé par priorité : la sécurité d'abord, l'eau chaude en dernier. ESPAltherma n'a pas de budget : son firmware protège lui-même la mémoire de l'unité.",
      held: "{n} valeur(s) maintenue(s) hors de leur réglage normal", held_v: "{v} (normal {n})", held_by: "par {name} · depuis {t} ({h} h)",
      held_max: "remise au plus tard à {t}", rel_all: "Tout libérer", busy: "En cours…", admin: "Seul un administrateur peut libérer les valeurs.",
      rel_done: "Remis : {list}.", rel_fail: "Non remis : {list}.", failed: "Non libéré : {msg}",
      rel_help: "Tout libérer remet tout de suite chaque valeur maintenue à son réglage normal. Les blueprints continuent et peuvent maintenir une valeur plus tard ; désactivez un blueprint pour l'arrêter.",
      sec_rel: "Dernières libérations", rel_sum: "dernière {t}", ok: "remis à {n}", ko: "échec : {e}",
      why: { service: "libéré à la main", source_stale: "données de la pompe à chaleur périmées", shutdown: "Home Assistant arrêté", removed: "automatisation supprimée",
        disabled: "automatisation désactivée", max_time: "durée maximale de maintien", silent: "automatisation muette" },
    },
    it: {
      back: { priority: "Trattenuto: {by} ha la precedenza (priorità più alta).", budget: "Trattenuto: ha usato la sua quota di scritture {by} per oggi.",
        reserve: "Trattenuto: le scritture {by} rimaste oggi sono riservate al ripristino di sicurezza.",
        account: "Trattenuto: l'account {by} ha troppe poche chiamate rimaste oggi; le ultime {k} restano per il suo polling e l'app." }, again: "Di nuovo dalle {t}.",
      sec_bud: "Budget di scrittura", bud_line: "{name}: {used} di {limit} scritture in 24 h · {left} rimaste, {res} riservate al ripristino di sicurezza",
      bud_next: "La scrittura più vecchia esce dalla finestra di 24 h alle {t}.", bud_share: "{name}: {n} della sua quota di {s}", bud_full: "esaurita", bud_acc: "Account: {n} chiamate rimaste oggi (Daikin ne consente 200 al giorno).",
      bud_help: "Ogni collegamento alla pompa di calore consente un numero di scritture ogni 24 h. Alcune sono sempre riservate per ripristinare i valori mantenuti; il resto è diviso per priorità: prima la sicurezza, ultima l'acqua calda. ESPAltherma non ha budget: il suo firmware protegge da solo la memoria dell'unità.",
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
  /* a time that is not today carries its weekday ("tomorrow 10:22" reads as "Sat 10:22") */
  function when(c, f, ts) {
    const ms = Number(ts) * 1000, d = new Date(ms);
    return d.toDateString() === new Date().toDateString() ? f.time(ms)
      : new Intl.DateTimeFormat(c.lang, { weekday: "short" }).format(d) + " " + f.time(ms);
  }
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
          h.max_until ? f.fill(t.held_max, { t: when(c, f, h.max_until) }) : ""].filter(Boolean).join(" · "))}</div></li>`).join("");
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

  const BACKENDS = { onecta: "Daikin Onecta", p1p2: "P1/P2", espaltherma_v2: "ESPAltherma" };
  const ACCOUNT_KEEP = 20;   /* engine/control_budget.py ACCOUNT_KEEP; a test keeps them equal */
  const who = (c, x) => BACKENDS[x] || c.names[x] || x;

  /* §3: why a blueprint is held back, and until when ("" when it is not) */
  function backWhy(c, bp, f) {
    const t = tx(c.lang);
    if (bp.verdict !== "blocked" || !t.back[bp.reason]) return "";
    const by = (bp.blocked_by || []).map((x) => who(c, x)).join(", ");
    return f.fill(t.back[bp.reason], { by, k: ACCOUNT_KEEP }) + (bp.until ? " " + f.fill(t.again, { t: when(c, f, bp.until) }) : "");
  }

  /* §2: the write budget per connection and each blueprint's share */
  function budget(c, f, ui) {
    const esc = P.data.esc, t = tx(c.lang), B = c.a.budget || {}, keys = Object.keys(B).sort();
    if (!keys.length) return "";
    let worst = "";
    const body = keys.map((k) => {
      const b = B[k], low = b.left <= b.reserve;
      if (low) worst = "watch";
      const pct = b.limit ? Math.min(100, Math.round((100 * b.used) / b.limit)) : 0;
      const shares = Object.keys(b.shares || {}).sort().map((a) => {
        const n = (b.by || {})[a] || 0, s = b.shares[a];
        return `<li class="${n >= s ? "watch" : ""}">${esc(f.fill(t.bud_share, { name: who(c, a), n, s }))}${n >= s ? " · " + esc(t.bud_full) : ""}</li>`;
      }).join("");
      return `<div class="bud${low ? " watch" : ""}" data-budget="${esc(k)}"><div>${esc(f.fill(t.bud_line, { name: who(c, k), used: b.used, limit: b.limit, left: b.left, res: b.reserve }))}</div>`
        + `<div class="budb"><i style="width:${pct}%"></i></div>` + (shares ? `<ul class="sfl">${shares}</ul>` : "")
        + (b.account_left !== undefined && b.account_left !== null ? `<div class="muted" data-account="${esc(b.account_left)}">${esc(f.fill(t.bud_acc, { n: b.account_left }))}</div>` : "")
        + (b.next_free_ts ? `<div class="muted">${esc(f.fill(t.bud_next, { t: when(c, f, b.next_free_ts) }))}</div>` : "") + `</div>`;
    }).join("") + `<div class="muted sfh">${esc(t.bud_help)}</div>`;
    const sum = keys.map((k) => `${who(c, k)} ${B[k].used}/${B[k].limit}`).join(" · ");
    return P.ui.sec(ui, "ctl-budget", t.sec_bud, sum, worst, body);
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
    .bud { margin: 4px 0 10px; } .bud.watch > div:first-child { color: #E65100; } .sfl li.watch { color: #E65100; }
    .budb { height: 6px; border-radius: 3px; background: var(--card-background-color); margin: 4px 0; overflow: hidden; }
    .budb i { display: block; height: 100%; background: var(--dcm-accent, #0097E0); } .bud.watch .budb i { background: #FB8C00; }
    .dx .bpb .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; } .sfh { font-size: .8em; margin-top: 4px; }
  `;

  Object.assign(P, { safety: { T, ACCOUNT_KEEP, held, backWhy, budget, click, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
