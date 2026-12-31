/*
 * Daikin Cycle ML — Efficiency card: the two-point heating curve (#660, #1572).
 * Part of custom:daikin-efficiency-card (see daikin-efficiency-card.js).
 * A graph laid out like the Daikin controller, what to set there, and why.
 * Data: heating_curve_advice.curve_2pt (engine/curve_2pt.py). Pure strings.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: { estimate: "Model estimate — not an instruction to change the curve", extrapolation: "Outside measured weather; physical confirmation is missing.", hold: "The live advice and the learned curve are not aligned or live evidence is missing. Keep the current setting until checked.", observed: "On {k} of {n} days the room was within 0.5° of {t}; on those days water was {a} to {b}.", fitError: "Fit RMS water-temperature error on {n} days: {e}; not a room-temperature forecast.", title: "Your curve on the Daikin", note: "Laid out like the controller: outdoor temperature along the bottom, water temperature on the left.",
      unit: "In the unit now", adv: "Advice", now: "Now {o} outside → {w} water", set: "What to set", cold: "Cold point", mild: "Mild point",
      out: "Outdoor", water: "Water", same: "keep", up: "{n}° warmer", down: "{n}° cooler", field: "Setting",
      how: ["Too cold indoors when it freezes: raise the cold point.", "Too cold indoors in mild weather: raise the mild point.", "Too warm: lower that same point. Change 1° at a time and wait two days."],
      conf: { measured: "measured", interpolated: "between your measured days", extrapolated: "outside your measured weather" },
      why: { days: "On your days {a} to {b} water kept the room close to {t}. The advice follows those days.", heat_model: "Worked out from your home's heat loss and measured days, for a room of {t}.", measured: "Worked out from the heat your home used, for a room of {t}." },
      gap: "The water usually ends up {g} below the curve in the unit; the advice allows for that.",
      min: "{v} is the lowest water temperature set in the unit.", max: "{v} is the highest water temperature set in the unit.",
      fixed: "The heat pump runs a fixed water temperature now, so it does not follow this curve.", last_read: "The curve in the unit cannot be checked now. These are the last points read.",
      pair: "A P1/P2 bridge was found, but it is not confirmed for this heat pump. Choose a P1/P2 connection in the Planner card to read the curve from the unit.",
      unread: "The curve in the unit is not read. Compare the advice with the curve on your controller.", off: "Outside the graph", acc: "Checked against your {n} days: usually within {e}.",
      f_open: "Fill in the curve from your controller", f_edit: "Change the curve you filled in", f_note: "Take the space heating curve, not the one with the tank (hot water). Only kept for this graph and the advice; nothing is sent to the heat pump.", f_save: "Save", f_del: "Remove", f_ok: "Saved. The advice is updated.", f_gone: "Removed.", f_busy: "Saving…", f_bad: "Fill in all four numbers. The cold point has the lower outdoor temperature and the warmer water.", f_err: "Not saved: {msg}" },
    pl: { estimate: "Szacunek modelu — nie polecenie zmiany", extrapolation: "Poza zmierzoną pogodą; brak potwierdzenia fizycznego.", hold: "Bieżące zalecenie i wyuczona krzywa są niespójne lub brakuje danych. Zachowaj ustawienie do weryfikacji.", observed: "Przez {k} z {n} dni pokój był w granicach 0,5° od {t}; woda miała {a}–{b}.", fitError: "Błąd RMS dopasowania temperatury wody dla {n} dni: {e}; nie prognoza temperatury pokoju.", title: "Twoja krzywa w sterowniku Daikin", note: "Układ jak w sterowniku: na dole temperatura zewnętrzna, po lewej temperatura wody.",
      unit: "Teraz w urządzeniu", adv: "Zalecenie", now: "Teraz {o} na zewnątrz → woda {w}", set: "Co ustawić", cold: "Punkt zimny", mild: "Punkt łagodny",
      out: "Na zewnątrz", water: "Woda", same: "bez zmian", up: "o {n}° cieplej", down: "o {n}° chłodniej", field: "Ustawienie",
      how: ["Za zimno w domu podczas mrozu: podnieś punkt zimny.", "Za zimno w domu przy łagodnej pogodzie: podnieś punkt łagodny.", "Za ciepło: obniż ten sam punkt. Zmieniaj po 1° i odczekaj dwa dni."],
      conf: { measured: "zmierzone", interpolated: "między zmierzonymi dniami", extrapolated: "poza zmierzoną pogodą" },
      why: { days: "W Twoje dni woda od {a} do {b} utrzymywała pomieszczenie blisko {t}. Zalecenie opiera się na tych dniach.", heat_model: "Obliczone ze strat ciepła domu i zmierzonych dni, dla pomieszczenia {t}.", measured: "Obliczone z ciepła zużytego przez dom, dla pomieszczenia {t}." },
      gap: "Woda ma zwykle temperaturę o {g} niższą niż krzywa w urządzeniu; zalecenie to uwzględnia.",
      min: "{v} to najniższa temperatura wody ustawiona w urządzeniu.", max: "{v} to najwyższa temperatura wody ustawiona w urządzeniu.",
      fixed: "Pompa ciepła pracuje teraz ze stałą temperaturą wody, więc nie korzysta z tej krzywej.", last_read: "Nie można teraz sprawdzić krzywej w urządzeniu. To ostatnio odczytane punkty.",
      pair: "Znaleziono mostek P1/P2, ale nie potwierdzono, że należy do tej pompy ciepła. Wybierz połączenie P1/P2 w karcie Planner, aby odczytać krzywą z urządzenia.",
      unread: "Krzywa w urządzeniu nie jest odczytywana. Porównaj zalecenie z krzywą w swoim sterowniku.", off: "Poza wykresem", acc: "Sprawdzone na Twoich {n} dniach: zwykle z dokładnością do {e}.",
      f_open: "Wpisz krzywą ze swojego sterownika", f_edit: "Zmień wpisaną krzywą", f_note: "Użyj krzywej ogrzewania pomieszczeń, a nie krzywej z zasobnikiem (CWU). Służy tylko do tego wykresu i zalecenia; nic nie jest wysyłane do pompy ciepła.", f_save: "Zapisz", f_del: "Usuń", f_ok: "Zapisano. Zalecenie zostało zaktualizowane.", f_gone: "Usunięto.", f_busy: "Zapisywanie…", f_bad: "Wypełnij wszystkie cztery pola. Punkt zimny ma niższą temperaturę zewnętrzną i cieplejszą wodę.", f_err: "Nie zapisano: {msg}" },
    nl: { estimate: "Modelindicatie — geen wijzigingsadvies", extrapolation: "Buiten het gemeten weer; fysieke bevestiging ontbreekt.", hold: "Het actuele advies en de geleerde stooklijn stemmen niet overeen of actuele gegevens ontbreken. Behoud de instelling tot dit is gecontroleerd.", observed: "Op {k} van {n} dagen lag de kamer binnen 0,5° van {t}; op die dagen was het water {a} tot {b}.", fitError: "RMS-fitfout van de watertemperatuur op {n} dagen: {e}; geen voorspelling van de kamertemperatuur.", title: "Je stooklijn op de Daikin", note: "Ingedeeld zoals op de bediening: buitentemperatuur onderaan, watertemperatuur links.",
      unit: "Nu in de unit", adv: "Advies", now: "Nu {o} buiten → {w} water", set: "Wat stel je in", cold: "Koude punt", mild: "Zachte punt",
      out: "Buiten", water: "Water", same: "zo laten", up: "{n}° warmer", down: "{n}° koeler", field: "Instelling",
      how: ["Binnen te koud als het vriest: verhoog het koude punt.", "Binnen te koud bij zacht weer: verhoog het zachte punt.", "Te warm: verlaag datzelfde punt. Wijzig 1° per keer en wacht twee dagen."],
      conf: { measured: "gemeten", interpolated: "tussen je gemeten dagen", extrapolated: "buiten je gemeten weer" },
      why: { days: "Op jouw dagen hield water van {a} tot {b} de kamer rond {t}. Het advies volgt die dagen.", heat_model: "Berekend uit het warmteverlies van je huis en je gemeten dagen, voor een kamer van {t}.", measured: "Berekend uit de warmte die je huis gebruikte, voor een kamer van {t}." },
      gap: "Het water blijft meestal {g} onder de lijn in de unit; daar houdt het advies rekening mee.",
      min: "{v} is de laagste watertemperatuur die in de unit staat.", max: "{v} is de hoogste watertemperatuur die in de unit staat.",
      fixed: "De warmtepomp draait nu op een vaste watertemperatuur en volgt deze lijn dus niet.", last_read: "De lijn in de unit is nu niet te controleren. Dit zijn de laatst gelezen punten.",
      pair: "Er is een P1/P2-bridge gevonden, maar die is niet bevestigd voor deze warmtepomp. Kies een P1/P2-verbinding in de Planner-kaart om de lijn uit de unit te lezen.",
      unread: "De stooklijn in de unit is niet uitgelezen. Vergelijk het advies met de lijn op je bediening.", off: "Buiten de grafiek", acc: "Nagerekend op jouw {n} dagen: meestal binnen {e}.",
      f_open: "Vul de lijn van je bediening in", f_edit: "Ingevulde lijn wijzigen", f_note: "Neem de lijn van de verwarming, niet die met de tank (warm water). Alleen bewaard voor deze grafiek en het advies; er gaat niets naar de warmtepomp.", f_save: "Opslaan", f_del: "Verwijderen", f_ok: "Opgeslagen. Het advies is bijgewerkt.", f_gone: "Verwijderd.", f_busy: "Opslaan…", f_bad: "Vul alle vier de getallen in. Het koude punt heeft de laagste buitentemperatuur en het warmste water.", f_err: "Niet opgeslagen: {msg}" },
    fr: { estimate: "Estimation du modèle — pas une instruction de réglage", extrapolation: "Hors des conditions mesurées ; confirmation physique manquante.", hold: "Le conseil actuel et la courbe apprise divergent ou les données actuelles manquent. Gardez le réglage avant vérification.", observed: "Sur {k} jours parmi {n}, la pièce était à 0,5° de {t} ; l'eau était entre {a} et {b}.", fitError: "Erreur RMS d'ajustement de la température d'eau sur {n} jours : {e} ; pas une prévision de la température ambiante.", title: "Votre loi d'eau sur le Daikin", note: "Disposée comme sur la commande : température extérieure en bas, température de l'eau à gauche.",
      unit: "Dans l'unité", adv: "Conseil", now: "{o} dehors → eau à {w}", set: "Que régler", cold: "Point froid", mild: "Point doux",
      out: "Extérieur", water: "Eau", same: "garder", up: "{n}° de plus", down: "{n}° de moins", field: "Réglage",
      how: ["Trop froid à l'intérieur quand il gèle : augmentez le point froid.", "Trop froid à l'intérieur par temps doux : augmentez le point doux.", "Trop chaud : baissez ce même point. Changez de 1° à la fois et attendez deux jours."],
      conf: { measured: "mesuré", interpolated: "entre vos jours mesurés", extrapolated: "hors de la météo mesurée" },
      why: { days: "Vos jours montrent qu'une eau de {a} à {b} garde la pièce autour de {t}. Le conseil suit ces jours.", heat_model: "Calculé d'après les pertes de votre maison et vos jours mesurés, pour une pièce à {t}.", measured: "Calculé d'après la chaleur utilisée par votre maison, pour une pièce à {t}." },
      gap: "L'eau reste en général {g} sous la courbe de l'unité ; le conseil en tient compte.",
      min: "{v} est la température d'eau minimale réglée dans l'unité.", max: "{v} est la température d'eau maximale réglée dans l'unité.",
      fixed: "La pompe à chaleur utilise une température d'eau fixe et ne suit donc pas cette courbe.", last_read: "La courbe de l'unité ne peut pas être vérifiée pour l'instant. Voici les derniers points lus.",
      pair: "Une passerelle P1/P2 a été trouvée, mais elle n'est pas confirmée pour cette pompe à chaleur. Choisissez une connexion P1/P2 dans la carte Planner pour lire la courbe.",
      unread: "La loi d'eau de l'unité n'est pas lue. Comparez le conseil avec la courbe de votre commande.", off: "Hors du graphique", acc: "Vérifié sur vos {n} jours : généralement à {e} près.",
      f_open: "Saisir la courbe de votre commande", f_edit: "Modifier la courbe saisie", f_note: "Prenez la courbe du chauffage, pas celle avec le ballon (eau chaude). Conservée seulement pour ce graphique et le conseil ; rien n'est envoyé à la pompe à chaleur.", f_save: "Enregistrer", f_del: "Supprimer", f_ok: "Enregistré. Le conseil est à jour.", f_gone: "Supprimé.", f_busy: "Enregistrement…", f_bad: "Remplissez les quatre valeurs. Le point froid a la température extérieure la plus basse et l'eau la plus chaude.", f_err: "Non enregistré : {msg}" },
    it: { estimate: "Stima del modello — non un'istruzione di modifica", extrapolation: "Oltre il meteo misurato; manca la conferma fisica.", hold: "Il consiglio attuale e la curva appresa non concordano o mancano dati. Mantieni l'impostazione fino alla verifica.", observed: "In {k} giorni su {n} la stanza era entro 0,5° da {t}; l'acqua era tra {a} e {b}.", fitError: "Errore RMS di adattamento della temperatura dell'acqua su {n} giorni: {e}; non una previsione della temperatura ambiente.", title: "La tua curva sul Daikin", note: "Disposta come sul comando: temperatura esterna in basso, temperatura dell'acqua a sinistra.",
      unit: "Ora nell'unità", adv: "Consiglio", now: "Ora {o} fuori → acqua a {w}", set: "Cosa impostare", cold: "Punto freddo", mild: "Punto mite",
      out: "Esterno", water: "Acqua", same: "lasciare", up: "{n}° in più", down: "{n}° in meno", field: "Impostazione",
      how: ["Troppo freddo in casa quando gela: alza il punto freddo.", "Troppo freddo in casa con clima mite: alza il punto mite.", "Troppo caldo: abbassa lo stesso punto. Cambia 1° alla volta e aspetta due giorni."],
      conf: { measured: "misurato", interpolated: "tra i tuoi giorni misurati", extrapolated: "fuori dal clima misurato" },
      why: { days: "Nei tuoi giorni un'acqua da {a} a {b} ha tenuto la stanza intorno a {t}. Il consiglio segue quei giorni.", heat_model: "Calcolato dalla dispersione della casa e dai giorni misurati, per una stanza a {t}.", measured: "Calcolato dal calore usato dalla casa, per una stanza a {t}." },
      gap: "L'acqua resta di solito {g} sotto la curva dell'unità; il consiglio ne tiene conto.",
      min: "{v} è la temperatura minima dell'acqua impostata nell'unità.", max: "{v} è la temperatura massima dell'acqua impostata nell'unità.",
      fixed: "La pompa di calore usa ora una temperatura dell'acqua fissa, quindi non segue questa curva.", last_read: "La curva nell'unità ora non si può controllare. Questi sono gli ultimi punti letti.",
      pair: "È stato trovato un bridge P1/P2, ma non è confermato per questa pompa di calore. Scegli una connessione P1/P2 nella scheda Planner per leggere la curva.",
      unread: "La curva dell'unità non viene letta. Confronta il consiglio con la curva sul tuo comando.", off: "Fuori dal grafico", acc: "Verificato sui tuoi {n} giorni: di solito entro {e}.",
      f_open: "Inserisci la curva del tuo comando", f_edit: "Modifica la curva inserita", f_note: "Prendi la curva del riscaldamento, non quella con il serbatoio (acqua calda). Conservata solo per questo grafico e il consiglio; nulla viene inviato alla pompa di calore.", f_save: "Salva", f_del: "Rimuovi", f_ok: "Salvato. Il consiglio è aggiornato.", f_gone: "Rimosso.", f_busy: "Salvataggio…", f_bad: "Compila tutti e quattro i valori. Il punto freddo ha la temperatura esterna più bassa e l'acqua più calda.", f_err: "Non salvato: {msg}" },
    de: { estimate: "Modellschätzung — keine Änderungsanweisung", extrapolation: "Außerhalb des gemessenen Wetters; physische Bestätigung fehlt.", hold: "Aktuelle Empfehlung und gelernte Kurve widersprechen sich oder aktuelle Daten fehlen. Einstellung bis zur Prüfung beibehalten.", observed: "An {k} von {n} Tagen lag der Raum innerhalb 0,5° von {t}; das Wasser hatte {a} bis {b}.", fitError: "RMS-Anpassungsfehler der Wassertemperatur an {n} Tagen: {e}; keine Raumtemperaturprognose.", title: "Deine Heizkurve am Daikin", note: "Aufgebaut wie am Bediengerät: Außentemperatur unten, Wassertemperatur links.",
      unit: "Jetzt im Gerät", adv: "Empfehlung", now: "Jetzt {o} außen → {w} Wasser", set: "Was du einstellst", cold: "Kalter Punkt", mild: "Milder Punkt",
      out: "Außen", water: "Wasser", same: "so lassen", up: "{n}° wärmer", down: "{n}° kühler", field: "Einstellung",
      how: ["Bei Frost zu kalt im Haus: kalten Punkt erhöhen.", "Bei mildem Wetter zu kalt im Haus: milden Punkt erhöhen.", "Zu warm: denselben Punkt senken. Immer nur 1° ändern und zwei Tage warten."],
      conf: { measured: "gemessen", interpolated: "zwischen deinen Messtagen", extrapolated: "außerhalb des gemessenen Wetters" },
      why: { days: "An deinen Tagen hielt Wasser von {a} bis {b} den Raum bei etwa {t}. Die Empfehlung folgt diesen Tagen.", heat_model: "Berechnet aus dem Wärmeverlust deines Hauses und deinen Messtagen, für {t} im Raum.", measured: "Berechnet aus der Wärme, die dein Haus verbrauchte, für {t} im Raum." },
      gap: "Das Wasser bleibt meist {g} unter der Kurve im Gerät; die Empfehlung berücksichtigt das.",
      min: "{v} ist die niedrigste im Gerät eingestellte Wassertemperatur.", max: "{v} ist die höchste im Gerät eingestellte Wassertemperatur.",
      fixed: "Die Wärmepumpe läuft jetzt mit fester Wassertemperatur und folgt dieser Kurve nicht.", last_read: "Die Kurve im Gerät lässt sich gerade nicht prüfen. Das sind die zuletzt gelesenen Punkte.",
      pair: "Eine P1/P2-Bridge wurde gefunden, ist aber für diese Wärmepumpe nicht bestätigt. Wähle in der Planner-Karte eine P1/P2-Verbindung, um die Kurve auszulesen.",
      unread: "Die Kurve im Gerät wird nicht gelesen. Vergleiche die Empfehlung mit der Kurve am Bediengerät.", off: "Außerhalb der Grafik", acc: "An deinen {n} Tagen geprüft: meist auf {e} genau.",
      f_open: "Kurve vom Bediengerät eintragen", f_edit: "Eingetragene Kurve ändern", f_note: "Nimm die Kurve der Raumheizung, nicht die mit dem Speicher (Warmwasser). Nur für diese Grafik und die Empfehlung gespeichert; an die Wärmepumpe wird nichts gesendet.", f_save: "Speichern", f_del: "Entfernen", f_ok: "Gespeichert. Die Empfehlung ist aktualisiert.", f_gone: "Entfernt.", f_busy: "Wird gespeichert…", f_bad: "Trage alle vier Werte ein. Der kalte Punkt hat die niedrigere Außentemperatur und das wärmere Wasser.", f_err: "Nicht gespeichert: {msg}" },
  };
  const STYLE = `.mmi-s{font-size:11px;fill:var(--secondary-text-color)}.mmi-n{font-size:14px;font-weight:600;fill:var(--secondary-text-color)}`
      + `.mmi-v{font-size:16px;font-weight:800;fill:var(--primary-text-color);paint-order:stroke;stroke:var(--card-background-color,#fff);stroke-width:4px;stroke-linejoin:round}`
      + `.mmi-key{display:flex;flex-wrap:wrap;gap:6px 16px;margin:6px 0 12px}.mmi-key span{display:inline-flex;align-items:center;gap:6px}.mmi-key i{display:inline-block;width:22px;height:0}.mmi-key i.dot{width:11px;height:11px;border-radius:50%}`
      + `.mmi-t{width:100%;color:var(--primary-text-color);border-collapse:collapse;margin:0 0 10px}.mmi-t th,.mmi-t td{text-align:left;padding:7px 6px;font-weight:400;vertical-align:top}.mmi-t td{font-size:1.15em}.mmi-t td b{font-weight:800}`
      + `.mmi-t small{color:var(--secondary-text-color);font-weight:400}.mmi-t td small{display:block;font-size:.75em}.mmi-t thead th{color:var(--secondary-text-color)}.mmi-t .grp th{font-weight:700;border-top:1px solid var(--divider-color);padding-top:10px}`
      + `.uc{border:1px solid var(--divider-color);border-radius:12px;padding:10px 12px;margin:10px 0}.uc summary{cursor:pointer;font-weight:700;min-height:28px}.uc-g{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}.uc fieldset{border:0;margin:0;padding:0;min-width:0}.uc legend{font-weight:700;padding:0 0 4px}`
    + `.uc label{display:block;margin:0 0 8px}.uc label>span{display:block}.uc small{color:var(--secondary-text-color)}.uc input{width:84px;min-height:44px;box-sizing:border-box;font-size:16px;padding:6px 8px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color,#fff);color:var(--primary-text-color)}`
    + `.uc-b{display:flex;gap:10px;margin-top:4px}.uc button{min-height:44px;padding:0 18px;border-radius:10px;border:1px solid var(--divider-color);background:transparent;color:var(--primary-text-color);font:inherit;cursor:pointer}.uc button.uc-s{background:#1565C0;border-color:#1565C0;color:#fff;font-weight:700}.uc button:disabled{opacity:.6}.uc-m:empty{display:none}.uc-m.bad{color:var(--error-color,#C62828)}`
    + `.mmi-l{margin:8px 0 0;padding-left:18px}.mmi-l li{margin:4px 0}`;
  const KEYS = ["low_ambient_c", "low_lwt_c", "high_ambient_c", "high_lwt_c"];
  const usable = (c) => !!c && KEYS.every((k) => Number.isFinite(c[k])) && c.low_ambient_c < c.high_ambient_c;
  const at = (c, o) => o <= c.low_ambient_c ? c.low_lwt_c : o >= c.high_ambient_c ? c.high_lwt_c
    : c.low_lwt_c + (c.high_lwt_c - c.low_lwt_c) * (o - c.low_ambient_c) / (c.high_ambient_c - c.low_ambient_c);
  const fill = (s, v) => String(s).replace(/\{(\w+)\}/g, (_, k) => (v[k] === undefined || v[k] === null ? "" : String(v[k])));
  const tx = (lang) => T[lang] || T.en;
  const held = (two) => !!two.qualification && two.qualification !== "consistent";
  const deg = (f) => (v) => (Number.isInteger(v) ? f.n0(v) : f.n1(v)) + "°";

  /* the measured graph: one square per day, coloured by the room */
  const legend = (two, t) => (((two || {}).points || []).length ? ["cool", "ok", "warm"].map((k) => ({ c: P.charts.C2[k], l: t["c2_" + k] })) : []);

  /* the controller's drawing: flat, sloping between two points, flat */
  function graph(two, live, f, lang) {
    const esc = P.data.esc, C2 = P.charts.C2, L = tx(lang), d = deg(f);
    const cur = usable(two.current_curve) ? two.current_curve : null, adv = usable(two) ? two : null;
    const lines = [cur && { c: cur, col: C2.cur, w: 4, k: "unit" }, adv && { c: adv, col: C2.adv, w: 3, k: "adv", dash: "7 5" }].filter(Boolean);
    const main = cur || adv;
    const W = P.charts.W, h = W < 520 ? 232 : 280, left = 46, right = W - 14, top = 26, bottom = h - 40;
    const waters = lines.flatMap(({ c }) => [c.low_lwt_c, c.high_lwt_c]), ambs = lines.flatMap(({ c }) => [c.low_ambient_c, c.high_ambient_c]);
    const span = Math.max(4, Math.max(...waters) - Math.min(...waters));
    const yLo = Math.min(...waters) - span * 0.7, yHi = Math.max(...waters) + span * 0.35;
    const aLo = Math.min(...ambs), aHi = Math.max(...ambs), edge = (aHi - aLo) * 0.3;
    const x = (o) => left + ((Math.max(aLo - edge, Math.min(aHi + edge, o)) - aLo + edge) / (aHi - aLo + 2 * edge)) * (right - left);
    const y = (v) => bottom - ((v - yLo) / (yHi - yLo)) * (bottom - top);
    const n = (v) => v.toFixed(1);
    const text = (px, py, s, more = "") => `<text x="${n(px)}" y="${n(py)}" ${more}>${esc(s)}</text>`;
    let s = `<path d="M${left} ${top - 8}V${bottom}H${right}" fill="none" stroke="var(--secondary-text-color)" stroke-width="1.6"/>`
      + `<path d="M${left - 4} ${top - 3}l4 -7 4 7M${right - 5} ${bottom - 4}l7 4 -7 4" fill="none" stroke="var(--secondary-text-color)" stroke-width="1.6"/>`
      + text(left + 9, top - 5, L.water, 'class="mmi-s"') + text(right, h - 4, L.out, 'class="mmi-s" text-anchor="end"');
    /* guides and the four numbers of the curve that is in the unit */
    for (const [o, w] of [[main.low_ambient_c, main.low_lwt_c], [main.high_ambient_c, main.high_lwt_c]]) {
      s += `<path d="M${left} ${n(y(w))}H${n(x(o))}V${bottom}" fill="none" stroke="var(--divider-color)" stroke-width="1.2" stroke-dasharray="3 3"/>`
        + text(left - 6, y(w) + 5, d(w), 'class="mmi-n" text-anchor="end"') + text(x(o), bottom + 17, d(o), 'class="mmi-n" text-anchor="middle"');
    }
    for (const { c, col, w, k, dash } of lines) {
      const pts = [aLo - edge, c.low_ambient_c, c.high_ambient_c, aHi + edge].map((o) => `${n(x(o))},${n(y(at(c, o)))}`).join(" ");
      s += `<polyline points="${pts}" fill="none" stroke="${col}" stroke-width="${w}" stroke-linejoin="round" stroke-linecap="round"${dash ? ` stroke-dasharray="${dash}"` : ""} data-mmi="${k}"/>`;
    }
    /* the numbers beside each point: the higher line labels above, the other below */
    for (const side of ["low", "high"]) for (const { c, col } of lines) {
      const v = c[side + "_lwt_c"], other = lines.length > 1 ? (c === cur ? adv : cur)[side + "_lwt_c"] : null;
      if (other !== null && other === v && c !== cur) continue;
      const above = other === null || v > other || (v === other && c === cur);
      const px = x(c[side + "_ambient_c"]), py = y(v);
      s += `<circle cx="${n(px)}" cy="${n(py)}" r="5" fill="${col}" stroke="var(--card-background-color, #fff)" stroke-width="2"/>`
        + text(px, py + (above ? -10 : 20), d(v), 'class="mmi-v" text-anchor="middle"');
    }
    const o = live.out;
    let now = "";
    if (o !== null && Number.isFinite(o) && !(cur && two.current_state === "fixed")) {
      const w = at(main, o);
      s += `<line x1="${n(x(o))}" x2="${n(x(o))}" y1="${n(y(w))}" y2="${bottom}" stroke="${P.charts.C.out}" stroke-width="1.5"/>`
        + `<circle cx="${n(x(o))}" cy="${n(y(w))}" r="5.5" fill="${P.charts.C.out}" stroke="var(--card-background-color, #fff)" stroke-width="2" data-mmi="now"/>`;
      now = fill(L.now, { o: f.n1(o) + "°", w: f.n1(w) + "°" });
    }
    const label = lines.map(({ c, k }) => `${k === "adv" ? (held(two) ? L.estimate : L.adv) : L.unit}: ${d(c.low_ambient_c)} → ${d(c.low_lwt_c)}, ${d(c.high_ambient_c)} → ${d(c.high_lwt_c)}`).join(". ");
    return `<svg viewBox="0 0 ${W} ${h}" class="chart" role="img" aria-label="${esc(L.title + ". " + label)}">${s}</svg>`
      + `<div class="mmi-key">` + lines.map(({ col, k }) => `<span><i style="border-top:3px ${k === "adv" ? "dashed" : "solid"} ${col}"></i>${esc(k === "adv" ? (held(two) ? L.estimate : L.adv) : L.unit)}</span>`).join("")
      + (now ? `<span><i class="dot" style="background:${P.charts.C.out}"></i>${esc(now)}</span>` : "") + `</div>`;
  }

  /* the four settings: now, advice, and what that means */
  function table(two, f, lang) {
    const esc = P.data.esc, L = tx(lang), d = deg(f), adv = usable(two) ? two : null;
    const cur = usable(two.current_curve) ? two.current_curve : null;
    const cell = (v) => (v === null ? "—" : esc(d(v)));
    const side = (key, name, oc, wc) => {
      const step = adv && cur ? Math.round((adv[key + "_lwt_c"] - cur[key + "_lwt_c"]) * 10) / 10 : null;
      const word = held(two) || step === null ? "" : step === 0 ? L.same : fill(step > 0 ? L.up : L.down, { n: Number.isInteger(step) ? f.n0(Math.abs(step)) : f.n1(Math.abs(step)) });
      const sure = adv && (L.conf[(adv.confidence || {})[key]] || "");
      const row = (code, label, k, extra) => `<tr><th scope="row">${esc(label)} <small>[${code}]</small></th>`
        + (cur ? `<td>${cell(cur[k])}</td>` : "") + (adv ? `<td><b>${cell(adv[k])}</b>${extra ? `<small>${esc(extra)}</small>` : ""}</td>` : "") + `</tr>`;
      return `<tbody><tr class="grp"><th colspan="3">${esc(name)}${sure ? `<small> · ${esc(sure)}</small>` : ""}</th></tr>`
        + row(oc, L.out, key + "_ambient_c", "") + row(wc, L.water, key + "_lwt_c", word) + `</tbody>`;
    };
    return `<table class="mmi-t" data-c2-big="1"><thead><tr><th scope="col">${esc(held(two) ? L.field : L.set)}</th>${cur ? `<th scope="col">${esc(L.unit)}</th>` : ""}${adv ? `<th scope="col">${esc(held(two) ? L.estimate : L.adv)}</th>` : ""}</tr></thead>`
      + side("low", L.cold, "1-00", "1-02") + side("high", L.mild, "1-01", "1-03") + `</table>`;
  }

  function why(two, f, lang) {
    const L = tx(lang), out = [], g = two.delivered_gap_k, state = two.current_state;
    if (usable(two.current_curve) && (state === "fixed" || state === "last_read")) out.push(L[state]);
    if (usable(two)) {
      if (held(two)) out.push(two.qualification === "extrapolated" ? L.extrapolation : L.hold);
      const ok = (two.points || []).filter((p) => p && p.room === "ok" && Number.isFinite(p.lwt)).map((p) => p.lwt).sort((a, b) => a - b);
      const basis = two.basis === "days" && ok.length < 3 ? "measured" : two.basis;
      const goal = Number.isFinite(two.target_c) ? f.n1(two.target_c) + "°" : "";
      if (L.why[basis] && goal) out.push(fill(basis === "days" ? L.observed : L.why[basis], { k: ok.length, n: (two.points || []).length, t: goal, a: f.n0(ok[Math.floor(ok.length * 0.1)]) + "°", b: f.n0(ok[Math.ceil(ok.length * 0.9) - 1]) + "°" }));
      const e = two.fit && (two.basis === "days" ? two.fit.days_error_k : two.fit.error_k);
      if (Number.isFinite(e) && two.fit_days) out.push(fill(L.fitError, { n: two.fit_days, e: f.n1(e) + "°" }));
      if (Number.isFinite(g) && g >= 0.3) out.push(fill(L.gap, { g: f.n1(g) + "°" }));
      for (const [k, s] of Object.entries(two.limited || {})) if (L[s]) out.push(fill(L[s], { v: deg(f)(two[k + "_lwt_c"]) }));
      if (!usable(two.current_curve)) out.push(L.unread);
    }
    if (two.bridge_unconfirmed) out.push(L.pair);
    return out;
  }

  /* the user's own curve, only when no bridge reads it from the unit */
  function form(two, lang, st, writable) {
    if (two.current_source === "p1p2") return "";
    const esc = P.data.esc, L = tx(lang), cur = usable(two.current_curve) ? two.current_curve : null, ui = (st && st.uc) || {};
    const open = st && st.open && st.open["unit-curve"] !== undefined ? st.open["unit-curve"] : !cur;
    const box = (k, name, code, lo, hi) => `<label><span>${esc(name)} <small>[${code}]</small></span><span class="uc-i"><input id="uc-${k}" type="number" inputmode="decimal" min="${lo}" max="${hi}" step="0.5" value="${cur ? cur[k] : ""}"> °C</span></label>`;
    const side = (k, name, oc, wc) => `<fieldset${writable ? "" : " disabled"}><legend>${esc(name)}</legend>${box(k + "_ambient_c", L.out, oc, -40, 35)}${box(k + "_lwt_c", L.water, wc, 15, 80)}</fieldset>`;
    const msg = ui.k ? fill(L["f_" + ui.k], { msg: ui.msg }) : "";
    return `<details class="uc" data-sec="unit-curve"${open ? " open" : ""}><summary>${esc(cur ? L.f_edit : L.f_open)}</summary><p>${esc(L.f_note)}</p>`
      + `<div class="uc-g">${side("low", L.cold, "1-00", "1-02")}${side("high", L.mild, "1-01", "1-03")}</div>`
      + `<div class="uc-b"><button type="button" class="uc-s" data-act="uc-save"${ui.k === "busy" || !writable ? " disabled" : ""}>${esc(L.f_save)}</button>`
      + (cur ? `<button type="button" data-act="uc-remove"${ui.k === "busy" || !writable ? " disabled" : ""}>${esc(L.f_del)}</button>` : "") + `</div></details>`
      + `<p role="status" class="uc-m${ui.k === "bad" || ui.k === "err" ? " bad" : ""}">${esc(msg)}</p>`;
  }

  async function click(card, act, entry) {
    if (card._hass?.user?.is_admin !== true || card._hass.connected === false
        || !["uc-save", "uc-remove"].includes(act) || card._ui.uc?.k === "busy") return;
    const ui = card._ui;
    const show = (uc) => {
      if (card._ui !== ui) return;
      ui.uc = uc; card._sig = null; card._draw();
    };
    const data = act === "uc-remove" ? { remove: true } : {};
    if (act === "uc-save") {
      for (const k of KEYS) {
        const v = card.shadowRoot.getElementById("uc-" + k).value.trim();
        data[k] = v === "" ? NaN : Number(v);
      }
      if (!usable(data) || data.low_lwt_c < data.high_lwt_c) return show({ k: "bad" });
    }
    if (entry) data.entry_id = entry;
    show({ k: "busy" });
    try {
      await card._hass.callService(P.data.DOMAIN, "set_unit_curve", data);
      if (card._ui !== ui) return;
      ui.open = Object.assign({}, ui.open, { "unit-curve": act === "uc-remove" });   /* saved: the form folds away */
      P.ui.saveOpen(ui.open);
      show({ k: act === "uc-remove" ? "gone" : "ok" });
    } catch (err) { show({ k: "err", msg: (err && err.message) || String(err) }); }
  }

  /* the whole block; "" when the integration has no curve data */
  function block(two, live, f, lang, st, writable = false) {
    if (!two) return "";
    const esc = P.data.esc, L = tx(lang), some = usable(two) || usable(two.current_curve), ask = form(two, lang, st, writable);
    if (!some && !ask) return "";
    return P.ui.frame(L.title, L.note, (some ? graph(two, live, f, lang) + table(two, f, lang) : "") + why(two, f, lang).map((s) => `<p>${esc(s)}</p>`).join("")
      + ask + (some && !held(two) ? `<ul class="mmi-l">${L.how.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""));
  }

  /* the sentence with the advice (heating settings row) */
  function note(two, t) {
    if (!two) return "";
    const cur = usable(two.current_curve) ? two.current_curve : null;
    const same = cur && ["low_lwt_c", "low_ambient_c", "high_lwt_c", "high_ambient_c"].every((k) => cur[k] === two[k]);
    if (usable(two) && held(two)) return "";
    const txt = usable(two) ? fill(same ? t.c2_same : t.c2_txt, { lo: two.low_lwt_c, la: two.low_ambient_c, hi: two.high_lwt_c, ha: two.high_ambient_c,
      d: two.fit_days ?? two.days, now: cur ? fill(t.c2_now, { clo: cur.low_lwt_c, chi: cur.high_lwt_c }) : "" }) : fill(t.c2_wait, { d: two.days || 0 });
    return `<div class="note" data-c2-line="1">📈 ${P.data.esc(txt)}</div>`;
  }

  /* the unit's own curve is known and really follows the weather: its two points for the text */
  function weather(m, p) {
    const c = (m.curve.two || {}).current_curve;
    if (!usable(c) || c.low_lwt_c - c.high_lwt_c < P.assess.LIMITS.curve_dev_k) return false;
    return !!Object.assign(p, { cw: c.low_lwt_c, co: c.low_ambient_c, mw: c.high_lwt_c, mo: c.high_ambient_c });
  }

  P.curve2 = { T, STYLE, usable, weather, at, legend, graph, table, why, form, click, block, note };
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
