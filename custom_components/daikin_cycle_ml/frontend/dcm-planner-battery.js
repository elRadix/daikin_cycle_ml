/* Native read-only Battery tonight comparison. Never dispatches a service. */
(function () {
  "use strict";
  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const text = {
    en: ["Battery tonight", "Illustrative charge-only comparison", "Configured target (not inverter schedule)", "Alternative before sun", "Minimum reserve", "Grid charging", "PV charging", "Estimated energy-cost difference", "Charging intervals", "No grid charging in this scenario", "Both scenarios finish with the same stored energy. Heat and hot-water schedules are unchanged. Historical household load includes EV use, not future EV reservations. Discharge, battery wear and quarter-hour demand charges are not modeled. Advice only; no inverter commands.", "Modeled hourly import limit", "Comparison unavailable", "Set the minimum reserve and charge efficiency under Settings → Solar and battery.", "Waiting for a complete learned household profile and matching battery source.", "A fresh battery SoC, configured capacity and observed charge power are required.", "Check after dusk when the current battery charge and complete overnight intervals are known.", "Future import prices are incomplete or not verified.", "A complete fresh PV forecast is required.", "A complete heating forecast with measured COP is required.", "Native hot-water demand is not verified for this period.", "The target cannot be reached with the available charging power and intervals.", "The current charge or configured reserve is outside the comparison limits.", "Confirm the feed-in tariff before comparing energy costs.", "The forecast is incomplete or invalid.", "Waiting for a refreshed comparison.", "Current charge"],
    nl: ["Batterij vannacht", "Indicatieve vergelijking, alleen laden", "Ingesteld doel (geen omvormerschema)", "Alternatief vóór zon", "Minimale reserve", "Laden via net", "Laden via PV", "Geschat verschil energiekosten", "Laadmomenten", "Geen netladen in dit scenario", "Beide scenario’s eindigen met evenveel opgeslagen energie. De verwarming en het warmwaterschema blijven ongewijzigd. Historisch huishoudelijk verbruik omvat EV-gebruik, niet toekomstige EV-reserveringen. Ontladen, batterijslijtage en kwartierpiekkosten worden niet gemodelleerd. Alleen advies; geen omvormercommando’s.", "Gemodelleerde afnamelimiet per uur", "Vergelijking niet beschikbaar", "Stel de minimale reserve en het laadrendement in via Instellingen → Zon en batterij.", "Wacht op een volledig geleerd huishoudprofiel en bijbehorende batterijbron.", "Actuele batterijlading, ingestelde capaciteit en gemeten laadvermogen zijn nodig.", "Kijk na zonsondergang, wanneer de batterijlading en volledige nachtelijke tijdvakken bekend zijn.", "Toekomstige afnameprijzen zijn onvolledig of niet geverifieerd.", "Een volledige actuele PV-voorspelling is nodig.", "Een volledige verwarmingsprognose met gemeten COP is nodig.", "De warmwatervraag volgens het eigen schema is niet geverifieerd.", "Het doel is niet haalbaar met het beschikbare laadvermogen en de tijdvakken.", "De actuele lading of ingestelde reserve valt buiten de vergelijkingsgrenzen.", "Bevestig het teruglevertarief om energiekosten te vergelijken.", "De voorspelling is onvolledig of ongeldig.", "Wachten op een bijgewerkte vergelijking.", "Huidige lading"],
    fr: ["Batterie cette nuit", "Comparaison indicative, charge uniquement", "Cible configurée (pas le programme de l’onduleur)", "Alternative avant le soleil", "Réserve minimale", "Charge réseau", "Charge PV", "Écart estimé de coût énergétique", "Créneaux de charge", "Pas de charge réseau dans ce scénario", "Les deux scénarios terminent avec la même énergie stockée. Les programmes de chauffage et d’eau chaude restent inchangés. La consommation domestique historique inclut les VE, pas leurs réservations futures. Décharge, usure et coûts de pointe au quart d’heure ne sont pas modélisés. Conseil uniquement ; aucune commande de l’onduleur.", "Limite horaire d’importation modélisée", "Comparaison indisponible", "Renseignez la réserve minimale et le rendement de charge dans Réglages → Solaire et batterie.", "En attente d’un profil domestique complet et de la source batterie correspondante.", "Une charge récente, une capacité configurée et une puissance de charge observée sont nécessaires.", "Consultez après le coucher du soleil, lorsque la charge actuelle et les créneaux nocturnes complets sont connus.", "Les tarifs futurs sont incomplets ou non vérifiés.", "Une prévision PV complète et récente est nécessaire.", "Une prévision de chauffage complète avec COP mesuré est nécessaire.", "La demande d’eau chaude native n’est pas vérifiée pour cette période.", "La cible est inaccessible avec la puissance et les créneaux disponibles.", "La charge actuelle ou la réserve configurée est hors limites.", "Confirmez le tarif de réinjection avant de comparer les coûts.", "Prévision incomplète ou invalide.", "En attente d’une comparaison actualisée.", "Charge actuelle"],
    it: ["Batteria stanotte", "Confronto indicativo, solo ricarica", "Obiettivo configurato (non il programma inverter)", "Alternativa prima del sole", "Riserva minima", "Ricarica da rete", "Ricarica FV", "Differenza stimata dei costi energetici", "Intervalli di ricarica", "Nessuna ricarica da rete in questo scenario", "Entrambi gli scenari terminano con la stessa energia accumulata. Riscaldamento e acqua calda restano invariati. Il consumo domestico storico include i veicoli elettrici, non le loro prenotazioni future. Scarica, usura e costi di picco al quarto d’ora non sono modellati. Solo consiglio; nessun comando inverter.", "Limite orario di prelievo modellato", "Confronto non disponibile", "Imposta riserva minima ed efficienza in Impostazioni → Solare e batteria.", "Attesa di un profilo domestico completo e della corrispondente sorgente batteria.", "Servono carica recente, capacità configurata e potenza di carica osservata.", "Controlla dopo il tramonto, quando carica attuale e intervalli notturni completi sono noti.", "Tariffe future incomplete o non verificate.", "Serve una previsione FV completa e aggiornata.", "Serve una previsione di riscaldamento completa con COP misurato.", "Domanda di acqua calda nativa non verificata per questo periodo.", "L’obiettivo non è raggiungibile con potenza e intervalli disponibili.", "Carica attuale o riserva configurata fuori dai limiti.", "Conferma la tariffa di immissione prima del confronto dei costi.", "Previsione incompleta o non valida.", "In attesa di un confronto aggiornato.", "Carica attuale"],
    de: ["Batterie heute Nacht", "Beispielvergleich, nur Laden", "Konfiguriertes Ziel (kein Wechselrichterzeitplan)", "Alternative vor Sonne", "Mindestreserve", "Netzladung", "PV-Ladung", "Geschätzte Energiekostendifferenz", "Ladeintervalle", "Keine Netzladung in diesem Szenario", "Beide Szenarien enden mit gleicher gespeicherter Energie. Heiz- und Warmwasserzeitpläne bleiben unverändert. Historischer Haushaltsverbrauch enthält E-Auto-Nutzung, aber keine künftigen Ladebuchungen. Entladung, Batterieverschleiß und Viertelstunden-Spitzenkosten sind nicht modelliert. Nur Beratung; keine Wechselrichterbefehle.", "Modellierte stündliche Bezugslimitierung", "Vergleich nicht verfügbar", "Mindestreserve und Ladewirkungsgrad unter Einstellungen → Solar und Batterie eintragen.", "Vollständiges gelerntes Haushaltsprofil und zugehörige Batteriequelle fehlen noch.", "Aktueller Ladestand, konfigurierte Kapazität und beobachtete Ladeleistung erforderlich.", "Nach Sonnenuntergang prüfen, wenn der aktuelle Ladestand und vollständige Nachtintervalle bekannt sind.", "Künftige Bezugspreise sind unvollständig oder nicht bestätigt.", "Vollständige aktuelle PV-Prognose erforderlich.", "Vollständige Heizprognose mit gemessener Leistungszahl erforderlich.", "Warmwasserbedarf des Geräts in diesem Zeitraum nicht bestätigt.", "Ziel mit verfügbarer Ladeleistung und Intervallen nicht erreichbar.", "Aktueller Ladestand oder Reserve außerhalb der Vergleichsgrenzen.", "Einspeisetarif vor dem Kostenvergleich bestätigen.", "Vorhersage unvollständig oder ungültig.", "Aktualisierter Vergleich wird erwartet.", "Aktueller Ladestand"],
    pl: ["Akumulator dziś w nocy", "Porównanie orientacyjne, tylko ładowanie", "Cel konfiguracji (nie harmonogram falownika)", "Alternatywa przed słońcem", "Minimalna rezerwa", "Ładowanie z sieci", "Ładowanie z PV", "Szacowana różnica kosztów energii", "Przedziały ładowania", "Brak ładowania z sieci w tym scenariuszu", "Oba scenariusze kończą się z taką samą ilością energii. Harmonogram ogrzewania i ciepłej wody nie zmienia się. Zużycie historyczne domu obejmuje samochód elektryczny, nie jego przyszłe rezerwacje. Nie modelujemy rozładowania, zużycia akumulatora ani kosztów szczytu kwartalnego. Tylko porada; bez poleceń falownika.", "Modelowany godzinowy limit poboru", "Porównanie niedostępne", "Ustaw minimalną rezerwę i sprawność w Ustawienia → Słońce i akumulator.", "Oczekiwanie na kompletny profil domu i zgodne źródło akumulatora.", "Wymagany aktualny stan, skonfigurowana pojemność i zaobserwowana moc ładowania.", "Sprawdź po zachodzie słońca, gdy znany jest aktualny stan i pełne przedziały nocne.", "Przyszłe ceny zakupu są niepełne lub niezweryfikowane.", "Wymagana pełna aktualna prognoza PV.", "Wymagana pełna prognoza ogrzewania z mierzonym COP.", "Zapotrzebowanie na ciepłą wodę w tym okresie niezweryfikowane.", "Cel nieosiągalny przy dostępnej mocy i przedziałach.", "Aktualny stan lub skonfigurowana rezerwa poza zakresem.", "Potwierdź taryfę oddawania przed porównaniem kosztów.", "Prognoza niepełna lub nieprawidłowa.", "Oczekiwanie na zaktualizowane porównanie.", "Aktualny stan naładowania"]
  };
  const journalText = {
    en: ["Input forecast check", "Awaiting measured hours", "No complete comparison yet", "Source changed", "Missing observations", "PV mean absolute error", "Load mean absolute error", "Checks inputs only, not realized savings."],
    nl: ["Controle van invoerprognoses", "Wachten op gemeten uren", "Nog geen volledige vergelijking", "Bron gewijzigd", "Metingen ontbreken", "Gemiddelde absolute PV-fout", "Gemiddelde absolute verbruiksfout", "Controleert alleen invoer, geen gerealiseerde besparing."],
    fr: ["Contrôle des prévisions d’entrée", "En attente des heures mesurées", "Pas encore de comparaison complète", "Source modifiée", "Observations manquantes", "Erreur absolue moyenne PV", "Erreur absolue moyenne de charge", "Contrôle des entrées uniquement, pas des économies réelles."],
    it: ["Verifica delle previsioni di ingresso", "In attesa delle ore misurate", "Confronto completo non disponibile", "Sorgente cambiata", "Osservazioni mancanti", "Errore assoluto medio FV", "Errore assoluto medio del carico", "Verifica solo gli ingressi, non il risparmio reale."],
    de: ["Prüfung der Eingabeprognosen", "Warte auf gemessene Stunden", "Noch kein vollständiger Vergleich", "Quelle geändert", "Messwerte fehlen", "Mittlerer absoluter PV-Fehler", "Mittlerer absoluter Lastfehler", "Prüft nur Eingaben, keine tatsächliche Einsparung."],
    pl: ["Kontrola prognoz wejściowych", "Oczekiwanie na zmierzone godziny", "Brak pełnego porównania", "Źródło zmienione", "Brak pomiarów", "Średni błąd bezwzględny PV", "Średni błąd bezwzględny zużycia", "Kontrola tylko danych wejściowych, nie rzeczywistych oszczędności."]
  };
  const allocation = {
    en: ["Hourly energy allocation", "Household incl. historical EV", "Space heating", "Hot water", "Direct PV", "Grid import", "Export", "Same final stock by", "Observed charging power"],
    nl: ["Energieverdeling per uur", "Huishouden incl. historisch EV-gebruik", "Verwarming", "Warm water", "Directe PV", "Netafname", "Teruglevering", "Gelijke eindvoorraad om", "Gemeten laadvermogen"],
    fr: ["Répartition horaire de l’énergie", "Ménage incluant l’historique VE", "Chauffage", "Eau chaude", "PV direct", "Import réseau", "Réinjection", "Même stock final à", "Puissance de charge observée"],
    it: ["Ripartizione energetica oraria", "Casa incl. storico veicolo elettrico", "Riscaldamento", "Acqua calda", "FV diretto", "Prelievo di rete", "Immissione", "Stessa energia finale alle", "Potenza di ricarica osservata"],
    de: ["Stündliche Energieverteilung", "Haushalt inkl. bisheriger E-Auto-Nutzung", "Raumheizung", "Warmwasser", "Direkte PV-Nutzung", "Netzbezug", "Einspeisung", "Gleicher Endbestand um", "Beobachtete Ladeleistung"],
    pl: ["Godzinowy podział energii", "Dom wraz z historycznym użyciem EV", "Ogrzewanie", "Ciepła woda", "PV bezpośrednio", "Pobór z sieci", "Oddawanie", "Taka sama energia końcowa o", "Zaobserwowana moc ładowania"]
  };
  const overlap = {
    en: "Space heating and native hot-water recovery share a compressor; concurrent demand cannot yet be reliably allocated.",
    nl: "Verwarming en warmwaterbereiding gebruiken dezelfde compressor; de gelijktijdige vraag kan nog niet betrouwbaar worden verdeeld.",
    fr: "Le chauffage et l’eau chaude partagent un compresseur ; les demandes simultanées ne peuvent pas encore être réparties de manière fiable.",
    it: "Riscaldamento e acqua calda condividono un compressore; la domanda simultanea non può ancora essere ripartita in modo affidabile.",
    de: "Raumheizung und Warmwasser teilen sich einen Verdichter; der gleichzeitige Bedarf kann noch nicht zuverlässig zugeordnet werden.",
    pl: "Ogrzewanie i ciepła woda korzystają ze wspólnej sprężarki; jednoczesnego zapotrzebowania nie można jeszcze wiarygodnie rozdzielić."
  };
  const reasons = ["configuration", "profile", "battery", "night", "price", "pv", "heat", "water", "unreachable", "reserve", "export_price", "inputs", "expired"];
  const n = v => typeof v === "number" && Number.isFinite(v) ? v : null;
  function receipt(m, a) {
    const r = a.forecast_receipt;
    if (!r) return "";
    const T = journalText[m.lang] || journalText.en, esc = P.model.esc;
    let h = `<h4 class="sect">${esc(T[0])}</h4>`;
    if (r.pending > 0) h += `<div class="muted">${esc(T[1])} (${esc(r.pending)})</div>`;
    const last = r.last;
    if (last?.status === "scored" && n(last.pv_mae_kwh) !== null && n(last.load_mae_kwh) !== null) {
      h += `<div class="muted">${esc(last.night)} · ${esc(last.hours)} h</div>`
        + `<div class="row"><span>${esc(T[5])}</span><b>${esc(P.model.fmt(last.pv_mae_kwh, 2, m.lang))} kWh/h</b></div>`
        + `<div class="row"><span>${esc(T[6])}</span><b>${esc(P.model.fmt(last.load_mae_kwh, 2, m.lang))} kWh/h</b></div>`;
    } else h += `<div class="muted">${esc(last?.status === "source_changed" ? T[3] : last?.status === "incomplete" ? T[4] : T[2])}</div>`;
    return h + `<div class="muted">${esc(T[7])}</div>`;
  }
  function render(m) {
    const a = m.planAttributes?.battery_advice;
    if (!a) return "";
    const T = text[m.lang] || text.en, esc = P.model.esc;
    let h = `<section aria-label="${esc(T[0])}"><h3 class="sect">${esc(T[0])}</h3>`;
    const stale = a.status === "estimated" && (n(a.valid_until) === null || n(a.issued_ts) === null || n(m.waterClock) === null || m.waterClock < a.issued_ts || m.waterClock >= a.valid_until || m.hass?.connected === false || a.currency !== m.hass?.config?.currency);
    if (a.status !== "estimated" || stale) {
      const idx = reasons.indexOf(stale ? "expired" : a.reason);
      return h + `<div class="note">${esc(T[12])} · ${esc(!stale && a.reason === "water_overlap" ? (overlap[m.lang] || overlap.en) : T[13 + (idx < 0 ? 11 : idx)])}</div><div class="muted">${esc(T[10])}</div>` + receipt(m, a) + "</section>";
    }
    const fmt = (v, suffix) => n(v) === null ? "—" : P.model.fmt(v, 1, m.lang) + suffix;
    const cash = n(a.energy_cost_difference) === null ? "—" : m.cash(a.energy_cost_difference);
    const row = (label, val) => `<div class="row"><span>${esc(label)}</span><b>${esc(val)}</b></div>`;
    const pair = key => `${fmt(a.baseline?.[key], " kWh")} → ${fmt(a.proposed?.[key], " kWh")}`;
    h += `<div class="note">${esc(T[1])}</div>` + row(T[26], fmt(a.current_soc, " %")) + row(T[2], fmt(a.target_soc, " %"))
      + row(T[3], fmt(a.proposed_soc, " %")) + row(T[4], fmt(a.reserve_soc, " %")) + row(T[5], pair("grid_charge_kwh"))
      + row(T[6], pair("pv_charge_kwh")) + row(T[7], cash);
    if (n(a.capacity_limit_kw) !== null) h += row(T[11], fmt(a.capacity_limit_kw, " kW"));
    const window = Array.isArray(a.proposed?.window) ? a.proposed.window : [];
    const Z = allocation[m.lang] || allocation.en;
    const clockOptions = {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "shortOffset"};
    let clock;
    try { clock = new Intl.DateTimeFormat(m.lang, {...clockOptions, timeZone: m.hass.config.time_zone}); }
    catch (_) { clock = new Intl.DateTimeFormat(m.lang, clockOptions); }
    const time = ts => n(ts) !== null && Math.abs(ts) <= 8640000000000 ? clock.format(ts * 1000) : "—";
    h += row(Z[7], time(a.end)) + row(Z[8], fmt(a.charge_power_kw, " kW"));
    h += `<h4 class="sect">${esc(T[8])}</h4>` + (window.length ? window.map(w => row(`${time(w.start)} – ${time(w.end)}`, fmt(w.kwh, " kWh"))).join("") : `<div class="muted">${esc(T[9])}</div>`);
    const slots = Array.isArray(a.proposed?.rows) ? a.proposed.rows : [];
    if (slots.length) h += `<details><summary>${esc(Z[0])}</summary>` + slots.map(s =>
      `<h4 class="sect">${esc(time(s.start))} – ${esc(time(s.end))}</h4>`
      + row(Z[1], fmt(s.house_kwh, " kWh")) + row(Z[2], fmt(s.heat_kwh, " kWh")) + row(Z[3], fmt(s.water_kwh, " kWh"))
      + row(Z[4], fmt(s.pv_direct_kwh, " kWh")) + row(T[6], fmt(s.pv_charge_kwh, " kWh"))
      + row(Z[5], fmt(s.grid_import_kwh, " kWh")) + row(Z[6], fmt(s.export_kwh, " kWh"))).join("") + `</details>`;
    return h + `<div class="muted">${esc(T[10])}</div>` + receipt(m, a) + "</section>";
  }
  P.batteryAdvice = {render};
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
