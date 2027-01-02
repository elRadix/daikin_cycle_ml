# Learned hot water · #651

## English

Open **Planner & Control → Hot water → Weekly pattern**. The map shows how often a draw occurred in each half hour over eight weeks. Recent weeks count more. Expand **Expected draws** to compare the frequency with the number of observed weekdays (×). A 100% slot seen once is weak evidence. Advice starts after seven sufficiently covered days with draws.

The Extra hot water preview and Smart Hot Water need seven observed days. A weekday with one or two of them also uses similar days (Monday to Friday, or the weekend); the larger draw counts.

When a learned plan is available, the draws it covers show the same temperature as the next reheat. Other rows show the weekly estimate. Check the tank volume and R5T reading first. A single probe can lag or miss small draws because of stratification. The kWh estimate comes from the temperature drop. The temperature column estimates the reheat needed to cover cumulative draws, 20% reserve and modeled losses. A dash means the heat pump capacity is unknown or insufficient. Savings are estimates.

Onecta holiday dates on the bound tank or its gateway exclude observed holiday days from learning, even after restart. A full day without draws pauses native smart boosts only with sustained live readings. Two or more possible small uses in that day, such as washbasins, prevent the pause; a single one can still be missed (#1735). Normal Daikin heating and disinfection remain in charge.

With Native Control already enabled for an ESPAltherma v2 RAM target in Extra mode, the learned limit can reduce or skip an authorized boost. It requires a matching Onecta schedule, at least three observed occurrences of the weekday, at least 60% frequency, recent capacity and loss evidence, and the existing safety checks. It cannot lower the permanent setpoint or edit the schedule. An undersized reserve may leave too little hot water. Verify comfort in Advice mode before opting in.

### Hot Water Learning v2

In **Planner & Control → Hot water**, check **Hot water learning** for the next expected draw and today's estimated thermal demand. Detected demand is the sum so far. The observed frequency describes similar days in the training data. It is an estimate based on the tank probe, so it cannot identify who used water or guarantee a shower time.

- Learning uses up to eight weeks. It excludes holidays, incomplete days, draws that finish across midnight, days with less than 80% direct coverage and gaps longer than 15 minutes. It respects local day length. Seven days with draws allow forecasts. A dash means no estimate.
- The adaptive predictor separates weekday and weekend routines, keeps repeated draws separate and checks for changes over three comparable days. When a weekday is variable and its timing agrees within 30 minutes with comparable days, it pools the timing without changing occurrence or energy estimates; distinct and shifted routines keep their own timing. It can mistake a temporary change for a lasting one. Newly detected draws update the remaining forecast. Corrections and expired history force a replay. Restarting rebuilds the model from stored samples.
- **Forecast quality** retrospectively reconstructs each eligible day using earlier event dates. Each prediction can match one inferred draw within 30 minutes. Precision is the share of predictions matched. Recall is the share of draws matched. Daily error averages the absolute difference in thermal kWh. Counts include scored days only. The 7/30-day rows score the reconstructed historical strategy, not today’s choice. The separate model comparison covers up to 14 scored days. Later reheats and the retained-history calibration may revise earlier draw estimates, so these rows are not forecasts frozen before the scored day, independent tap measurements or field qualification. Ordered matching of consecutive draws remains an offline comparison only; it is not selected by the Planner or used for reserve or control. Strict prospective qualification requires recording the forecast before the day and comparing it with later finalised labels.
- The last 14 scored days determine the advisory model. Adaptive timing requires at least seven scored days, five observed and five predicted events, no worse precision, matches or average daily error, and improved matches or error. Otherwise the half-hour weekly rule remains in use. This retrospective selection does not authorize adaptive reserve steering.
- The adaptive forecast is advisory. The candidate reserve uses the 90th percentile of positive daily shortfalls (including zero for days without a shortfall, omitting days without forecasts; at least seven forecast days; with fewer than 10 days the single worst one is left out). It can only raise the existing reserve floor after the separate prospective qualification below. Existing native control still needs an eligible schedule, capacity, hygiene, freshness, authorization and return checks. Learning grants no device permissions.
- Shower equivalents use 40 L of mixed water at 40 °C per shower, with 10 °C inlet water, the usable share, reserve and one hour of estimated loss when known. A fresh upper R8T on a known layout can reduce this display estimate. A missing, stale or invalid upper probe cannot establish usable stock. A lower partial reheat or an unobserved latest endpoint cannot certify a full cylinder; learned conservative stock remains in use. A small or delayed temperature change can miss a shower while the tank is stratified; a subsequent partial reheat cannot establish that shower’s exact timing or energy. A tap-flow meter or independent usage evidence is needed to validate event detection. The probe difference cannot raise a control target. Reheat time uses learned compressor output and standing loss.
- Reheat heat-balance reconciliation and stock calibration use genuine tank reports once observed capture is available. Held or reconstructed contemporary samples do not certify new reheat endpoints or recovered small-use intervals; earlier legacy history remains an estimate for continuity. A recovered event is not a directly metered shower. Reconciled events retain the later reheat evidence timestamp and the original provisional energy (if detected); a recovered event only becomes available when that later reheat qualifies. The `weak_use_candidates` diagnostic lists intervals of unusual high-temperature decline after a reheat with continuous direct observations, outside detected draws. These may represent small or poorly visible uses, stratification, mixing or sensor noise; they have no water volume or energy, and never enter draw counts, reserves, forecasts or controls.
- Estimated weekly savings come from setpoint advice. Metered change subtracts recent DHW electricity from the preceding week. It requires two fully observed weeks and meter readings covering at least 90% of each recorded cycle. Missing or reconstructed readings can prevent comparison. Weather, use and other changes affect this number. It cannot establish savings caused by the controller.

**Prospective evidence (#1704).** The separate `learning_v2.prospective` summary measures next-day forecasts actually saved locally before the target day. One forecast is frozen per civil day at the first qualifying prior-day learning update; refits, later data and restarts do not replace it. A draft must be durably saved before the horizon begins; if that cannot be confirmed, it remains unscored (`unpersisted`), never promoted retrospectively. Scoring waits three days after the target day ends so that later reheat-based draw estimates have time to mature. The first eligible score is then frozen; incomplete or unavailable days stay unscored. Source, tank volume, timezone or source-mode changes invalidate pending records and separate epochs. Source continuity reflects the configuration observed during sampling, not an independent hardware identity guarantee. The local ledger keeps at most 56 days of scores plus imminent days. Only aggregates appear in the sensor and diagnostics; forecast rows and source fingerprints stay in the local database. The prospective occurrence, timing, calibrated comparison and risk-shadow results do not replace the incumbent plan or grant control permission. Adaptive reserve steering is separately gated: the incumbent must select adaptive advice, and a durable current-source/current-epoch paired baseline/adaptive comparison issued before the target day must mature on clean, correctly attributed runs and satisfy the same comparative quality gate. Missing, unpersisted, unsettled, retrospective, manual/confounded or unattributed outcomes cannot qualify it. A qualifying shortfall estimate can only increase the existing reserve floor; a source/epoch change withdraws it. The individual native safety and return checks remain mandatory. Native mode boosts also require a recent directly reported normal tank target (selected local unit target first, then its bound ESPAltherma v2 unit sensor, then bound Onecta). Stale cached or restored targets and the highest observed reheat cannot establish the configured relative boost limit. Scores are against inferred draw estimates, not direct tap measurements.

On the current beta branch, the optional research compares 7-, 14-, 28- and up-to-56-day windows, reports comparable context and abstentions, and keeps genuine no-use and midnight-spanning research separate from control and primary labels. A training window length is not a scored-day count. The room-recovery comfort-window timing recommendation is advisory only.

Run `python -m tools.benchmark_dhw_learning` in the test environment to compare synthetic morning routines and time cold versus cached replay. The timing excludes database access, sample preparation and device operations.

## Nederlands

Open **Planner & Control → Warm water → Weekpatroon**. De kaart toont per halfuur hoe vaak er warm water werd gebruikt in de afgelopen acht weken. Recente weken wegen zwaarder. Onder **Verwacht warmwaterverbruik** staat × voor het aantal gemeten weekdagen. Na zeven voldoende gemeten dagen met verbruik verschijnt advies.

Controleer het boilervolume en R5T. Door temperatuurverschillen tussen de waterlagen kan de sensor kleine tappingen missen of te laat meten. De geschatte opwarmtemperatuur omvat het verbruik tot dan, 20% reserve en warmteverlies. Een streepje betekent dat de capaciteit onbekend of onvoldoende is. De besparing is een schatting.

Gemeten Onecta-vakantiedagen tellen niet mee. Na 24 uur met voldoende metingen zonder tapping pauzeren automatische boosts. Bij ESPAltherma v2 kan de regeling een toegestane extra boost begrenzen of overslaan. Het vaste setpoint en de ontsmetting blijven ongewijzigd. Controleer het comfort eerst in de adviesstand om een tekort te vermijden.

## Français

Ouvrez **Planner → Eau chaude → Profil hebdomadaire**. La carte montre la fréquence des puisages par demi-heure sur huit semaines, avec plus de poids pour les semaines récentes. Dans **Puisages prévus**, × indique le nombre de jours observés pour ce jour de la semaine. Les conseils commencent après sept jours suffisamment mesurés avec puisage.

Vérifiez le volume et la sonde R5T. La stratification peut masquer ou retarder la détection. La température estimée couvre les puisages cumulés, 20 % de réserve et les pertes. Un tiret indique une capacité inconnue ou insuffisante. Les économies sont estimées.

Les jours de vacances Onecta détectés sont exclus. Après 24 h de mesures suffisantes sans puisage, les relances automatiques sont suspendues. Sur ESPAltherma v2, la commande peut limiter ou éviter une relance supplémentaire autorisée. La consigne permanente et la désinfection restent inchangées. Vérifiez le confort en mode conseil pour éviter un manque d’eau chaude.

## Italiano

Apri **Planner → Acqua calda → Profilo settimanale**. La mappa mostra la frequenza dei prelievi ogni mezz’ora nelle ultime otto settimane, dando più peso alle settimane recenti. In **Prelievi previsti**, × indica quanti giorni dello stesso tipo sono stati osservati. I consigli iniziano dopo sette giorni con dati sufficienti e prelievi.

Verifica il volume e la sonda R5T. La stratificazione può nascondere o ritardare il rilevamento dei prelievi. La temperatura stimata include i prelievi cumulativi, una riserva del 20% e le perdite. Un trattino indica capacità ignota o insufficiente. I risparmi sono stime.

I giorni di vacanza Onecta rilevati sono esclusi. Dopo 24 ore di misure sufficienti senza prelievi, il riscaldamento extra automatico viene sospeso. Su ESPAltherma v2 il controllo può limitare o evitare un ciclo extra autorizzato. La temperatura permanente e la disinfezione restano invariate. Verifica prima il comfort in modalità consiglio per evitare carenze di acqua calda.

## Native Control · Learned

**English** — Select **Control → Smart hot water → Learned** on a native profile. Start in Advice. Choose Ask or Act and complete the separate device review to permit changes. Existing profiles keep their original strategy. On ESPAltherma v2 the maximum change in either direction is the configured boost in K. Only the scheduled window can reduce the RAM target. The original value returns after the window, on reaching the target or if the plan loses approval. In Ask, approve the return too. If readback fails, check the device and the recovery notice before resuming.

The planner compares the next scheduled reheat with earlier full hours. It counts all learned use through the following reheat, also draws at changing times. A planned disinfection is not counted as a reheat. The reserve is the largest of 1 kWh, 20% and the extra use on three of four such days. It further uses 80% usable tank capacity, standing loss, compressor-only performance and the observed temperature ceiling. It requires a verified active schedule and at least five sustained compressor-only runs. A cheaper time must save at least 0.01 in tariff currency without increasing estimated electricity consumption. Solar credit uses spare production after household and battery needs and accounts for export compensation. Missing prices keep the scheduled time. An active EMHASS tank link prevents this strategy from issuing a competing command.

P1/P2 and Onecta can only request a boost mode with independent confirmation that the equipment enforces exactly the planned limit. There is no arbitrary numeric write on those routes. A forecast is not a command or proof of savings.

**Nederlands** — Kies **Bediening → Slim warm water → Aangeleerd** bij een nieuw native profiel. Begin met advies. Voor Vragen of Automatisch is aparte toestemming nodig. De regeling vergelijkt het COP, de tarieven en het zonneoverschot na huisverbruik en batterij. Bij ESPAltherma v2 begrenst de ingestelde boost zowel verhogingen als verlagingen. Verlagen kan alleen tijdens de geplande opwarming. Bevestig in de vraagmodus ook het herstel. P1/P2 en Onecta vereisen een onafhankelijk bevestigde boostlimiet die exact overeenkomt met de doeltemperatuur.

**Français** — Dans le profil natif, choisissez **Commande → Eau chaude intelligente → Apprentissage**. Commencez en mode conseil. Les modes Demander et Automatique exigent une autorisation séparée. Le calcul compare le COP, les tarifs et le surplus solaire après consommation du foyer et de la batterie. Sur ESPAltherma v2, la limite de hausse s’applique aussi à la baisse, possible uniquement à l’heure prévue. En mode Demander, confirmez aussi le rétablissement. Pour P1/P2 et Onecta, la limite du mode de chauffe doit être confirmée indépendamment et correspondre exactement à la cible.

**Italiano** — Nel profilo nativo scegli **Controllo → Acqua calda intelligente → Appreso**. Inizia in modalità consiglio. Chiedi e Automatico richiedono un’autorizzazione separata. Il calcolo confronta COP, tariffe e surplus solare dopo i consumi domestici e la batteria. Su ESPAltherma v2 il limite di aumento vale anche per le riduzioni, possibili solo all’orario previsto. In modalità Chiedi conferma anche il ripristino. P1/P2 e Onecta richiedono un limite di riscaldamento confermato indipendentemente e identico alla temperatura prevista.

## Learned timing · Onecta

**English** — Choose **Learned timing** separately to allow a later Onecta start. The Hot Water tab shows this as an optional alternative. The planner tests half-hour delays up to four hours, leaving at least 90 minutes before the first expected draw. It checks reserve, measured compressor capacity, weather, prices, schedule conflicts and hygiene status. Both estimated electricity use and cost must stay equal or decrease. The original duration and temperature stay unchanged. A move temporarily writes the schedule. If reserve drops, telemetry goes stale, or another hot-water request takes priority, the controller requests restoration early. In Ask mode approve the return too. Check recovery if readback fails. Restoring a schedule after a missed start does not guarantee immediate heating. An active EMHASS hot-water link blocks the move.

**Nederlands** — Kies **Aangeleerd tijdstip** apart om een Onecta-blok later te starten. Warm water toont de optie met tijdstip en temperatuur. De planner laat minstens 90 minuten vóór het verwachte verbruik en bewaart de duur en temperatuur. Het schema wordt tijdelijk gewijzigd. Bevestig ook het herstel in de vraagmodus. Controleer bij een leesfout het schema op het toestel.

**Français** — Choisissez **Horaire appris** pour autoriser un départ Onecta plus tardif. Eau chaude affiche cette option avec l’heure et la température. La durée et la consigne sont conservées, avec au moins 90 minutes avant le puisage prévu. La programmation est modifiée temporairement. En mode Demander, confirmez aussi le rétablissement. Vérifiez le programme sur l’appareil en cas d’erreur de lecture.

**Italiano** — Seleziona **Orario appreso** per autorizzare un avvio Onecta posticipato. Acqua calda mostra questa opzione con ora e temperatura. La durata e la temperatura rimangono invariate, con almeno 90 minuti prima del prelievo previsto. Il programma viene modificato temporaneamente. In modalità Chiedi conferma anche il ripristino. In caso di errore di lettura controlla il programma sul dispositivo.

## Timing checks

The controller checks the active Onecta schedule again before moving a block. Switching the selector off or changing it cancels permission for a new move. During a refresh, the previous schedule keeps its original timestamp.

A previously planned solar hour can still qualify during the first 120 seconds. Only the remaining fraction of a full-hour forecast counts. Freshness, battery and tariff checks still apply.

When P1/P2 reports an enabled disinfection timer, learned planning protects the reported interval plus one hour before and two hours after. If the operation day is unknown the check applies every day. Missing start or duration blocks optimization. An explicitly disabled timer still requires a recent recorded tank temperature of at least 60 °C within the existing eight-day observation window. That reading alone cannot confirm a completed disinfection cycle. Native device clearance remains mandatory. The controller never changes the disinfection settings.

## Seven-day control

**English** — In **Planner & Control → Hot water → Weekly pattern**, open **Next 7 days**.
Each row pairs a scheduled reheat with the first expected draw. Its target covers
all recurring draws until the following reheat, including across midnight and
the Sunday–Monday boundary. The calculation uses measured standing losses,
80% usable capacity and a reserve of at least 1 kWh or 20% of demand, whichever
is greater. A **Schedule** row leaves that block to Daikin. For example, there
may be too few observations, a disinfection window or insufficient capacity.
The estimates roll forward with each refresh. Only the next eligible start
is priced against current weather, tariffs and surplus solar.

For an authorized native **Learned** profile in **Act**, each eligible window
runs automatically and the controller verifies changes and returns. **Ask**
still requires approval. The forecast itself gives no permission to write.
No permanent weekly program is uploaded. An active, verified Daikin schedule
provides the baseline. Missing telemetry, holidays, conflicting ownership or
a failed device check can leave the pump on that baseline. A missed window
does not authorize a catch-up command. Check the recovery notice and actual
device state after failed confirmation.

For public testing use **Off** or **Advise**. Compare the table with the
tank history and confirm the model, cylinder volume and local schedule.
Automatic runs have been tested with simulated devices. Actual comfort,
disinfection, backup heater use, restoration and savings need field checks.

**Nederlands** — Open **Warm water → Weekpatroon → Komende 7 dagen**. Elke
rij toont de opwarming, de eerste verwachte afname en de geschatte temperatuur
tot de volgende opwarming. Bij **Schema** blijft Daikin aan zet. Alleen een
apart vrijgegeven regeling kan automatisch bijsturen. Controleer eerst in
de adviesstand of het verbruik en de reserve kloppen.

**Français** — Dans le profil hebdomadaire, ouvrez **7 prochains jours**.
Chaque ligne associe la chauffe au premier puisage prévu et à une température
estimée jusqu’à la chauffe suivante. **Programme** laisse la priorité à Daikin.
Vérifiez en mode conseil la réserve et la consommation. La commande automatique
nécessite une autorisation distincte.

**Italiano** — Apri **Prossimi 7 giorni** nel profilo settimanale. Ogni riga
mostra il riscaldamento, il primo prelievo previsto e la temperatura stimata
fino al ciclo successivo. **Programma** lascia il controllo a Daikin. Verifica
prima la riserva in modalità consiglio. Il controllo automatico richiede
un’autorizzazione separata.

**Deutsch** — Öffne **Nächste 7 Tage** im Wochenprofil. Jede Zeile zeigt die
Aufheizung, die erste erwartete Entnahme und den geschätzten Sollwert bis zur
nächsten Aufheizung. Bei **Zeitplan** hat Daikin Vorrang. Prüfe die Reserve
zuerst im Beratungsmodus. Die Automatik erfordert eine separate Freigabe.
