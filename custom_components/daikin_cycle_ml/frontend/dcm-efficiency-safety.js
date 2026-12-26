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
 * §4 + §5: under every blueprint what it still needs (readiness, with
 * where to set it) and its backtest on the last 30 days. Data: readiness /
 * backtest.
 * §8: in summer and while cooling a note on top, and "paused" as the reason
 * of a space-heating blueprint. Data: season.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const T = {
    en: {
      room_mm: "The room temperature is an average of several rooms, but the target is one room's setpoint. The comfort trim compares the two: pick the room that setpoint belongs to (Configure → Sensors), or a room setpoint that suits the average.",
      gate_ok: "Act and Ask: allowed.", gate: "Act and Ask run as Advise until {list}.",
      gate_r: { readiness: "everything above is set", backtest: "the backtest has a figure", advise_days: "it has advised for {n} days ({d} so far)", shadow_score: "one of its advices is scored" },
      rd_ok: "Ready: all {n} things it needs are there.", rd_part: "Ready {r} of {n}. Missing: {list}.",
      rd_it: { heat_loss: "the measured heat loss (Building card, after 14 heating days)", room_sensor: "a room temperature sensor (Configure → Sensors)",
        control_entity: "a control entity (Onecta, P1/P2 or ESPAltherma)", pv_forecast: "a solar forecast (Energy dashboard)", prices: "an import price (Energy dashboard)",
        history: "{need} days of history ({days} so far)" },
      rd_fb: { home_profile: "the home profile stands in until then", datasheet: "the datasheet stands in until then" },
      bt: "Backtest, last {d} days: would have saved {kwh} kWh{pct}, {w} writes a day{cold} (estimate).", bt_cold: ", room below target for {n} h",
      bt_overshoot: "Backtest, last {d} days: theoretical potential {kwh} kWh{pct}, {w} writes a day{cold}. Only extra heat loss above the room target counts; deferred heat does not count. Not measured savings.",
      bt_r: { no_hours: "Backtest: no recorded hours yet.", no_saving_role: "Backtest: this blueprint protects, it does not save energy.",
        no_target: "Backtest: needs the room setpoint.", no_room: "Backtest: needs a room temperature.", no_heat_loss: "Backtest: needs the measured heat loss.",
        no_energy: "Backtest: historical heating electricity data are missing or incomplete.", no_cop: "Backtest: historical COP or heating runtime data are missing or invalid." },
      back_season: { summer: "Paused for the summer: hot water only.", cooling: "Paused while the heat pump cools." },
      ssn: { summer: "Summer: hot water only. The space-heating blueprints are paused until a day is colder than {t} °C.", cooling: "The heat pump cools: the space-heating blueprints are paused." },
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
      why: { season: "summer or cooling started", service: "released by hand", source_stale: "heat pump data stale", shutdown: "Home Assistant stopped", removed: "automation removed",
        disabled: "automation turned off", max_time: "maximum hold time", silent: "automation silent" },
    },
    pl: {
      room_mm: "Temperatura pokojowa jest średnią z kilku pomieszczeń, a temperatura zadana dotyczy jednego. Korekta komfortu porównuje obie wartości: wybierz pomieszczenie, do którego należy ta temperatura zadana (Konfiguruj → Czujniki), albo temperaturę zadaną pasującą do średniej.",
      gate_ok: "Tryby Automatycznie i Pytaj: dozwolone.", gate: "Tryby Automatycznie i Pytaj działają jak Zalecenia, dopóki nie będzie spełnione: {list}.",
      gate_r: { readiness: "wszystko powyżej jest ustawione", backtest: "test na danych historycznych ma wynik", advise_days: "zalecenia działają od {n} dni (dotąd {d})", shadow_score: "jedno z zaleceń zostało ocenione" },
      rd_ok: "Gotowe: jest wszystko, czego potrzeba ({n}).", rd_part: "Gotowe {r} z {n}. Brakuje: {list}.",
      rd_it: { heat_loss: "zmierzone straty ciepła (karta Budynek, po 14 dniach grzewczych)", room_sensor: "czujnik temperatury pokojowej (Konfiguruj → Czujniki)",
        control_entity: "encja sterująca (Onecta, P1/P2 lub ESPAltherma)", pv_forecast: "prognoza słoneczna (panel Energia)", prices: "cena zakupu prądu (panel Energia)",
        history: "{need} dni historii (dotąd {days})" },
      rd_fb: { home_profile: "do tego czasu używany jest profil domu", datasheet: "do tego czasu używana jest karta katalogowa" },
      bt: "Test na ostatnich {d} dniach: oszczędność wyniosłaby {kwh} kWh{pct}, {w} zapisów dziennie{cold} (szacunek).", bt_cold: ", pomieszczenie poniżej wartości zadanej przez {n} godz.",
      bt_overshoot: "Test na ostatnich {d} dniach: teoretyczny potencjał oszczędności {kwh} kWh{pct}, {w} zapisów dziennie{cold}. Liczą się tylko dodatkowe straty ciepła powyżej temperatury zadanej; odłożone ciepło się nie liczy. Nie jest to zmierzona oszczędność.",
      bt_r: { no_hours: "Test na danych historycznych: brak zapisanych godzin.", no_saving_role: "Test na danych historycznych: ten schemat chroni, a nie oszczędza energię.",
        no_target: "Test na danych historycznych: wymaga temperatury zadanej w pomieszczeniu.", no_room: "Test na danych historycznych: wymaga temperatury w pomieszczeniu.", no_heat_loss: "Test na danych historycznych: wymaga zmierzonych strat ciepła.",
        no_energy: "Test na danych historycznych: brak lub niepełne dane o zużyciu prądu na ogrzewanie.", no_cop: "Test na danych historycznych: brak lub nieprawidłowe dane COP albo czasu pracy ogrzewania." },
      back_season: { summer: "Wstrzymane na lato: tylko CWU.", cooling: "Wstrzymane, gdy pompa ciepła chłodzi." },
      ssn: { summer: "Lato: tylko CWU. Schematy ogrzewania są wstrzymane, dopóki dzień nie będzie chłodniejszy niż {t} °C.", cooling: "Pompa ciepła chłodzi: schematy ogrzewania są wstrzymane." },
      back: { priority: "Wstrzymane: pierwszeństwo ma {by} (wyższy priorytet).", budget: "Wstrzymane: wykorzystano dzisiejszy przydział zapisów {by}.",
        reserve: "Wstrzymane: pozostałe na dziś zapisy {by} są zarezerwowane na awaryjne przywrócenie ustawień.",
        account: "Wstrzymane: na koncie {by} zostało dziś za mało wywołań; ostatnie {k} jest dla jego własnych odczytów i aplikacji." }, again: "Ponownie od {t}.",
      sec_bud: "Limit zapisów", bud_line: "{name}: wykorzystano {used} z {limit} zapisów w 24 godz. · zostało {left}, w tym {res} na awaryjne przywrócenie ustawień",
      bud_next: "Najstarszy zapis wypadnie z okna 24 godz. o {t}.", bud_share: "{name}: {n} z przydziału {s}", bud_full: "wyczerpany", bud_acc: "Konto: zostało dziś {n} wywołań (Daikin dopuszcza 200 dziennie).",
      bud_help: "Każde połączenie z pompą ciepła dopuszcza określoną liczbę zapisów w ciągu 24 godz. Kilka zawsze zostaje na przywrócenie zmienionych wartości; resztę dzieli priorytet: najpierw bezpieczeństwo, na końcu CWU. ESPAltherma nie ma limitu: jej oprogramowanie samo chroni pamięć urządzenia.",
      held: "Wartości utrzymywane poza normalnym ustawieniem: {n}", held_v: "{v} (normalnie {n})", held_by: "przez {name} · od {t} ({h} godz.)",
      held_max: "przywrócenie najpóźniej o {t}", rel_all: "Przywróć wszystko", busy: "Trwa…", admin: "Wartości może przywrócić tylko administrator.",
      rel_done: "Przywrócono: {list}.", rel_fail: "Nie przywrócono: {list}.", failed: "Nie przywrócono: {msg}",
      rel_help: "„Przywróć wszystko” od razu przywraca normalne ustawienie każdej zmienionej wartości. Schematy działają dalej i mogą później znów zmienić wartość; aby temu zapobiec, wyłącz dany schemat.",
      sec_rel: "Ostatnie przywrócenia", rel_sum: "ostatnio {t}", ok: "z powrotem na {n}", ko: "niepowodzenie: {e}",
      why: { season: "zaczęło się lato lub chłodzenie", service: "przywrócono ręcznie", source_stale: "nieaktualne dane pompy ciepła", shutdown: "zatrzymano Home Assistant", removed: "usunięto automatyzację",
        disabled: "wyłączono automatyzację", max_time: "maksymalny czas utrzymania", silent: "automatyzacja nie odpowiada" },
    },
    nl: {
      room_mm: "De kamertemperatuur is een gemiddelde van meerdere kamers, maar het doel is het setpoint van één kamer. De comfortbijsturing vergelijkt die twee: kies de kamer waar dat setpoint bij hoort (Configureren → Sensoren), of een kamersetpoint dat bij het gemiddelde past.",
      gate_ok: "Handelen en Vragen: toegestaan.", gate: "Handelen en Vragen werken als Adviseren tot {list}.",
      gate_r: { readiness: "alles hierboven is ingesteld", backtest: "de terugtest een cijfer heeft", advise_days: "hij {n} dagen adviseerde ({d} tot nu)", shadow_score: "een van zijn adviezen is beoordeeld" },
      rd_ok: "Klaar: alle {n} dingen die hij nodig heeft zijn er.", rd_part: "Klaar {r} van {n}. Ontbreekt: {list}.",
      rd_it: { heat_loss: "het gemeten warmteverlies (Gebouw-kaart, na 14 stookdagen)", room_sensor: "een kamertemperatuursensor (Configureren → Sensoren)",
        control_entity: "een stuurentiteit (Onecta, P1/P2 of ESPAltherma)", pv_forecast: "een zonneprognose (Energiedashboard)", prices: "een afnameprijs (Energiedashboard)",
        history: "{need} dagen geschiedenis (nu {days})" },
      rd_fb: { home_profile: "tot dan vult het woningprofiel het in", datasheet: "tot dan vult de datasheet het in" },
      bt: "Terugtest, laatste {d} dagen: had {kwh} kWh bespaard{pct}, {w} schrijfacties per dag{cold} (schatting).", bt_cold: ", kamer {n} u onder het doel",
      bt_overshoot: "Terugtest, laatste {d} dagen: theoretisch besparingspotentieel {kwh} kWh{pct}, {w} schrijfacties per dag{cold}. Alleen extra warmteverlies boven het kamerdoel telt mee; uitgestelde warmte telt niet mee. Geen gemeten besparing.",
      bt_r: { no_hours: "Terugtest: nog geen opgenomen uren.", no_saving_role: "Terugtest: deze blueprint beschermt, hij bespaart geen energie.",
        no_target: "Terugtest: heeft het kamerdoel nodig.", no_room: "Terugtest: heeft een kamertemperatuur nodig.", no_heat_loss: "Terugtest: heeft het gemeten warmteverlies nodig.",
        no_energy: "Terugtest: historische gegevens over het elektriciteitsverbruik voor verwarming ontbreken of zijn onvolledig.", no_cop: "Terugtest: historische COP- of verwarmingslooptijdgegevens ontbreken of zijn ongeldig." },
      back_season: { summer: "Gepauzeerd voor de zomer: alleen warm water.", cooling: "Gepauzeerd zolang de warmtepomp koelt." },
      ssn: { summer: "Zomer: alleen warm water. De blueprints voor ruimteverwarming pauzeren tot een dag kouder is dan {t} °C.", cooling: "De warmtepomp koelt: de blueprints voor ruimteverwarming pauzeren." },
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
      why: { season: "zomer of koelen gestart", service: "met de hand vrijgegeven", source_stale: "gegevens warmtepomp verouderd", shutdown: "Home Assistant gestopt", removed: "automatisering verwijderd",
        disabled: "automatisering uitgezet", max_time: "maximale vasthoudtijd", silent: "automatisering stil" },
    },
    fr: {
      room_mm: "La température de la pièce est une moyenne de plusieurs pièces, mais la consigne est celle d'une seule pièce. L'ajustement confort compare les deux : choisissez la pièce de cette consigne (Configurer → Capteurs), ou une consigne qui convient à la moyenne.",
      gate_ok: "Agir et Demander : autorisés.", gate: "Agir et Demander fonctionnent comme Conseiller jusqu'à ce que {list}.",
      gate_r: { readiness: "tout ce qui précède soit réglé", backtest: "le test rétrospectif ait un chiffre", advise_days: "il ait conseillé pendant {n} jours ({d} jusqu'ici)", shadow_score: "un de ses conseils ait été évalué" },
      rd_ok: "Prêt : les {n} éléments nécessaires sont là.", rd_part: "Prêt {r} sur {n}. Manque : {list}.",
      rd_it: { heat_loss: "la déperdition mesurée (carte Bâtiment, après 14 jours de chauffe)", room_sensor: "un capteur de température de la pièce (Configurer → Capteurs)",
        control_entity: "une entité de commande (Onecta, P1/P2 ou ESPAltherma)", pv_forecast: "une prévision solaire (tableau Énergie)", prices: "un prix d'achat (tableau Énergie)",
        history: "{need} jours d'historique ({days} pour l'instant)" },
      rd_fb: { home_profile: "le profil du logement la remplace d'ici là", datasheet: "la fiche technique la remplace d'ici là" },
      bt: "Test rétrospectif, {d} derniers jours : aurait économisé {kwh} kWh{pct}, {w} écritures par jour{cold} (estimation).", bt_cold: ", pièce sous la consigne pendant {n} h",
      bt_overshoot: "Test rétrospectif, {d} derniers jours : potentiel théorique de {kwh} kWh{pct}, {w} écritures par jour{cold}. Seules les pertes supplémentaires au-dessus de la consigne comptent ; la chaleur reportée ne compte pas. Pas d'économie mesurée.",
      bt_r: { no_hours: "Test rétrospectif : pas encore d'heures enregistrées.", no_saving_role: "Test rétrospectif : ce blueprint protège, il n'économise pas d'énergie.",
        no_target: "Test rétrospectif : il faut la consigne de la pièce.", no_room: "Test rétrospectif : il faut une température de pièce.", no_heat_loss: "Test rétrospectif : il faut la déperdition mesurée.",
        no_energy: "Test rétrospectif : les données historiques sur la consommation d'électricité du chauffage sont manquantes ou incomplètes.", no_cop: "Test rétrospectif : les données historiques de COP ou de durée de chauffe sont manquantes ou invalides." },
      back_season: { summer: "En pause pour l'été : eau chaude seulement.", cooling: "En pause tant que la pompe à chaleur rafraîchit." },
      ssn: { summer: "Été : eau chaude seulement. Les blueprints de chauffage sont en pause jusqu'à un jour plus froid que {t} °C.", cooling: "La pompe à chaleur rafraîchit : les blueprints de chauffage sont en pause." },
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
      why: { season: "été ou rafraîchissement commencé", service: "libéré à la main", source_stale: "données de la pompe à chaleur périmées", shutdown: "Home Assistant arrêté", removed: "automatisation supprimée",
        disabled: "automatisation désactivée", max_time: "durée maximale de maintien", silent: "automatisation muette" },
    },
    it: {
      room_mm: "La temperatura ambiente è una media di più stanze, ma l'obiettivo è il setpoint di una sola stanza. La regolazione comfort confronta i due valori: scegli la stanza di quel setpoint (Configura → Sensori), oppure un setpoint ambiente adatto alla media.",
      gate_ok: "Agisci e Chiedi: consentiti.", gate: "Agisci e Chiedi funzionano come Consiglia finché {list}.",
      gate_r: { readiness: "tutto quanto sopra non è impostato", backtest: "il test sullo storico non ha un valore", advise_days: "non ha consigliato per {n} giorni ({d} finora)", shadow_score: "uno dei suoi consigli non è stato valutato" },
      rd_ok: "Pronto: ci sono tutte le {n} cose che gli servono.", rd_part: "Pronto {r} su {n}. Manca: {list}.",
      rd_it: { heat_loss: "la dispersione misurata (scheda Edificio, dopo 14 giorni di riscaldamento)", room_sensor: "un sensore di temperatura ambiente (Configura → Sensori)",
        control_entity: "un'entità di comando (Onecta, P1/P2 o ESPAltherma)", pv_forecast: "una previsione solare (dashboard Energia)", prices: "un prezzo di acquisto (dashboard Energia)",
        history: "{need} giorni di storico ({days} finora)" },
      rd_fb: { home_profile: "fino ad allora lo sostituisce il profilo dell'abitazione", datasheet: "fino ad allora lo sostituisce la scheda tecnica" },
      bt: "Test sullo storico, ultimi {d} giorni: avrebbe risparmiato {kwh} kWh{pct}, {w} scritture al giorno{cold} (stima).", bt_cold: ", stanza sotto l'obiettivo per {n} h",
      bt_overshoot: "Test sullo storico, ultimi {d} giorni: potenziale teorico di {kwh} kWh{pct}, {w} scritture al giorno{cold}. Contano solo le dispersioni aggiuntive sopra la temperatura obiettivo; il calore rinviato non conta. Non è un risparmio misurato.",
      bt_r: { no_hours: "Test sullo storico: ancora nessuna ora registrata.", no_saving_role: "Test sullo storico: questo blueprint protegge, non risparmia energia.",
        no_target: "Test sullo storico: serve la temperatura obiettivo della stanza.", no_room: "Test sullo storico: serve una temperatura ambiente.", no_heat_loss: "Test sullo storico: serve la dispersione misurata.",
        no_energy: "Test sullo storico: dati sul consumo di elettricità per il riscaldamento mancanti o incompleti.", no_cop: "Test sullo storico: dati storici sul COP o sul tempo di riscaldamento mancanti o non validi." },
      back_season: { summer: "In pausa per l'estate: solo acqua calda.", cooling: "In pausa mentre la pompa di calore raffresca." },
      ssn: { summer: "Estate: solo acqua calda. I blueprint del riscaldamento sono in pausa finché un giorno non è più freddo di {t} °C.", cooling: "La pompa di calore raffresca: i blueprint del riscaldamento sono in pausa." },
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
      why: { season: "iniziata l'estate o il raffrescamento", service: "rilasciato a mano", source_stale: "dati della pompa di calore non aggiornati", shutdown: "Home Assistant arrestato", removed: "automazione rimossa",
        disabled: "automazione disattivata", max_time: "tempo massimo di mantenimento", silent: "automazione silenziosa" },
    },
    de: {
      room_mm: "Die Raumtemperatur ist ein Mittelwert mehrerer Räume, das Ziel aber der Sollwert eines einzelnen Raums. Die Komfortregelung vergleicht beide Werte: Wähle den Raum dieses Sollwerts (Konfigurieren → Sensoren) oder einen Raumsollwert, der zum Mittelwert passt.",
      gate_ok: "Handeln und Fragen: erlaubt.", gate: "Handeln und Fragen arbeiten wie Beraten, bis {list}.",
      gate_r: { readiness: "alles oben Genannte nicht eingestellt ist", backtest: "der Test mit dem Verlauf keinen Wert hat", advise_days: "er {n} Tage lang nicht beraten hat ({d} bisher)", shadow_score: "eine seiner Empfehlungen nicht bewertet wurde" },
      rd_ok: "Bereit: Alle {n} benötigten Dinge sind vorhanden.", rd_part: "{r} von {n} bereit. Es fehlt: {list}.",
      rd_it: { heat_loss: "der gemessene Wärmeverlust (Karte Gebäude, nach 14 Heiztagen)", room_sensor: "ein Raumtemperatursensor (Konfigurieren → Sensoren)",
        control_entity: "eine Steuerentität (Onecta, P1/P2 oder ESPAltherma)", pv_forecast: "eine Solarprognose (Energie-Dashboard)", prices: "ein Bezugspreis (Energie-Dashboard)",
        history: "{need} Tage Verlauf ({days} bisher)" },
      rd_fb: { home_profile: "bis dahin ersetzt ihn das Hausprofil", datasheet: "bis dahin ersetzt ihn das Datenblatt" },
      bt: "Test mit dem Verlauf, letzte {d} Tage: hätte {kwh} kWh{pct} gespart, {w} Schreibvorgänge pro Tag{cold} (Schätzung).", bt_cold: ", Raum {n} h unter dem Ziel",
      bt_overshoot: "Rücktest der letzten {d} Tage: theoretisches Einsparpotenzial {kwh} kWh{pct}, {w} Schreibvorgänge pro Tag{cold}. Es zählt nur der zusätzliche Wärmeverlust oberhalb der Raum-Solltemperatur; verschobene Wärme zählt nicht. Keine gemessene Einsparung.",
      bt_r: { no_hours: "Test mit dem Verlauf: noch keine Stunde erfasst.", no_saving_role: "Test mit dem Verlauf: Dieser Blueprint schützt, er spart keine Energie.",
        no_target: "Test mit dem Verlauf: Die Zieltemperatur des Raums wird benötigt.", no_room: "Test mit dem Verlauf: Eine Raumtemperatur wird benötigt.", no_heat_loss: "Test mit dem Verlauf: Der gemessene Wärmeverlust wird benötigt.",
        no_energy: "Rücktest: Historische Daten zum Heizstromverbrauch fehlen oder sind unvollständig.", no_cop: "Rücktest: Historische COP- oder Heizlaufzeitdaten fehlen oder sind ungültig." },
      back_season: { summer: "Sommerpause: nur Warmwasser.", cooling: "Pausiert, solange die Wärmepumpe kühlt." },
      ssn: { summer: "Sommer: nur Warmwasser. Die Heizungs-Blueprints pausieren, bis ein Tag kälter als {t} °C ist.", cooling: "Die Wärmepumpe kühlt: Die Heizungs-Blueprints pausieren." },
      back: { priority: "Zurückgehalten: {by} hat Vorrang (höhere Priorität).", budget: "Zurückgehalten: Das Kontingent an Schreibvorgängen für {by} ist für heute aufgebraucht.",
        reserve: "Zurückgehalten: Die heute verbleibenden Schreibvorgänge für {by} sind für die Sicherheitsrücksetzung reserviert.",
        account: "Zurückgehalten: Das Konto {by} hat heute zu wenige Aufrufe übrig; die letzten {k} bleiben für seine Abfragen und die App." }, again: "Wieder ab {t}.",
      sec_bud: "Schreibbudget", bud_line: "{name}: {used} von {limit} Schreibvorgängen in 24 h · {left} übrig, {res} für die Sicherheitsrücksetzung reserviert",
      bud_next: "Der älteste Schreibvorgang verlässt das 24-h-Fenster um {t}.", bud_share: "{name}: {n} von seinem Anteil {s}", bud_full: "aufgebraucht", bud_acc: "Konto: heute noch {n} Aufrufe (Daikin erlaubt 200 pro Tag).",
      bud_help: "Jede Verbindung zur Wärmepumpe erlaubt eine bestimmte Zahl an Schreibvorgängen je 24 h. Einige sind immer reserviert, um gehaltene Werte zurückzusetzen; der Rest wird nach Priorität verteilt: zuerst Sicherheit, zuletzt Warmwasser. ESPAltherma hat kein Budget: Seine Firmware schützt den Speicher des Geräts selbst.",
      held: "{n} gehaltene(r) Wert(e) außerhalb der normalen Einstellung", held_v: "{v} (normal {n})", held_by: "von {name} · seit {t} ({h} h)",
      held_max: "zurückgesetzt bis {t}", rel_all: "Alles freigeben", busy: "Läuft…", admin: "Nur ein Administrator kann Werte freigeben.",
      rel_done: "Zurückgesetzt: {list}.", rel_fail: "Nicht zurückgesetzt: {list}.", failed: "Nicht freigegeben: {msg}",
      rel_help: "Alles freigeben setzt jeden gehaltenen Wert sofort auf seine normale Einstellung zurück. Die Blueprints laufen weiter und können später wieder einen Wert halten; deaktiviere einen Blueprint, um ihn zu stoppen.",
      sec_rel: "Letzte Freigaben", rel_sum: "zuletzt {t}", ok: "zurück auf {n}", ko: "fehlgeschlagen: {e}",
      why: { season: "Sommer oder Kühlung begonnen", service: "von Hand freigegeben", source_stale: "Daten der Wärmepumpe veraltet", shutdown: "Home Assistant gestoppt", removed: "Automation entfernt",
        disabled: "Automation deaktiviert", max_time: "maximale Haltezeit", silent: "stille Automation" },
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
    if (bp.verdict === "blocked" && bp.reason === "season") return t.back_season[(bp.blocked_by || [])[0]] || t.back_season.summer;   /* #646 §8 */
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

  /* §4 + §5: what the blueprint still needs, and what it would have done on your history */
  function ready(c, bp, f) {
    const esc = P.data.esc, t = tx(c.lang), name = bp.blueprint;
    const chk = (c.a.readiness || {})[name], B = c.a.backtest || {}, bt = (B.blueprints || {})[name];
    let s = "";
    if (chk && chk.of) {
      const miss = (chk.items || []).filter((i) => !i.ok).map((i) => f.fill(t.rd_it[i.key] || i.key, { need: i.need, days: i.days })
        + (i.fallback && t.rd_fb[i.fallback] ? ` (${t.rd_fb[i.fallback]})` : ""));
      s += `<div class="sfr${chk.complete ? " ok" : ""}" data-ready="${chk.ready}/${chk.of}">${esc(chk.complete ? f.fill(t.rd_ok, { n: chk.of })
        : f.fill(t.rd_part, { r: chk.ready, n: chk.of, list: miss.join("; ") }))}</div>`;
    }
    if (bt) {
      const txt = bt.reason ? t.bt_r[bt.reason] || "" : f.fill(bt.savings_basis === "estimated_overshoot_heat_loss" ? t.bt_overshoot : t.bt, { d: bt.days || B.window_days, kwh: bt.kwh_saved,
        pct: bt.pct !== null && bt.pct !== undefined ? ` (${bt.pct} %)` : "", w: bt.writes_per_day !== null && bt.writes_per_day !== undefined ? bt.writes_per_day : 0,
        cold: bt.cold_hours ? f.fill(t.bt_cold, { n: bt.cold_hours }) : "" });
      if (txt) s += `<div class="muted" data-backtest="${esc(bt.reason || "ok")}">${esc(txt)}</div>`;
    }
    const g = bp.act;   /* #653: Act / Ask run as Advise until the gate opens */
    if (g && g.gated) {
      const why = (g.reasons || []).map((r) => f.fill(t.gate_r[r] || r, { n: g.need_days, d: g.advise_days }));
      s += `<div class="sfr${g.allowed ? " ok" : ""}" data-gate="${esc(g.allowed ? "ok" : (g.reasons || []).join(","))}">${esc(g.allowed
        ? t.gate_ok : f.fill(t.gate, { list: why.join(", ") }))}</div>`;
    }
    return s;
  }

  /* #659: an averaged room temperature against one room's setpoint */
  function roomNote(c) {
    return c.a.room_target_mismatch ? `<div class="note warn" data-room-mismatch="1">⚠️ ${P.data.esc(tx(c.lang).room_mm)}</div>` : "";
  }

  /* #646 §8: summer (hot water only) or cooling: the space-heating blueprints pause */
  function seasonNote(c) {
    const S = c.a.season || {}, t = tx(c.lang);
    if (!t.ssn[S.season]) return "";
    const lim = S.limit_c === null || S.limit_c === undefined || S.limit_c === "" ? NaN : Number(S.limit_c), tt = Number.isFinite(lim) ? lim.toLocaleString(c.lang) : "16";
    return `<div class="note" data-season="${P.data.esc(S.season)}">${S.season === "cooling" ? "❄️" : "☀️"} ${P.data.esc(t.ssn[S.season].replace("{t}", tt))}</div>`;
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
    .sfr { margin-top: 4px; font-size: .9em; color: #E65100; } .sfr.ok { color: #43A047; }
    .bud { margin: 4px 0 10px; } .bud.watch > div:first-child { color: #E65100; } .sfl li.watch { color: #E65100; }
    .budb { height: 6px; border-radius: 3px; background: var(--card-background-color); margin: 4px 0; overflow: hidden; }
    .budb i { display: block; height: 100%; background: var(--dcm-accent, #0097E0); } .bud.watch .budb i { background: #FB8C00; }
    .dx .bpb .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; } .sfh { font-size: .8em; margin-top: 4px; }
  `;

  Object.assign(P, { safety: { T, ACCOUNT_KEEP, held, backWhy, budget, ready, roomNote, seasonNote, click, STYLE } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
