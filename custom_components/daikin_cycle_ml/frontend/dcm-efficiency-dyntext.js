/*
 * Daikin Efficiency card — texts of the tracker verdicts that tell a water
 * still warming up from a heat pump that cannot keep up (#623), EN / NL /
 * FR / IT. Split from dcm-efficiency-verdicts.js (500-line limit); merged
 * into P.verdicts when the card is defined (daikin-efficiency-card.js).
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: {
      w_low_load: "ΔT stayed low for {minutes} min at low output ({kw} kW now). This can be normal. Keep the required circulation.",
      w_steady_low: "ΔT stayed below {low} K for {minutes} min at similar output. Check both temperature readings against similar heating runs. This alone does not establish excessive flow.",
      w_steady_high: "ΔT stayed above {high} K for {minutes} min at similar output. Check the readings and reported flow. If rooms stay cold, ask the installer to check circulation.",
      trk_far_above_cold: "Far above the target ({abs} K) over the last {win} min of settled heating, while the room stays cold: the heat does not get from the water into the room. Not a lower demand: see Main advice.",
      trk_above_wait: "{abs} K above the target {target} °: not enough recorded settled heating to judge ({win} of {need} min in the last hour). Often the water is still hot from a hot-water run or the compressor sits at its lowest speed.",
      trk_collecting: "{abs} K below the target {target} °: not enough recorded settled heating to judge ({win} of {need} min in the last hour; warm-ups, defrosts and hot water do not count).",
      cl_below_wait: "The water now is {abs} K below the fitted curve ({lwt} ° vs {exp} °) while it is still on its way (see the target tracker): judged once it levels off.",
      trk_rising: "Warming up: {abs} K below the target {target} ° and rising {rise} K per 10 min, on target in about {eta} min. Normal after a start, a hot-water run or a higher target; judged once the water levels off.",
      trk_raised: "The target went up {step} K in the last 30 minutes: the water follows it ({abs} K below). Judged once it levels off.",
      trk_recover: "Back from a defrost: the water is {abs} K below the target and climbs back. Judged 20 minutes after the defrost.",
      trk_held: "{abs} K below the target {target} ° with the compressor at {pct} % of its top speed ({rps} of {top} rps): the unit holds back on purpose (its own ramp, or less heat asked because the room is warm enough). Not a lack of capacity.",
      trk_buh_help: "The backup heater helps while the water warms up ({abs} K below the target, compressor at {rps} rps). The unit's own settings let it in; the heat pump itself is not at its limit. Only when this happens every day outside starts and defrosts, check the backup-heater settings (balance temperature).",
      trk_buh: "The backup heater helps: the water stays {abs} K below the target, no longer rising, with the compressor near its top speed ({rps} rps). The heat pump alone cannot reach the curve in this weather.",
    },
    nl: {
      w_low_load: "De ΔT bleef {minutes} min laag bij een laag verwarmingsvermogen (nu {kw} kW). Dat kan normaal zijn. Houd de vereiste circulatie aan.",
      w_steady_low: "De ΔT bleef {minutes} min onder {low} K bij vergelijkbaar vermogen. Vergelijk beide temperatuurmetingen met soortgelijke verwarmingscycli. Dit bewijst geen te hoog debiet.",
      w_steady_high: "De ΔT bleef {minutes} min boven {high} K bij vergelijkbaar vermogen. Controleer de metingen en het debiet. Blijven de kamers koud, laat de installateur de circulatie controleren.",
      trk_far_above_cold: "Ver boven het doel ({abs} K) over de laatste {win} min stabiel verwarmen, terwijl de kamer koud blijft: de warmte komt niet van het water in de kamer. Geen lagere vraag: zie Belangrijkste advies.",
      trk_above_wait: "{abs} K boven het doel {target} °: te weinig stabiele verwarmingshistorie voor een oordeel ({win} van {need} min in het laatste uur). Vaak is het water nog warm van een warmwaterbeurt of draait de compressor op zijn laagste toerental.",
      trk_collecting: "{abs} K onder het doel {target} °: te weinig stabiele verwarmingshistorie voor een oordeel ({win} van {need} min in het laatste uur; opwarmen, ontdooien en warm water tellen niet).",
      cl_below_wait: "Het water nu ligt {abs} K onder de berekende lijn ({lwt} ° vs {exp} °) terwijl het nog onderweg is (zie het doel volgen): beoordeeld zodra het stabiel is.",
      trk_rising: "Opwarmen: {abs} K onder het doel {target} ° en stijgend met {rise} K per 10 min, over ongeveer {eta} min op doel. Normaal na een start, warm water of een hoger doel; beoordeeld zodra het water stabiel is.",
      trk_raised: "Het doel ging de laatste 30 minuten {step} K omhoog: het water volgt ({abs} K eronder). Beoordeeld zodra het stabiel is.",
      trk_recover: "Terug van een ontdooiing: het water zit {abs} K onder het doel en klimt terug. Beoordeeld 20 minuten na de ontdooiing.",
      trk_held: "{abs} K onder het doel {target} ° terwijl de compressor op {pct} % van zijn topsnelheid draait ({rps} van {top} rps): de unit houdt bewust in (eigen opbouw, of minder warmte gevraagd omdat de kamer warm genoeg is). Geen tekort aan vermogen.",
      trk_buh_help: "De bijverwarming helpt terwijl het water opwarmt ({abs} K onder het doel, compressor op {rps} rps). De eigen instellingen van de unit laten hem toe; de warmtepomp zelf zit niet op zijn grens. Alleen als dit elke dag buiten starts en ontdooiingen gebeurt: controleer de instellingen van de bijverwarming (evenwichtstemperatuur).",
      trk_buh: "De bijverwarming helpt mee: het water blijft {abs} K onder het doel, stijgt niet meer, terwijl de compressor bijna op topsnelheid draait ({rps} rps). De warmtepomp alleen haalt de stooklijn bij dit weer niet.",
    },
    fr: {
      w_low_load: "Le ΔT est resté faible pendant {minutes} min à faible puissance ({kw} kW actuellement). Cela peut être normal. Maintenez la circulation requise.",
      w_steady_low: "Le ΔT est resté sous {low} K pendant {minutes} min à puissance comparable. Comparez les deux températures avec celles de cycles similaires. Cela ne prouve pas un débit excessif.",
      w_steady_high: "Le ΔT est resté au-dessus de {high} K pendant {minutes} min à puissance comparable. Vérifiez les mesures et le débit. Si les pièces restent froides, faites contrôler la circulation par votre installateur.",
      trk_far_above_cold: "Loin au-dessus de la cible ({abs} K) sur les dernières {win} min de chauffage stable, alors que la pièce reste froide : la chaleur ne passe pas de l'eau à la pièce. Pas un besoin plus faible : voir Conseil principal.",
      trk_above_wait: "{abs} K au-dessus de la cible {target} ° : historique de chauffage stable insuffisant pour conclure ({win} sur {need} min dans la dernière heure). Souvent l'eau est encore chaude après l'eau chaude sanitaire ou le compresseur est à sa vitesse minimale.",
      trk_collecting: "{abs} K sous la cible {target} ° : historique de chauffage stable insuffisant pour conclure ({win} sur {need} min dans la dernière heure ; montées en température, dégivrages et eau chaude ne comptent pas).",
      cl_below_wait: "L'eau est {abs} K sous la courbe calculée ({lwt} ° contre {exp} °) alors qu'elle monte encore (voir le suivi de la cible) : jugé quand elle se stabilise.",
      trk_rising: "Montée en température : {abs} K sous la cible {target} ° et en hausse de {rise} K par 10 min, sur la cible dans environ {eta} min. Normal après un démarrage, de l'eau chaude ou une cible plus haute ; jugé quand l'eau se stabilise.",
      trk_raised: "La cible a monté de {step} K ces 30 dernières minutes : l'eau la suit ({abs} K en dessous). Jugé quand elle se stabilise.",
      trk_recover: "Retour d'un dégivrage : l'eau est {abs} K sous la cible et remonte. Jugé 20 minutes après le dégivrage.",
      trk_held: "{abs} K sous la cible {target} ° avec le compresseur à {pct} % de sa vitesse maximale ({rps} sur {top} rps) : l'unité se retient volontairement (sa propre montée, ou moins de chaleur demandée car la pièce est assez chaude). Pas un manque de puissance.",
      trk_buh_help: "L'appoint aide pendant que l'eau chauffe ({abs} K sous la cible, compresseur à {rps} rps). Les réglages de l'unité l'autorisent ; la pompe à chaleur elle-même n'est pas à sa limite. Seulement si cela arrive chaque jour hors démarrages et dégivrages, vérifiez les réglages de l'appoint (température d'équilibre).",
      trk_buh: "L'appoint aide : l'eau reste {abs} K sous la cible, ne monte plus, avec le compresseur presque à sa vitesse maximale ({rps} rps). La pompe à chaleur seule n'atteint pas la loi d'eau par ce temps.",
    },
    it: {
      w_low_load: "Il ΔT è rimasto basso per {minutes} min a bassa potenza (ora {kw} kW). Può essere normale. Mantieni la circolazione richiesta.",
      w_steady_low: "Il ΔT è rimasto sotto {low} K per {minutes} min a potenza simile. Confronta le due temperature con quelle di cicli simili. Questo non dimostra una portata eccessiva.",
      w_steady_high: "Il ΔT è rimasto sopra {high} K per {minutes} min a potenza simile. Verifica le letture e la portata. Se gli ambienti restano freddi, chiedi all’installatore di controllare la circolazione.",
      trk_far_above_cold: "Molto sopra l'obiettivo ({abs} K) negli ultimi {win} min di riscaldamento stabile, mentre la stanza resta fredda: il calore non passa dall'acqua alla stanza. Non un fabbisogno minore: vedi Consiglio principale.",
      trk_above_wait: "{abs} K sopra l'obiettivo {target} °: storico di riscaldamento stabile insufficiente per una valutazione ({win} di {need} min nell'ultima ora). Spesso l'acqua è ancora calda dopo l'acqua sanitaria o il compressore è alla velocità minima.",
      trk_collecting: "{abs} K sotto l'obiettivo {target} °: storico di riscaldamento stabile insufficiente per una valutazione ({win} di {need} min nell'ultima ora; avvii, sbrinamenti e acqua calda non contano).",
      cl_below_wait: "L'acqua è {abs} K sotto la curva calcolata ({lwt} ° contro {exp} °) mentre sta ancora salendo (vedi il monitoraggio dell'obiettivo): giudicato quando si stabilizza.",
      trk_rising: "In riscaldamento: {abs} K sotto l'obiettivo {target} ° e in salita di {rise} K ogni 10 min, all'obiettivo tra circa {eta} min. Normale dopo un avvio, l'acqua calda o un obiettivo più alto; giudicato quando l'acqua si stabilizza.",
      trk_raised: "L'obiettivo è salito di {step} K negli ultimi 30 minuti: l'acqua lo segue ({abs} K sotto). Giudicato quando si stabilizza.",
      trk_recover: "Di ritorno da uno sbrinamento: l'acqua è {abs} K sotto l'obiettivo e risale. Giudicato 20 minuti dopo lo sbrinamento.",
      trk_held: "{abs} K sotto l'obiettivo {target} ° con il compressore al {pct} % della velocità massima ({rps} su {top} rps): l'unità si trattiene di proposito (la sua rampa, o meno calore richiesto perché la stanza è abbastanza calda). Non manca potenza.",
      trk_buh_help: "La resistenza ausiliaria aiuta mentre l'acqua si scalda ({abs} K sotto l'obiettivo, compressore a {rps} rps). Le impostazioni dell'unità la permettono; la pompa di calore non è al suo limite. Solo se succede ogni giorno fuori da avvii e sbrinamenti, controlla le impostazioni della resistenza (temperatura di equilibrio).",
      trk_buh: "La resistenza ausiliaria aiuta: l'acqua resta {abs} K sotto l'obiettivo, non sale più, con il compressore quasi alla velocità massima ({rps} rps). La sola pompa di calore non raggiunge la curva con questo clima.",
    },
  };

  /* diagnosis texts (P.diagnose.T): t = title, a = action */
  const DX = {
    en: {
      lw_no_raise_reach: "Do not raise the curve: the water is already above its target and the room stays cold, more heat in the water will not reach it (see Main advice).",
      lw_no_raise_wait: "Do not raise the curve yet: the water is still on its way to its target (see Main advice).",
      no_reach_t: "The heat does not reach the room",
      no_reach_a: "The water is {abs} K warmer than its target, yet the room stays at {room} ° for {sp} °. A warmer curve will not help (the unit only starts and stops more). Check for closed valves or thermostatic heads, the flow through the emitters, air in the system, and where the room sensor hangs (not in a cold corner or near an outside wall).",
    },
    nl: {
      lw_no_raise_reach: "Verhoog de stooklijn niet: het water ligt al boven zijn doel en de kamer blijft koud, meer warmte in het water bereikt haar niet (zie Belangrijkste advies).",
      lw_no_raise_wait: "Verhoog de stooklijn nog niet: het water is nog op weg naar zijn doel (zie Belangrijkste advies).",
      no_reach_t: "De warmte bereikt de kamer niet",
      no_reach_a: "Het water is {abs} K warmer dan zijn doel, toch blijft de kamer op {room} ° voor {sp} °. Een hogere stooklijn helpt niet (de unit start en stopt alleen vaker). Controleer dichte kranen of thermostaatknoppen, het debiet door de afgifte, lucht in het systeem en waar de kamervoeler hangt (niet in een koude hoek of tegen een buitenmuur).",
    },
    fr: {
      lw_no_raise_reach: "Ne relevez pas la loi d'eau : l'eau est déjà au-dessus de sa cible et la pièce reste froide, plus de chaleur dans l'eau ne l'atteindra pas (voir Conseil principal).",
      lw_no_raise_wait: "Ne relevez pas encore la loi d'eau : l'eau est encore en route vers sa cible (voir Conseil principal).",
      no_reach_t: "La chaleur n'atteint pas la pièce",
      no_reach_a: "L'eau est {abs} K plus chaude que sa cible, pourtant la pièce reste à {room} ° pour {sp} °. Une loi d'eau plus haute n'aidera pas (l'unité démarre et s'arrête plus souvent). Vérifiez les vannes ou têtes thermostatiques fermées, le débit dans les émetteurs, l'air dans l'installation et l'emplacement de la sonde d'ambiance (pas dans un coin froid ni contre un mur extérieur).",
    },
    it: {
      lw_no_raise_reach: "Non alzare la curva climatica: l'acqua è già sopra il suo obiettivo e la stanza resta fredda, più calore nell'acqua non la raggiunge (vedi Consiglio principale).",
      lw_no_raise_wait: "Non alzare ancora la curva climatica: l'acqua è ancora in arrivo al suo obiettivo (vedi Consiglio principale).",
      no_reach_t: "Il calore non raggiunge la stanza",
      no_reach_a: "L'acqua è {abs} K più calda del suo obiettivo, eppure la stanza resta a {room} ° per {sp} °. Una curva più alta non aiuta (l'unità si avvia e si ferma solo più spesso). Controlla valvole o teste termostatiche chiuse, la portata nei terminali, aria nell'impianto e dove si trova la sonda ambiente (non in un angolo freddo né su un muro esterno).",
    },
  };

  /* once every part is loaded: the verdict and diagnosis tables get these texts */
  function merge() {
    for (const lang of Object.keys(T)) if (P.verdicts && P.verdicts[lang]) Object.assign(P.verdicts[lang], T[lang]);
    for (const lang of Object.keys(DX)) if (P.diagnose && P.diagnose.T[lang]) Object.assign(P.diagnose.T[lang], DX[lang]);
  }

  Object.assign(P, { dyntext: { T, DX, merge } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
