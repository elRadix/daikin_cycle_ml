/*
 * Daikin Cycle ML — Planner card: the best hour for the hot-water run (#1581).
 * Part of custom:daikin-planner-card. Pure functions, no DOM: tested under Node.
 *
 * Every possible start of the day is one bar: green is your own solar power, grey
 * comes from the grid. The usual time and the best time stand side by side below it.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];
  const WORDS = {
    en: { measured: { today: "today, measured", day: "{day}, measured", expected: "{day}, expected", made: "Panels made", battery: "Battery", main: "{day} {from}–{to}: {p}% of the {kwh} kWh came from your own solar.", both: "{day} {from}–{to}: {p}% of the {kwh} kWh came from your own solar and battery.", live: "Still running.", how: "The measured run comes from your energy meters. The heat pump gets the same mix as the whole house, unless you chose solar first." },
      title: "Best time for hot water", best: "Best at {best} instead of {usual}", quiet: "The tank is almost empty, but by your learned pattern nobody uses hot water before the later run is done. So it may wait until {best}.",
      wait: "It stays at {usual} this time: the tank is almost empty and {best} is later. Enough hot water comes first.", same: "{usual} is already the best time",
      run: "{day} · the tank will need about {heat} kWh of heat by then: a run of about {min}.",
      usual: "Usual time", pick: "Best time", solar: "Own solar", grid: "From the grid", cop: "COP", out: "Outside", cost: "Cost", of: "{a} of {b} kWh ({p}%)",
      win: "{solar} kWh more own solar", less: "{kwh} kWh less electricity", cheaper: "{cost} cheaper", chart: "Electricity for the run per start time",
      no_solar: "Solar is not counted: there is no usable solar forecast for this day yet.", no_credit: "Own solar gives no discount in the cost here: no feed-in price is set, or that power would otherwise charge your battery.", no_price: "Cost is not compared: the price of these hours is not known.",
      sunless: "Hardly any solar is left for the tank on this day, after the use of the house.",
      why: { passed: "too late to change", taken: "another run is planned", water_needed: "hot water is needed before this run is ready", no_room: "does not fit in the Daikin schedule" },
      how: "Worked out again for every day, from the solar forecast, the use of your house, the power price, the outdoor temperature and how warm the tank is. All figures are estimates." },
    pl: { measured: { today: "dziś, zmierzone", day: "{day}, zmierzone", expected: "{day}, prognoza", made: "Produkcja paneli", battery: "Bateria", main: "{day} {from}–{to}: {p}% z {kwh} kWh pochodziło z własnej energii słonecznej.", both: "{day} {from}–{to}: {p}% z {kwh} kWh pochodziło z własnych paneli i baterii.", live: "Jeszcze trwa.", how: "Zmierzony cykl pochodzi z Twoich liczników energii. Pompa ciepła otrzymuje taki sam udział jak cały dom, chyba że wybrano najpierw słońce." },
      title: "Najlepsza pora na CWU", best: "Najlepiej o {best} zamiast o {usual}", quiet: "Zasobnik jest prawie pusty, ale według wyuczonego wzorca nikt nie użyje ciepłej wody przed końcem późniejszego cyklu. Dlatego może poczekać do {best}.",
      wait: "Tym razem zostaje {usual}: zasobnik jest prawie pusty, a {best} to później. Komfort ciepłej wody ma pierwszeństwo.", same: "{usual} to już najlepsza pora",
      run: "{day} · zasobnik będzie wtedy potrzebował około {heat} kWh ciepła: cykl trwający około {min}.",
      usual: "Zwykła pora", pick: "Najlepsza pora", solar: "Własna energia słoneczna", grid: "Z sieci", cop: "COP", out: "Na zewnątrz", cost: "Koszt", of: "{a} z {b} kWh ({p}%)",
      win: "o {solar} kWh więcej własnej energii słonecznej", less: "o {kwh} kWh mniej prądu", cheaper: "o {cost} taniej", chart: "Prąd zużyty na cykl według godziny rozpoczęcia",
      no_solar: "Energia słoneczna nie jest uwzględniona: brak przydatnej prognozy na ten dzień.", no_credit: "Własna energia słoneczna nie obniża tu kosztu: nie ustawiono ceny sprzedaży albo ta energia ładowałaby baterię.", no_price: "Koszt nie jest porównywany: cena w tych godzinach nie jest znana.",
      sunless: "Tego dnia po pokryciu potrzeb domu zostanie dla zasobnika bardzo mało energii słonecznej.",
      why: { passed: "za późno na zmianę", taken: "zaplanowano inny cykl", water_needed: "ciepła woda będzie potrzebna przed końcem tego cyklu", no_room: "nie mieści się w harmonogramie Daikin" },
      how: "Obliczane na nowo każdego dnia z prognozy słonecznej, zużycia domu, ceny prądu, temperatury zewnętrznej i temperatury zasobnika. Wszystkie liczby są szacunkowe." },
    nl: { measured: { today: "vandaag, gemeten", day: "{day}, gemeten", expected: "{day}, verwacht", made: "Panelen maakten", battery: "Batterij", main: "{day} {from}–{to}: {p}% van de {kwh} kWh kwam van je eigen zon.", both: "{day} {from}–{to}: {p}% van de {kwh} kWh kwam van je eigen zon en batterij.", live: "Loopt nog.", how: "De gemeten run komt uit je energiemeters. De warmtepomp krijgt dezelfde verdeling als het hele huis, tenzij je voor zon eerst koos." },
      title: "Beste tijd voor warm water", best: "Het best om {best} in plaats van {usual}", quiet: "De tank is bijna leeg, maar volgens je geleerde patroon gebruikt niemand warm water voordat de latere run klaar is. Daarom mag hij wachten tot {best}.",
      wait: "Deze keer blijft het {usual}: de tank is bijna leeg en {best} is later. Genoeg warm water gaat voor.", same: "{usual} is al de beste tijd",
      run: "{day} · de tank heeft dan ongeveer {heat} kWh warmte nodig: een run van ongeveer {min}.",
      usual: "Gewone tijd", pick: "Beste tijd", solar: "Eigen zon", grid: "Van het net", cop: "COP", out: "Buiten", cost: "Kosten", of: "{a} van {b} kWh ({p}%)",
      win: "{solar} kWh meer eigen zon", less: "{kwh} kWh minder stroom", cheaper: "{cost} goedkoper", chart: "Stroom voor de run per starttijd",
      no_solar: "Zon telt nog niet mee: er is voor deze dag nog geen bruikbare zonverwachting.", no_credit: "Eigen zon geeft hier geen korting op de kosten: er is geen terugleverprijs ingesteld, of die stroom zou anders je batterij laden.", no_price: "Kosten zijn niet vergeleken: de prijs van deze uren is niet bekend.",
      sunless: "Na het verbruik van je huis blijft er deze dag bijna geen zon over voor de tank.",
      why: { passed: "te laat om te wijzigen", taken: "er staat al een andere run", water_needed: "er is warm water nodig voordat deze run klaar is", no_room: "past niet in het Daikin-schema" },
      how: "Elke dag opnieuw berekend uit de zonverwachting, het verbruik van je huis, de stroomprijs, de buitentemperatuur en hoe warm de tank is. Alle cijfers zijn schattingen." },
    fr: { measured: { today: "aujourd'hui, mesuré", day: "{day}, mesuré", expected: "{day}, prévu", made: "Production des panneaux", battery: "Batterie", main: "{day} {from}–{to} : {p}% des {kwh} kWh venaient de votre solaire.", both: "{day} {from}–{to} : {p}% des {kwh} kWh venaient de votre solaire et de la batterie.", live: "En cours.", how: "La chauffe mesurée vient de vos compteurs d'énergie. La pompe à chaleur reçoit la même répartition que toute la maison, sauf si vous avez choisi le solaire d'abord." },
      title: "Meilleure heure pour l'eau chaude", best: "Idéal à {best} au lieu de {usual}", quiet: "Le ballon est presque vide, mais selon vos habitudes personne n'utilise d'eau chaude avant la fin de la chauffe plus tardive. Elle peut donc attendre {best}.",
      wait: "Cette fois, on garde {usual} : le ballon est presque vide et {best} est plus tard. Le confort passe d'abord.", same: "{usual} est déjà la meilleure heure",
      run: "{day} · le ballon aura alors besoin d'environ {heat} kWh de chaleur : une chauffe d'environ {min}.",
      usual: "Heure habituelle", pick: "Meilleure heure", solar: "Solaire propre", grid: "Du réseau", cop: "COP", out: "Dehors", cost: "Coût", of: "{a} sur {b} kWh ({p}%)",
      win: "{solar} kWh de solaire en plus", less: "{kwh} kWh d'électricité en moins", cheaper: "{cost} de moins", chart: "Électricité de la chauffe par heure de départ",
      no_solar: "Le solaire n'est pas compté : aucune prévision solaire utilisable pour ce jour.", no_credit: "Le solaire ne réduit pas le coût ici : aucun prix d'injection n'est réglé, ou ce courant chargerait sinon votre batterie.", no_price: "Le coût n'est pas comparé : le prix de ces heures est inconnu.",
      sunless: "Après la consommation de la maison, il ne reste presque pas de solaire pour le ballon ce jour-là.",
      why: { passed: "trop tard pour changer", taken: "une autre chauffe est prévue", water_needed: "de l'eau chaude est nécessaire avant la fin de cette chauffe", no_room: "ne rentre pas dans le programme Daikin" },
      how: "Recalculé chaque jour avec la prévision solaire, la consommation de la maison, le prix de l'électricité, la température extérieure et la chaleur du ballon. Tous les chiffres sont des estimations." },
    it: { measured: { today: "oggi, misurato", day: "{day}, misurato", expected: "{day}, previsto", made: "Produzione dei pannelli", battery: "Batteria", main: "{day} {from}–{to}: il {p}% dei {kwh} kWh veniva dal tuo solare.", both: "{day} {from}–{to}: il {p}% dei {kwh} kWh veniva dal tuo solare e dalla batteria.", live: "In corso.", how: "Il ciclo misurato viene dai tuoi contatori di energia. La pompa di calore riceve la stessa ripartizione di tutta la casa, a meno che tu non abbia scelto prima il solare." },
      title: "Ora migliore per l'acqua calda", best: "Meglio alle {best} invece che alle {usual}", quiet: "Il serbatoio è quasi vuoto, ma secondo le tue abitudini nessuno usa acqua calda prima della fine del ciclo più tardi. Può quindi aspettare le {best}.",
      wait: "Questa volta resta alle {usual}: il serbatoio è quasi vuoto e le {best} sono più tardi. Il comfort viene prima.", same: "Le {usual} sono già l'ora migliore",
      run: "{day} · il serbatoio avrà bisogno di circa {heat} kWh di calore: un ciclo di circa {min}.",
      usual: "Ora abituale", pick: "Ora migliore", solar: "Solare proprio", grid: "Dalla rete", cop: "COP", out: "Esterno", cost: "Costo", of: "{a} di {b} kWh ({p}%)",
      win: "{solar} kWh di solare in più", less: "{kwh} kWh di elettricità in meno", cheaper: "{cost} in meno", chart: "Elettricità del ciclo per ora di inizio",
      no_solar: "Il solare non è contato: per questo giorno manca una previsione solare utilizzabile.", no_credit: "Il solare non riduce qui il costo: non è impostato un prezzo di immissione, oppure quella corrente caricherebbe la batteria.", no_price: "Il costo non è confrontato: il prezzo di queste ore non è noto.",
      sunless: "Dopo i consumi della casa, in questo giorno non resta quasi solare per il serbatoio.",
      why: { passed: "troppo tardi per cambiare", taken: "è previsto un altro ciclo", water_needed: "serve acqua calda prima della fine di questo ciclo", no_room: "non entra nel programma Daikin" },
      how: "Ricalcolato ogni giorno da previsione solare, consumi della casa, prezzo dell'elettricità, temperatura esterna e calore del serbatoio. Tutti i valori sono stime." },
    de: { measured: { today: "heute, gemessen", day: "{day}, gemessen", expected: "{day}, erwartet", made: "Module erzeugten", battery: "Batterie", main: "{day} {from}–{to}: {p}% der {kwh} kWh kamen aus eigenem Solarstrom.", both: "{day} {from}–{to}: {p}% der {kwh} kWh kamen aus eigenem Solarstrom und der Batterie.", live: "Läuft noch.", how: "Der gemessene Lauf kommt aus deinen Energiezählern. Die Wärmepumpe erhält denselben Mix wie das ganze Haus, außer du hast Solar zuerst gewählt." },
      title: "Beste Zeit für Warmwasser", best: "Am besten um {best} statt um {usual}", quiet: "Der Speicher ist fast leer, aber nach deinem gelernten Muster braucht niemand Warmwasser, bevor der spätere Lauf fertig ist. Er darf also bis {best} warten.",
      wait: "Dieses Mal bleibt es bei {usual}: Der Speicher ist fast leer und {best} ist später. Genug Warmwasser geht vor.", same: "{usual} ist schon die beste Zeit",
      run: "{day} · der Speicher braucht dann etwa {heat} kWh Wärme: ein Lauf von etwa {min}.",
      usual: "Übliche Zeit", pick: "Beste Zeit", solar: "Eigener Solarstrom", grid: "Aus dem Netz", cop: "COP", out: "Außen", cost: "Kosten", of: "{a} von {b} kWh ({p}%)",
      win: "{solar} kWh mehr eigener Solarstrom", less: "{kwh} kWh weniger Strom", cheaper: "{cost} günstiger", chart: "Strom für den Lauf je Startzeit",
      no_solar: "Solar zählt noch nicht mit: Für diesen Tag gibt es keine brauchbare Solarprognose.", no_credit: "Eigener Solarstrom senkt die Kosten hier nicht: Es ist kein Einspeisepreis eingestellt, oder dieser Strom würde sonst die Batterie laden.", no_price: "Kosten werden nicht verglichen: Der Preis dieser Stunden ist nicht bekannt.",
      sunless: "Nach dem Verbrauch des Hauses bleibt an diesem Tag kaum Solarstrom für den Speicher.",
      why: { passed: "zu spät zum Ändern", taken: "ein anderer Lauf ist geplant", water_needed: "Warmwasser wird vor dem Ende dieses Laufs gebraucht", no_room: "passt nicht in den Daikin-Zeitplan" },
      how: "Jeden Tag neu berechnet aus Solarprognose, Verbrauch des Hauses, Strompreis, Außentemperatur und Wärme im Speicher. Alle Werte sind Schätzungen." },
  };
  const style = `
    .hw-best { margin: 14px 0; padding: 14px; border: 1px solid var(--divider-color); border-radius: 14px;
      background: var(--card-background-color, #fff); --bt-solar: #2E9E5B; --bt-battery: #7b6ad8; --bt-grid: color-mix(in srgb, var(--secondary-text-color) 32%, transparent); }
    .hw-best h4 { margin: 0; font-size: .8em; font-weight: 700; color: var(--secondary-text-color); }
    .hw-best .bt-main { margin: 4px 0 2px; font-size: 1.22em; font-weight: 700; line-height: 1.25; color: var(--primary-text-color); }
    .hw-best .bt-wins { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0 2px; padding: 0; list-style: none; }
    .hw-best .bt-wins li { padding: 4px 10px; border-radius: 100px; font-size: .84em; font-weight: 700; color: var(--primary-text-color);
      background: color-mix(in srgb, var(--bt-solar) 18%, transparent); }
    .hw-best svg { display: block; width: 100%; height: auto; margin-top: 10px; }
    .hw-best svg text { font-size: 11px; fill: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
    .hw-best svg text.on { fill: var(--primary-text-color); font-weight: 700; }
    .hw-best .bt-off { opacity: .35; }
    .hw-best .bt-legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 4px 0 10px; font-size: .8em; color: var(--secondary-text-color); }
    .hw-best .bt-legend i { display: inline-block; width: 10px; height: 10px; margin-inline-end: 5px; border-radius: 3px; }
    .hw-best table { width: 100%; border-collapse: collapse; font-size: .9em; font-variant-numeric: tabular-nums; }
    .hw-best th, .hw-best td { padding: 6px 4px; text-align: end; border-top: 1px solid var(--divider-color); font-weight: 400; vertical-align: top; }
    .hw-best tr > :first-child { font-size: 1em; text-align: start; color: var(--secondary-text-color); }
    .hw-best thead th { border-top: 0; color: var(--secondary-text-color); font-size: .9em; }
    .hw-best thead b { display: block; font-size: 1.25em; color: var(--primary-text-color); }
    .hw-best .bt-pick { background: color-mix(in srgb, var(--bt-solar) 9%, transparent); color: var(--primary-text-color); font-weight: 700; }
    .hw-best p { margin: 6px 0 0; } .hw-best .bt-note { font-size: .86em; line-height: 1.4; color: var(--primary-text-color); }
  `;

  function view(plan, lang) {
    const c = plan && plan.compare, num = P.model.num;
    if (!c || !Array.isArray(c.starts)) return null;
    const starts = c.starts.filter((r) => r && [r.ts, r.kwh, r.solar_kwh, r.cop].every((v) => num(v) !== null) && r.kwh > 0);
    const usual = starts.find((r) => r.ts === c.usual_ts), best = starts.find((r) => r.ts === c.best_ts);
    if (!usual || !best) return null;
    return { L: WORDS[lang] || WORDS.en, c, starts, usual, best, moves: best !== usual };
  }

  /* #1616: today's runs as the energy meters saw them, or the last one before today. */
  function runs(data, lang, hass) {
    const num = P.model.num, zone = hass?.config?.time_zone, D = (WORDS[lang] || WORDS.en).measured, F = P.model.fill;
    const format = (o) => new Intl.DateTimeFormat(lang, { ...o, ...(zone ? { timeZone: zone } : {}) });
    const clock = format({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }), weekday = format({ weekday: "long" });
    return (data && Array.isArray(data.runs) ? data.runs : []).filter((r) => r && r.end_ts > r.start_ts && r.kwh && r.kwh.hp > 0
      && ["solar", "direct", "battery", "grid"].every((k) => num(r.kwh[k]) !== null)).slice(-2).map((r) => {
      const k = r.kwh, own = Math.min(100, Math.floor((100 * (k.direct + k.battery)) / k.hp + 0.01)), day = data.today === false ? weekday.format(new Date(r.start_ts * 1000)) : null;
      return { ...k, own, sun: Math.min(own, Math.round((100 * k.direct) / k.hp)), stored: k.battery > 0.004, live: r.live === true, cop: num(r.cop), out: num(r.outdoor),
        from: clock.format(new Date(r.start_ts * 1000)), to: clock.format(new Date(r.end_ts * 1000)), label: day ? F(D.day, { day }) : D.today };
    });
  }

  const upper = (text) => text.charAt(0).toUpperCase() + text.slice(1);

  function chart(L, v, seen, day, fmt, cash, narrow) {
    const E = P.model.esc, F = P.model.fill, D = L.measured, starts = v ? v.starts : [];
    const W = narrow ? 340 : 560, H = seen.length ? 160 : 132, top = seen.length ? 34 : 18, base = H - 24, wide = seen.length ? (narrow ? 46 : 62) : 0;
    const split = seen.length && starts.length ? 10 : 0, from = wide * seen.length + split, slot = (W - from) / Math.max(1, starts.length), bar = Math.min(34, slot * 0.62);
    const max = Math.max(...starts.map((r) => r.kwh), ...seen.map((r) => Math.max(r.hp, r.solar))), y = (kwh) => (kwh / max) * (base - top);
    const box = (x, y0, w, h, color, extra = "") => `<rect${extra} x="${x.toFixed(1)}" y="${y0.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="${color}"/>`;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${E(L.chart)}"><line x1="0" x2="${W}" y1="${base}" y2="${base}" stroke="var(--divider-color)"/>`;
    if (seen.length) s += `<text x="0" y="11" class="on">${E(upper(seen[0].label))}</text>`;
    if (split) s += `<line x1="${from - 5}" x2="${from - 5}" y1="18" y2="${H}" stroke="var(--divider-color)" stroke-dasharray="3 3"/>`
      + `<text x="${W}" y="11" text-anchor="end">${E(F(D.expected, { day }))}</text>`;
    seen.forEach((r, i) => {
      const mid = wide * i + wide / 2, w = wide * 0.42;
      const tip = [r.from + "–" + r.to, ...[[L.solar, r.direct], [D.battery, r.battery], [L.grid, r.grid], [D.made, r.solar]].map(([name, kwh]) => name + " " + fmt(kwh, 2) + " kWh")].join(" · ");
      s += `<g class="bt-seen"><title>${E(tip)}</title>` + box(mid - wide * 0.42, base - y(r.solar), wide * 0.84, y(r.solar), "var(--bt-solar)", ' class="bt-made" fill-opacity=".22"');
      let at = base;
      for (const [kwh, color] of [[r.direct, "solar"], [r.battery, "battery"], [r.grid, "grid"]]) {
        const h = y(kwh);
        if (h < 0.5) continue;
        s += box(mid - w / 2, at - h, w, Math.max(0.5, h - (at === base ? 0 : 2)), `var(--bt-${color})`);
        at -= h;
      }
      s += `<text x="${mid.toFixed(1)}" y="${(base - Math.max(y(r.solar), y(r.hp)) - 5).toFixed(1)}" text-anchor="middle" class="on">${r.own}%</text>`
        + `<text x="${mid.toFixed(1)}" y="${base + 15}" text-anchor="middle" class="on">${E(r.from)}</text></g>`;
    });
    const at = (r) => starts.indexOf(r), close = v && v.moves && Math.abs(at(v.best) - at(v.usual)) < 2;
    const shown = (r, share) => slot < 27 ? r === v.best || r === v.usual && !close : r === v.best || r === v.usual || !narrow || share >= 10;
    starts.forEach((r, i) => {
      const x = from + slot * i + (slot - bar) / 2, all = y(r.kwh), own = Math.min(all, y(r.solar_kwh));
      const share = Math.round((100 * r.solar_kwh) / r.kwh), marked = r === v.best || r === v.usual;
      const tip = [r.start, F(L.of, { a: fmt(r.solar_kwh, 1), b: fmt(r.kwh, 1), p: share }) + " " + L.solar.toLowerCase(), "COP " + fmt(r.cop, 1),
        r.cost === null ? "" : cash(r.cost), r.why ? L.why[r.why] : ""].filter(Boolean).join(" · ");
      const gap = own > 3 && all - own > 3 ? 2 : 0;
      s += `<g class="${r.why ? "bt-off" : ""}"><title>${E(tip)}</title><rect x="${(from + slot * i).toFixed(1)}" y="${top - 18}" width="${slot.toFixed(1)}" height="${H - top + 18}" fill="transparent"/>`
        + (all - own > 0.5 ? box(x, base - all, bar, all - own - gap, "var(--bt-grid)") : "")
        + (own > 0.5 ? box(x, base - own, bar, own, "var(--bt-solar)", ' class="bt-own"') : "")
        + (share > 0 && !r.why && shown(r, share) ? `<text x="${(x + bar / 2).toFixed(1)}" y="${(base - all - 5).toFixed(1)}" text-anchor="middle" class="${marked ? "on" : ""}">${share}%</text>` : "")
        + `<text x="${(x + bar / 2).toFixed(1)}" y="${base + 15}" text-anchor="middle" class="${marked ? "on" : ""}">${E((starts.length > 9 || seen.length && narrow) && r.start.endsWith(":00") ? r.start.slice(0, 2) : r.start)}</text></g>`;
      if (r === v.best) s += `<rect class="bt-mark" x="${(x - 4).toFixed(1)}" y="${(base + 20).toFixed(1)}" width="${(bar + 8).toFixed(1)}" height="4" rx="2" fill="var(--bt-solar)"/>`;
      else if (r === v.usual) s += `<rect class="bt-mark" x="${(x - 3).toFixed(1)}" y="${(base + 20).toFixed(1)}" width="${(bar + 6).toFixed(1)}" height="4" rx="2" fill="var(--secondary-text-color)"/>`;
    });
    return s + "</svg>";
  }

  function render(plan, lang, hass, narrow, measured) {
    const v = view(plan, lang), seen = runs(measured, lang, hass), last = seen[seen.length - 1];
    if (!v && !last) return "";
    const E = P.model.esc, F = P.model.fill, L = WORDS[lang] || WORDS.en, D = L.measured, notes = [], wins = [];
    const fmt = (n, d) => (n === null || n === undefined ? "—" : new Intl.NumberFormat(lang, { minimumFractionDigits: d, maximumFractionDigits: d }).format(n));
    const cash = P.model.money(hass, lang), { c, usual, best, moves } = v || {};
    let day = "", head = "";
    if (v) {
      const min = c.minutes, length = min < 60 ? min + " min" : Math.floor(min / 60) + " h " + String(min % 60).padStart(2, "0");
      /* 2024-01-01 was a Monday */
      day = upper(new Intl.DateTimeFormat(lang, { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2024, 0, 1 + Math.max(0, DAYS.indexOf(c.weekday))))));
      const more = best.solar_kwh - usual.solar_kwh, less = usual.kwh - best.kwh, saved = usual.cost === null || best.cost === null ? 0 : usual.cost - best.cost;
      if (moves && more >= 0.1) wins.push(F(L.win, { solar: fmt(more, 1) }));
      if (moves && less >= 0.1) wins.push(F(L.less, { kwh: fmt(less, 1) }));
      if (moves && saved >= 0.01) wins.push(F(L.cheaper, { cost: cash(saved) }));
      const why = moves && { tank_low: L.wait, no_use: L.quiet }[plan.wait];      /* #1610, #1612 */
      if (!c.solar_known) notes.push(L.no_solar);
      else if (v.starts.every((r) => r.solar_kwh < 0.1)) notes.push(L.sunless);
      if (moves && c.price_known && more >= 0.3 && saved < 0.01) notes.push(L.no_credit);
      if (!c.price_known) notes.push(L.no_price);
      head = `<p class="bt-main">${E(F(moves ? L.best : L.same, { best: best.start, usual: usual.start }))}</p>`
        + (why ? `<p class="bt-note bt-wait"><b>${E(F(why, { best: best.start, usual: usual.start }))}</b></p>` : "")
        + `<p class="bt-note">${E(F(L.run, { day, heat: fmt(c.heat_kwh, 1), min: length }))}</p>`
        + (wins.length ? `<ul class="bt-wins">${wins.map((w) => `<li>${E(w)}</li>`).join("")}</ul>` : "");
    }
    if (last) head += `<p class="bt-note bt-measured"><b>${E(F(last.stored ? D.both : D.main, { day: upper(last.label.split(",")[0]), from: last.from, to: last.to, p: last.own, kwh: fmt(last.hp, 1) }))}</b>${last.live ? " " + E(D.live) : ""}</p>`;
    const own = (r) => F(L.of, { a: fmt(r.solar_kwh, 1), b: fmt(r.kwh, 1), p: Math.round((100 * r.solar_kwh) / r.kwh) });
    const line = (label, get, real) => `<tr><th scope="row">${E(label)}</th>` + (last ? `<td>${E(real)}</td>` : "")
      + (v ? `<td>${E(get(usual))}</td>` : "") + (moves ? `<td class="bt-pick">${E(get(best))}</td>` : "") + "</tr>";
    const none = () => "—", key = (color, name, extra = "") => `<span><i style="background:var(--bt-${color})${extra}"></i>${E(name)}</span>`;
    return `<style>${style}</style><section class="hw-best"><h4>${E(L.title)}</h4>` + head + chart(L, v, seen, day, fmt, cash, narrow)
      + `<div class="bt-legend">${key("solar", L.solar)}${last?.stored ? key("battery", D.battery) : ""}${key("grid", L.grid)}${last ? key("solar", D.made, ";opacity:.3") : ""}</div>`
      + `<table><thead><tr><th></th>${last ? `<th>${E(upper(last.label))}<b>${E(last.from)}</b></th>` : ""}${v ? `<th>${E(L.usual)}<b>${E(usual.start)}</b></th>` : ""}${moves ? `<th class="bt-pick">${E(L.pick)}<b>${E(best.start)}</b></th>` : ""}</tr></thead><tbody>`
      + line(L.solar, own, last && F(L.of, { a: fmt(last.direct, 1), b: fmt(last.hp, 1), p: last.sun }))
      + (last?.stored ? line(D.battery, none, fmt(last.battery, 2) + " kWh") : "")
      + line(L.grid, (r) => fmt(Math.max(0, r.kwh - r.solar_kwh), 1) + " kWh", last && fmt(last.grid, 2) + " kWh")
      + (last ? line(D.made, none, fmt(last.solar, 1) + " kWh") : "")
      + (c?.price_known ? line(L.cost, (r) => (r.cost === null ? "—" : cash(r.cost)), "—") : "")
      + line(L.cop, (r) => fmt(r.cop, 1), last && fmt(last.cop, 1)) + line(L.out, (r) => fmt(r.t_out, 0) + " °C", last && (last.out === null ? "—" : fmt(last.out, 0) + " °C")) + "</tbody></table>"
      + notes.map((n) => `<p class="bt-note">${E(n)}</p>`).join("")
      + `<p class="muted">${E([v ? L.how : "", last ? D.how : ""].filter(Boolean).join(" "))}</p></section>`;
  }

  P.besttime = { render, view, WORDS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
