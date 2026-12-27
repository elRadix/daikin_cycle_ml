/*
 * Daikin Cycle ML — Planner card: the tank target of the hot water (#1614).
 * Part of custom:daikin-planner-card.
 *
 * Shows what the unit heats the tank to and who decides that. The user can set another
 * temperature and give the unit its own curve back. Nothing is sent before a button is pressed.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const COMMAND = "daikin_cycle_ml/tank_target";
  const WORDS = {
    en: { title: "Tank target", now: "The unit heats the tank to", change: "Change it myself", set: "Set {t}", less: "1 degree lower", more: "1 degree higher",
      restore: "Back to the unit's own curve", advice: "Advice from your use: {t}", range: "From {low} to {high}.",
      by: { curve: "The unit works this out from its own curve: {warm} in mild weather, {cold} in cold weather.", curve_plain: "The unit works this out from its own curve.",
        set: "This temperature was set by hand.", smart: "Smart hot water set this temperature for now. It puts your own setting back by itself." },
      saved: "Your temperature replaces the unit's own curve until you go back. The unit remembers it, also after a power cut.", held: "Your temperature replaces the unit's own curve until you go back. It is not stored in the unit's permanent memory. ESPAltherma can end it sooner: see Release a held target after on its web page, under Settings → Experimental.",
      smart: "Smart hot water picks the best time and keeps this temperature. It can also raise the temperature for a short time, if you choose an extra run in its settings and turn on 'working memory only' in ESPAltherma.",
      why: { not_linked: "DCM found a controller that can set the temperature, but it is not proven that it belongs to this heat pump. Link it to this heat pump in the Control tab.", no_control: "The temperature can only be changed on the heat pump itself. DCM found no controller here that may set it.", restoring: "The unit is getting its own curve back. One moment.", smart: "To change it yourself, first pause Smart hot water in the Control tab." },
      busy: "Sending…", wait: "Sent. Waiting until the unit confirms it.", done: "Confirmed by the unit.", late: "The unit has not confirmed it yet. Check the temperature on the heat pump.", released: "The unit confirmed {t} at {from} and went back to its own curve at {to}. Did you not do that yourself? ESPAltherma can end a temperature after a while. You can change that on ESPAltherma's own web page: Settings → Experimental → Release a held target after.", failed: "It is not certain that this was sent. Check the temperature on the heat pump.", changed: "Nothing was sent: something changed in the meantime. Look again and try once more.", denied: "You may not change this. Ask an administrator of Home Assistant." },
    pl: { title: "Docelowa temperatura zasobnika", now: "Urządzenie grzeje zasobnik do", change: "Zmień samodzielnie", set: "Ustaw {t}", less: "1 stopień mniej", more: "1 stopień więcej",
      restore: "Wróć do własnej krzywej urządzenia", advice: "Zalecenie według zużycia: {t}", range: "Od {low} do {high}.",
      by: { curve: "Urządzenie oblicza to z własnej krzywej: {warm} przy łagodnej pogodzie, {cold} przy mrozie.", curve_plain: "Urządzenie oblicza to z własnej krzywej.",
        set: "Tę temperaturę ustawiono ręcznie.", smart: "Inteligentna ciepła woda ustawiła tę temperaturę tymczasowo. Sama przywróci Twoje ustawienie." },
      saved: "Twoja temperatura zastępuje krzywą urządzenia, dopóki jej nie przywrócisz. Urządzenie ją pamięta, także po zaniku prądu.", held: "Twoja temperatura zastępuje krzywą urządzenia, dopóki jej nie przywrócisz. Nie jest zapisywana w pamięci trwałej urządzenia. ESPAltherma może zakończyć ją wcześniej: patrz Release a held target after na jej stronie WWW, w Settings → Experimental.",
      smart: "Inteligentna ciepła woda wybiera najlepszą porę i zachowuje tę temperaturę. Może też na krótko ją podnieść, jeśli w jej ustawieniach wybierzesz dodatkowy cykl i włączysz w ESPAltherma tylko pamięć roboczą.",
      why: { not_linked: "DCM znalazł sterownik, który może ustawić temperaturę, ale nie ma dowodu, że należy do tej pompy ciepła. Połącz go z tą pompą na karcie Sterowanie.", no_control: "Temperaturę można zmienić tylko w samej pompie ciepła. DCM nie znalazł sterownika, który może ją ustawić.", restoring: "Urządzenie odzyskuje własną krzywą. Chwileczkę.", smart: "Aby zmienić ją samodzielnie, najpierw wstrzymaj inteligentną ciepłą wodę w karcie Sterowanie." },
      busy: "Wysyłanie…", wait: "Wysłano. Czekam na potwierdzenie urządzenia.", done: "Potwierdzone przez urządzenie.", late: "Urządzenie jeszcze tego nie potwierdziło. Sprawdź temperaturę w pompie ciepła.", released: "Urządzenie potwierdziło {t} o {from} i wróciło do własnej krzywej o {to}. To nie Ty? ESPAltherma może po pewnym czasie zakończyć taką temperaturę. Zmienisz to na stronie WWW ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Nie ma pewności, czy polecenie wysłano. Sprawdź temperaturę w pompie ciepła.", changed: "Nic nie wysłano: w międzyczasie coś się zmieniło. Sprawdź i spróbuj ponownie.", denied: "Nie możesz tego zmienić. Poproś administratora Home Assistant." },
    nl: { title: "Doeltemperatuur tank", now: "De unit verwarmt de tank tot", change: "Zelf aanpassen", set: "Stel {t} in", less: "1 graad lager", more: "1 graad hoger",
      restore: "Terug naar de eigen curve van de unit", advice: "Advies volgens je verbruik: {t}", range: "Van {low} tot {high}.",
      by: { curve: "De unit berekent dit met de eigen curve: {warm} bij zacht weer, {cold} bij koud weer.", curve_plain: "De unit berekent dit met de eigen curve.",
        set: "Deze temperatuur is met de hand ingesteld.", smart: "Slim warm water heeft deze temperatuur tijdelijk ingesteld. Het zet je eigen instelling zelf terug." },
      saved: "Jouw temperatuur vervangt de eigen curve van de unit tot je teruggaat. De unit onthoudt ze, ook na een stroomonderbreking.", held: "Jouw temperatuur vervangt de eigen curve van de unit tot je teruggaat. Ze komt niet in het vaste geheugen van de unit. ESPAltherma kan ze eerder beëindigen: zie Release a held target after op zijn webpagina, bij Settings → Experimental.",
      smart: "Slim warm water kiest de beste tijd en houdt deze temperatuur aan. Het kan de temperatuur ook even verhogen, als je in de instellingen ervan een extra run kiest en in ESPAltherma 'alleen werkgeheugen' aanzet.",
      why: { not_linked: "DCM vond een regelaar die de temperatuur kan instellen, maar het is niet bewezen dat die bij deze warmtepomp hoort. Koppel hem aan deze warmtepomp in het tabblad Regeling.", no_control: "De temperatuur kan alleen op de warmtepomp zelf worden aangepast. DCM vond hier geen regelaar die ze mag instellen.", restoring: "De unit krijgt de eigen curve terug. Even geduld.", smart: "Wil je ze zelf aanpassen, pauzeer dan eerst Slim warm water in het tabblad Regeling." },
      busy: "Versturen…", wait: "Verstuurd. Wachten tot de unit het bevestigt.", done: "Bevestigd door de unit.", late: "De unit heeft het nog niet bevestigd. Controleer de temperatuur op de warmtepomp.", released: "De unit bevestigde {t} om {from} en ging om {to} terug naar de eigen curve. Deed je dat niet zelf? ESPAltherma kan een temperatuur na een tijd beëindigen. Dat pas je aan op de webpagina van ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Het is niet zeker dat dit verstuurd is. Controleer de temperatuur op de warmtepomp.", changed: "Er is niets verstuurd: er is intussen iets veranderd. Kijk opnieuw en probeer het nog eens.", denied: "Je mag dit niet aanpassen. Vraag het aan een beheerder van Home Assistant." },
    fr: { title: "Consigne du ballon", now: "L'unité chauffe le ballon à", change: "Modifier moi-même", set: "Régler sur {t}", less: "1 degré de moins", more: "1 degré de plus",
      restore: "Revenir à la courbe de l'unité", advice: "Conseil selon votre usage : {t}", range: "De {low} à {high}.",
      by: { curve: "L'unité la calcule avec sa propre courbe : {warm} par temps doux, {cold} par temps froid.", curve_plain: "L'unité la calcule avec sa propre courbe.",
        set: "Cette température a été réglée à la main.", smart: "L'eau chaude intelligente a réglé cette température pour un moment. Elle remet elle-même votre réglage." },
      saved: "Votre température remplace la courbe de l'unité jusqu'à ce que vous y reveniez. L'unité la retient, même après une coupure de courant.", held: "Votre température remplace la courbe de l'unité jusqu'à ce que vous y reveniez. Elle n'est pas écrite dans la mémoire permanente de l'unité. ESPAltherma peut y mettre fin plus tôt : voir Release a held target after sur sa page web, sous Settings → Experimental.",
      smart: "L'eau chaude intelligente choisit la meilleure heure et garde cette température. Elle peut aussi l'augmenter un court moment, si vous choisissez une chauffe supplémentaire dans ses réglages et activez la mémoire de travail seule dans ESPAltherma.",
      why: { not_linked: "DCM a trouvé un contrôleur qui peut régler la température, mais rien ne prouve qu'il appartient à cette pompe à chaleur. Associez-le dans l'onglet Contrôle.", no_control: "La température ne peut être modifiée que sur la pompe à chaleur. DCM n'a trouvé ici aucun contrôleur qui peut la régler.", restoring: "L'unité retrouve sa propre courbe. Un instant.", smart: "Pour la modifier vous-même, mettez d'abord l'eau chaude intelligente en pause dans l'onglet Contrôle." },
      busy: "Envoi…", wait: "Envoyé. En attente de la confirmation de l'unité.", done: "Confirmé par l'unité.", late: "L'unité ne l'a pas encore confirmé. Vérifiez la température sur la pompe à chaleur.", released: "L'unité a confirmé {t} à {from} et est revenue à sa propre courbe à {to}. Ce n'était pas vous ? ESPAltherma peut mettre fin à une température après un certain temps. Cela se règle sur la page web d'ESPAltherma : Settings → Experimental → Release a held target after.", failed: "Il n'est pas certain que la demande soit partie. Vérifiez la température sur la pompe à chaleur.", changed: "Rien n'a été envoyé : quelque chose a changé entre-temps. Vérifiez et réessayez.", denied: "Vous ne pouvez pas modifier ceci. Demandez à un administrateur de Home Assistant." },
    it: { title: "Temperatura impostata del serbatoio", now: "L'unità scalda il serbatoio a", change: "Modifica da solo", set: "Imposta {t}", less: "1 grado in meno", more: "1 grado in più",
      restore: "Torna alla curva dell'unità", advice: "Consiglio secondo il tuo uso: {t}", range: "Da {low} a {high}.",
      by: { curve: "L'unità la calcola con la propria curva: {warm} con tempo mite, {cold} con il freddo.", curve_plain: "L'unità la calcola con la propria curva.",
        set: "Questa temperatura è stata impostata a mano.", smart: "L'acqua calda intelligente ha impostato questa temperatura per ora. Ripristina da sola la tua impostazione." },
      saved: "La tua temperatura sostituisce la curva dell'unità finché non torni indietro. L'unità la ricorda, anche dopo un blackout.", held: "La tua temperatura sostituisce la curva dell'unità finché non torni indietro. Non viene scritta nella memoria permanente dell'unità. ESPAltherma può terminarla prima: vedi Release a held target after nella sua pagina web, in Settings → Experimental.",
      smart: "L'acqua calda intelligente sceglie l'ora migliore e mantiene questa temperatura. Può anche alzarla per poco, se nelle sue impostazioni scegli un ciclo extra e attivi la sola memoria di lavoro in ESPAltherma.",
      why: { not_linked: "DCM ha trovato un controllore che può impostare la temperatura, ma non è provato che appartenga a questa pompa di calore. Collegalo a questa pompa nella scheda Controllo.", no_control: "La temperatura si può cambiare solo sulla pompa di calore. DCM non ha trovato un controllore che possa impostarla.", restoring: "L'unità sta riprendendo la propria curva. Un momento.", smart: "Per cambiarla da solo, metti prima in pausa l'acqua calda intelligente nella scheda Controllo." },
      busy: "Invio…", wait: "Inviato. In attesa della conferma dell'unità.", done: "Confermato dall'unità.", late: "L'unità non l'ha ancora confermato. Controlla la temperatura sulla pompa di calore.", released: "L'unità ha confermato {t} alle {from} ed è tornata alla propria curva alle {to}. Non l'hai fatto tu? ESPAltherma può terminare una temperatura dopo un certo tempo. Si cambia nella pagina web di ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Non è certo che sia stato inviato. Controlla la temperatura sulla pompa di calore.", changed: "Non è stato inviato nulla: nel frattempo qualcosa è cambiato. Controlla e riprova.", denied: "Non puoi modificarlo. Chiedi a un amministratore di Home Assistant." },
    de: { title: "Solltemperatur des Speichers", now: "Das Gerät heizt den Speicher auf", change: "Selbst ändern", set: "{t} einstellen", less: "1 Grad niedriger", more: "1 Grad höher",
      restore: "Zurück zur Kurve des Geräts", advice: "Rat nach Ihrem Verbrauch: {t}", range: "Von {low} bis {high}.",
      by: { curve: "Das Gerät berechnet sie mit der eigenen Kurve: {warm} bei mildem Wetter, {cold} bei Kälte.", curve_plain: "Das Gerät berechnet sie mit der eigenen Kurve.",
        set: "Diese Temperatur wurde von Hand eingestellt.", smart: "Intelligentes Warmwasser hat diese Temperatur vorübergehend eingestellt. Es stellt Ihre Einstellung selbst wieder her." },
      saved: "Ihre Temperatur ersetzt die Kurve des Geräts, bis Sie zurückkehren. Das Gerät merkt sie sich, auch nach einem Stromausfall.", held: "Ihre Temperatur ersetzt die Kurve des Geräts, bis Sie zurückkehren. Sie wird nicht im festen Speicher des Geräts abgelegt. ESPAltherma kann sie früher beenden: siehe Release a held target after auf der Webseite von ESPAltherma, unter Settings → Experimental.",
      smart: "Intelligentes Warmwasser wählt die beste Zeit und behält diese Temperatur bei. Es kann sie auch kurz erhöhen, wenn Sie in seinen Einstellungen einen zusätzlichen Lauf wählen und in ESPAltherma nur den Arbeitsspeicher nutzen.",
      why: { not_linked: "DCM hat einen Regler gefunden, der die Temperatur einstellen kann, aber es ist nicht belegt, dass er zu dieser Wärmepumpe gehört. Verknüpfen Sie ihn im Tab Steuerung.", no_control: "Die Temperatur lässt sich nur an der Wärmepumpe selbst ändern. DCM hat hier keinen Regler gefunden, der sie einstellen darf.", restoring: "Das Gerät erhält seine eigene Kurve zurück. Einen Moment.", smart: "Um sie selbst zu ändern, pausieren Sie zuerst Intelligentes Warmwasser im Tab Steuerung." },
      busy: "Wird gesendet…", wait: "Gesendet. Warten auf die Bestätigung des Geräts.", done: "Vom Gerät bestätigt.", late: "Das Gerät hat es noch nicht bestätigt. Prüfen Sie die Temperatur an der Wärmepumpe.", released: "Das Gerät hat {t} um {from} bestätigt und ist um {to} zu seiner eigenen Kurve zurückgekehrt. Waren Sie das nicht? ESPAltherma kann eine Temperatur nach einiger Zeit beenden. Das ändern Sie auf der Webseite von ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Es ist nicht sicher, dass dies gesendet wurde. Prüfen Sie die Temperatur an der Wärmepumpe.", changed: "Es wurde nichts gesendet: Inzwischen hat sich etwas geändert. Schauen Sie erneut und versuchen Sie es noch einmal.", denied: "Sie dürfen dies nicht ändern. Fragen Sie einen Administrator von Home Assistant." },
  };

  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const facts = (m) => m.hw?.attributes?.tank_target || null;
  const scope = (m) => {
    const d = facts(m);
    return JSON.stringify([m.hwEntry, m.hass?.user?.id, m.hass?.user?.is_admin, d?.entity, d?.route]);
  };
  const canEdit = (m) => !!m.hwEntry && m.hass?.connected !== false && !!m.hass?.user;
  const local = (m, ui) => ui?.scope === scope(m) ? ui : null;
  const deg = (v, lang) => Number(v).toLocaleString(lang, { maximumFractionDigits: 1 }) + " °C";

  /* The value the buttons work on: what the user chose, else what the unit has now. */
  function draft(d, ui) {
    const wanted = ui?.entity === d.entity ? num(ui?.value) : null;
    const start = wanted ?? num(d.target_c) ?? d.min;
    return Math.min(d.max, Math.max(d.min, d.min + Math.round((start - d.min) / d.step) * d.step));
  }

  /* DCM compares the unit's own readings with the request. The card never concludes that itself. */
  function progress(d, ui) {
    const mine = ui && ui.entity === d.entity ? ui : null, known = d.request;
    if (mine?.busy) return "busy";
    if (mine?.error && !(known && known.at > mine.after && ["done", "released"].includes(known.state))) return mine.error;
    if (mine?.sent && !(known && known.at >= mine.sent)) return "wait";
    return known && ["wait", "done", "late", "released"].includes(known.state) ? known.state : null;
  }

  function render(m, disclosure = () => "") {
    const d = facts(m), L = WORDS[m.lang] || WORDS.en, E = P.model.esc, fill = P.model.fill, ui = local(m, m.tankTarget);
    if (!d || (num(d.target_c) === null && !d.entity)) return "";
    const t = (v) => deg(v, m.lang), curve = Array.isArray(d.curve) && d.curve.every((v) => num(v) !== null) ? d.curve : null;
    const by = d.by === "curve" ? (curve ? fill(L.by.curve, { warm: t(curve[0]), cold: t(curve[1]) }) : L.by.curve_plain) : L.by[d.by];
    let html = `<section class="hw-goal" aria-label="${E(L.title)}"><div class="hw-goal-head"><div><h4>${E(L.title)}</h4><small>${E(L.now)}</small></div>`
      + `<b class="hw-goal-now">${num(d.target_c) === null ? "—" : E(t(d.target_c))}</b></div>` + (by ? `<p>${E(by)}</p>` : "");
    const state = progress(d, ui), r = d.request || {}, hour = (ts) => (num(ts) === null || !m.hhmm ? "—" : m.hhmm(ts));
    const said = { t: num(r.value) === null ? "—" : t(r.value), from: hour(r.confirmed), to: hour(r.released) };
    const status = state ? `<p class="hw-goal-status is-${state}" role="status">${E(fill(L[state], said))}</p>` : "";
    if (d.reason || !d.entity) return html + `<p class="muted">${E(L.why[d.reason] || L.why.no_control)}</p>${status}</section>`;
    if (!canEdit(m)) return html + `${status}</section>`;
    const value = draft(d, ui), off = ui?.busy ? " disabled" : "";
    const advice = num(m.hw.attributes.setpoint_advice?.advice?.setpoint_c);
    const button = (act, label, extra = "", cls = "") => `<button type="button" class="btn${cls}" data-hw-target="${act}" data-entry="${E(m.hwEntry || "")}"${extra}${off}>${E(label)}</button>`;
    html += status + `<details ${disclosure("target")}><summary>${E(L.change)}</summary><div class="hw-goal-pick">`
      + `<button type="button" class="btn" data-hw-target="less" aria-label="${E(L.less)}"${value <= d.min ? " disabled" : off}>−</button>`
      + `<output aria-live="polite">${E(t(value))}</output>`
      + `<button type="button" class="btn" data-hw-target="more" aria-label="${E(L.more)}"${value >= d.max ? " disabled" : off}>+</button>`
      + button("set", fill(L.set, { t: t(value) }), d.by === "set" && num(d.target_c) !== null && Math.abs(value - d.target_c) < 0.6 ? " disabled" : "", " pri") + `</div>`
      + (advice !== null && advice >= d.min && advice <= d.max && advice !== value ? button("advice", fill(L.advice, { t: t(advice) }), ` data-value="${advice}"`) : "")
      + (d.restore ? button("restore", L.restore) : "")
      + `<p class="muted">${E(fill(L.range, { low: t(d.min), high: t(d.max) }))}${d.route === "espaltherma" ? " " + E(d.saved === false ? L.held : L.saved) : ""}</p>`
      + `<p class="muted">${E(L.smart)}</p></details>`;
    return html + "</section>";
  }

  /* The short line inside the tank panel. */
  function line(m) {
    const d = facts(m), L = WORDS[m.lang] || WORDS.en;
    return d && num(d.target_c) !== null ? `<div class="hw-goal-line">${P.model.esc(L.title)} · <b>${P.model.esc(deg(d.target_c, m.lang))}</b></div>` : "";
  }

  function click(card, el) {
    const act = el.getAttribute("data-hw-target");
    if (!act) return false;
    const m = card._m, d = m && facts(m), ui = m && local(m, card._ui.tankTarget);
    if (el.disabled || !d || d.reason || !d.entity || ui?.busy || !canEdit(m)) return true;
    const key = scope(m), value = draft(d, ui);
    const current = () => card.isConnected && card._m && scope(card._m) === key && canEdit(card._m)
      && card._hass?.connected !== false && !!card._hass?.user && card._hass.user.id === m.hass?.user?.id
      && card._hass.user.is_admin === m.hass?.user?.is_admin;
    const keep = (patch) => { const next = { scope: key, entity: d.entity, value, ...patch }; card._ui.tankTarget = next; card._draw(true); return next; };
    if (act === "less" || act === "more") keep({ value: Math.min(d.max, Math.max(d.min, value + (act === "more" ? d.step : -d.step))) });
    else if (act === "advice") keep({ value: Number(el.getAttribute("data-value")) });
    else if (act === "set" || act === "restore") {
      /* What the user saw goes along: DCM refuses when another control, owner or way back applies by now. */
      const after = num(d.request?.at) ?? 0, seen = { type: COMMAND, entry_id: el.getAttribute("data-entry"), route: d.route, entity: d.entity, by: d.by };
      if (seen.entry_id !== m.hwEntry || (act === "restore" && !d.restore)) return true;
      const pending = keep({ busy: true });
      const matching = () => current() && card._ui.tankTarget === pending;
      Promise.resolve().then(async () => {
        if (!matching()) return;
        const live = facts(card._m);
        if (live.reason || live.by !== d.by || (act === "restore" && live.restore !== d.restore)) {
          keep({ after, error: "changed" }); return;
        }
        const r = await card._hass.callWS({ ...seen, ...(act === "restore" ? { restore: d.restore } : { value }) });
        if (matching()) keep({ sent: num(r?.at) ?? 0 });
      }).catch((e) => { if (matching()) keep({ after, error: { changed: "changed", unauthorized: "denied" }[e?.code] || "failed" }); })
        .finally(() => { if (card._ui.tankTarget === pending) { card._ui.tankTarget = null; card._draw(true); } });
    }
    return true;
  }

  const style = `
    .hw-goal{min-width:0;margin:12px 0;padding:14px;border:1px solid var(--divider-color,#8884);border-radius:16px;background:var(--secondary-background-color)}
    .hw-goal h4,.hw-goal p{margin:0 0 5px}.hw-goal small{color:var(--secondary-text-color)}
    .hw-goal-head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:4px 12px;margin-bottom:6px}
    .hw-goal-now{font-size:1.7em;font-variant-numeric:tabular-nums;white-space:nowrap}
    .hw-goal summary{cursor:pointer;min-height:44px;display:flex;align-items:center;font-weight:600}
    .hw-goal summary::before{content:"＋";margin-right:8px}.hw-goal details[open] summary::before{content:"−"}
    .hw-goal-pick{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:8px}.hw-goal .btn{margin:0 8px 8px 0;white-space:normal;min-height:44px;min-width:44px}
    .hw-goal-pick .btn{margin:0}.hw-goal-pick output{min-width:4.2em;text-align:center;font-size:1.25em;font-weight:700;font-variant-numeric:tabular-nums}
    .hw-goal-status{font-weight:700}.hw-goal-status.is-failed,.hw-goal-status.is-denied,.hw-goal-status.is-changed,.hw-goal-status.is-late{color:var(--error-color,#b3261e)}
    .hw-goal-status.is-released{padding-left:10px;border-left:4px solid var(--warning-color,#d98a00);font-weight:600}
    .hw-goal-line{margin:2px 0 4px;font-size:.95em}`;

  P.target = { render, line, click, style, WORDS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
