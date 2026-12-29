/*
 * Daikin Cycle ML — Planner card: the hot-water week (#1619).
 * Part of custom:daikin-planner-card.
 *
 * A timeline per weekday: the runs, the usual use of hot water and what DCM proposes. Tap a day
 * to add, move or remove a run, on more days at once if wanted. Nothing is sent before Save.
 */
(function () {
  "use strict";

  const P = (window.DaikinPlannerCardParts = window.DaikinPlannerCardParts || {});
  const COMMAND = "daikin_cycle_ml/hot_water_week";
  const LATEST = 22 * 3600 + 1800;
  const WORDS = {
    en: {
      once: { text: "One extra run, as soon as possible. Daikin starts it 15 to 30 minutes after you press. Then DCM puts your normal schedule back. If the day is full, a later run makes room for a while.", start: "Start {what}", plan: "Extra run ({what}) starts {time}. Then DCM puts your normal schedule back.", back: "The extra run is over. DCM is putting your normal schedule back.",
        error: { running: "Nothing was sent: hot water is already on in your schedule now.", soon: "Nothing was sent: a normal run already starts soon." } },
     title: "Hot-water week", none: "No run", intro: "The runs in your Onecta schedule. Tap a day to change it. DCM only proposes something when the same day shows it again and again.", use: "Your usual use", run: "Run", tip: "Proposal", today: "Today", open: "Change {day}", move: "Change", also: "Also on", take: "Use this proposal", save: "Save in Onecta",
      add: "Add a run", remove: "Remove", earlier: "Half an hour earlier", later: "Half an hour later", cancel: "Cancel",
      ask: "Add a run at {time} every week on: {days}", askDrop: "Remove the run of {time} every week on: {days}", askMove: "Change the run of {from} every week: start at {time} on: {days}",
      comfort: "Comfort", eco: "Eco", heat: "Heat to", ecoAt: "Eco heats to {t}, as set on the heat pump.", ecoLow: "That is less than a shower needs.", ecoAny: "Eco heats to the Eco temperature set on the heat pump. DCM cannot read it here.",
      advice: { add: "Extra run advised around {time}: on {n} of the last {of} times the tank ran cold while water was still used.", watch: "Ran cold {n} of the last {of} times, but the tank was not heated to {t} then. DCM first checks whether that is enough now.",
        remove: "The run of {time} seems unnecessary: the last {n} times there was enough hot water left until the next run." },
      fine: "Every day has the runs it needs, as far as DCM has seen.", state: { busy: "Checking the schedule at Daikin…", wait: "Sent. Waiting until Daikin shows the change. This takes about a minute.", done: "Confirmed: Daikin shows the change.", late: "Daikin does not show the change yet. Check the schedule in the Onecta app.", refused: "Daikin did not accept the change. Your schedule is as it was." },
      error: { changed: "Nothing was sent: the schedule has changed in the meantime. Look at it again and choose once more.", busy: "Another change is still under way. Wait a moment.", smart: "Smart hot water has moved a run right now. You can change the week as soon as it has put your own time back.",
        quota: "Nothing was sent: Daikin allows no more requests today. Try again tomorrow.", offline: "Nothing was sent: Daikin did not answer.", overlap: "Nothing was sent: there is no room for a run at that time. Choose another time.", full: "Nothing was sent: Daikin allows no more switching times on this day. Remove or move a run first.", last: "Nothing was sent: this is the only run of the week.", unauthorized: "You may not change this.", failed: "It is not certain that this was sent. Check the schedule in the Onecta app." },
      why: { no_schedule: "DCM can only change the week when Daikin Onecta gives it the hot-water schedule. Set the times on the heat pump or in the app you use.", off: "The hot-water schedule in Onecta is off. Turn it on in the Onecta app to use this week.", smart: "Smart hot water has moved a run right now. You can change the week as soon as it has put your own time back." } },
    pl: {
      once: { text: "Jeden dodatkowy cykl, jak najszybciej. Daikin zaczyna go 15–30 minut po naciśnięciu. Potem DCM przywraca zwykły harmonogram. Jeśli dzień jest pełny, późniejszy cykl na chwilę ustępuje miejsca.", start: "Uruchom {what}", plan: "Dodatkowy cykl ({what}) zaczyna się {time}. Potem DCM przywraca zwykły harmonogram.", back: "Dodatkowy cykl się skończył. DCM przywraca zwykły harmonogram.",
        error: { running: "Nic nie wysłano: według harmonogramu ciepła woda jest już włączona.", soon: "Nic nie wysłano: wkrótce zaczyna się zwykły cykl." } },
     title: "Tydzień ciepłej wody", none: "Brak cyklu", intro: "Cykle z harmonogramu Onecta. Dotknij dnia, aby go zmienić. DCM proponuje coś dopiero wtedy, gdy ten sam dzień pokazuje to za każdym razem.", use: "Zwykłe zużycie", run: "Cykl", tip: "Propozycja", today: "Dziś", open: "Zmień: {day}", move: "Zmień", also: "Także w dni", take: "Użyj propozycji", save: "Zapisz w Onecta",
      add: "Dodaj cykl", remove: "Usuń", earlier: "Pół godziny wcześniej", later: "Pół godziny później", cancel: "Anuluj",
      ask: "Dodaj cykl o {time} co tydzień: {days}", askDrop: "Usuń cykl o {time} co tydzień: {days}", askMove: "Zmień cykl z {from} co tydzień: początek o {time}: {days}",
      comfort: "Komfort", eco: "Eco", heat: "Grzanie do", ecoAt: "Eco grzeje do {t}, jak ustawiono w pompie ciepła.", ecoLow: "To za mało na prysznic.", ecoAny: "Eco grzeje do temperatury Eco ustawionej w pompie ciepła. DCM nie może jej tu odczytać.",
      advice: { add: "Zalecany dodatkowy cykl około {time}: w {n} z ostatnich {of} przypadków zasobnik był zimny, gdy nadal używano wody.", watch: "Zabrakło ciepłej wody w {n} z ostatnich {of} przypadków, ale zasobnik nie był wtedy grzany do {t}. DCM najpierw sprawdzi, czy teraz to wystarcza.",
        remove: "Cykl o {time} wydaje się zbędny: ostatnie {n} razy ciepłej wody starczyło do następnego cyklu." },
      fine: "Każdy dzień ma potrzebne cykle, o ile DCM to widział.", state: { busy: "Sprawdzanie harmonogramu w Daikin…", wait: "Wysłano. Czekam, aż Daikin pokaże zmianę. Trwa to około minuty.", done: "Potwierdzone: Daikin pokazuje zmianę.", late: "Daikin jeszcze nie pokazuje zmiany. Sprawdź harmonogram w aplikacji Onecta.", refused: "Daikin nie przyjął zmiany. Harmonogram pozostał bez zmian." },
      error: { changed: "Nic nie wysłano: harmonogram zmienił się w międzyczasie. Sprawdź go i wybierz ponownie.", busy: "Trwa inna zmiana. Poczekaj chwilę.", smart: "Inteligentna ciepła woda właśnie przesunęła cykl. Tydzień można zmienić, gdy przywróci Twoją godzinę.",
        quota: "Nic nie wysłano: Daikin nie przyjmuje dziś więcej zapytań. Spróbuj jutro.", offline: "Nic nie wysłano: Daikin nie odpowiedział.", overlap: "Nic nie wysłano: o tej godzinie nie ma miejsca na cykl. Wybierz inną godzinę.", full: "Nic nie wysłano: Daikin nie pozwala na więcej przełączeń w tym dniu. Najpierw usuń lub przesuń cykl.", last: "Nic nie wysłano: to jedyny cykl w tygodniu.", unauthorized: "Nie możesz tego zmienić.", failed: "Nie ma pewności, czy to wysłano. Sprawdź harmonogram w aplikacji Onecta." },
      why: { no_schedule: "DCM może zmienić tydzień tylko wtedy, gdy Daikin Onecta udostępnia harmonogram ciepłej wody. Ustaw godziny w pompie ciepła lub w używanej aplikacji.", off: "Harmonogram ciepłej wody w Onecta jest wyłączony. Włącz go w aplikacji Onecta, aby korzystać z tego tygodnia.", smart: "Inteligentna ciepła woda właśnie przesunęła cykl. Tydzień można zmienić, gdy przywróci Twoją godzinę." } },
    nl: {
      once: { text: "Eén extra beurt, zo snel mogelijk. Daikin start die 15 tot 30 minuten na je druk. Daarna zet DCM je gewone schema terug. Is de dag vol, dan maakt een latere beurt tijdelijk plaats.", start: "Start {what}", plan: "Extra beurt ({what}) start {time}. Daarna zet DCM je gewone schema terug.", back: "De extra beurt is voorbij. DCM zet je gewone schema terug.",
        error: { running: "Er is niets verstuurd: warm water staat nu al aan in je schema.", soon: "Er is niets verstuurd: er start binnenkort al een gewone beurt." } },
     title: "Weekplanner warm water", none: "Geen run", intro: "De runs in je Onecta-schema. Tik op een dag om die aan te passen. DCM stelt pas iets voor als dezelfde dag het telkens opnieuw toont.", use: "Je gewone verbruik", run: "Beurt", tip: "Voorstel", today: "Vandaag", open: "{day} aanpassen", move: "Aanpassen", also: "Ook op", take: "Voorstel gebruiken", save: "Bewaren in Onecta",
      add: "Run toevoegen", remove: "Verwijderen", earlier: "Een half uur vroeger", later: "Een half uur later", cancel: "Annuleren",
      ask: "Elke week een run om {time} toevoegen op: {days}", askDrop: "De run van {time} elke week verwijderen op: {days}", askMove: "De run van {from} elke week aanpassen: start om {time} op: {days}",
      comfort: "Comfort", eco: "Eco", heat: "Opwarmen tot", ecoAt: "Eco warmt op tot {t}, zoals ingesteld op de warmtepomp.", ecoLow: "Dat is te weinig voor een douche.", ecoAny: "Eco warmt op tot de Eco-temperatuur die op de warmtepomp is ingesteld. DCM kan die hier niet lezen.",
      advice: { add: "Extra run aangeraden rond {time}: {n} van de laatste {of} keer was de tank koud terwijl er nog water werd gebruikt.", watch: "{n} van de laatste {of} keer te weinig warm water, maar toen werd de tank niet tot {t} verwarmd. DCM kijkt eerst of dat nu wel genoeg is.",
        remove: "De run van {time} lijkt niet nodig: de laatste {n} keer was er genoeg warm water over tot de volgende run." },
      fine: "Elke dag heeft de runs die nodig zijn, voor zover DCM dat heeft gezien.", state: { busy: "Schema bij Daikin controleren…", wait: "Verstuurd. Wachten tot Daikin de wijziging toont. Dit duurt ongeveer een minuut.", done: "Bevestigd: Daikin toont de wijziging.", late: "Daikin toont de wijziging nog niet. Controleer het schema in de Onecta-app.", refused: "Daikin heeft de wijziging niet aanvaard. Je schema is zoals het was." },
      error: { changed: "Er is niets verstuurd: het schema is intussen gewijzigd. Bekijk het opnieuw en kies nog eens.", busy: "Er loopt nog een andere wijziging. Wacht even.", smart: "Slim warm water heeft nu een run verplaatst. Je kunt de week aanpassen zodra het je eigen tijd heeft teruggezet.",
        quota: "Er is niets verstuurd: Daikin laat vandaag geen aanvragen meer toe. Probeer het morgen opnieuw.", offline: "Er is niets verstuurd: Daikin antwoordde niet.", overlap: "Er is niets verstuurd: op dat uur is er geen plaats voor een run. Kies een ander uur.", full: "Er is niets verstuurd: Daikin laat op deze dag niet meer schakelmomenten toe. Verwijder of wijzig eerst een run.", last: "Er is niets verstuurd: dit is de enige run van de week.", unauthorized: "Je mag dit niet wijzigen.", failed: "Het is niet zeker dat dit verstuurd is. Controleer het schema in de Onecta-app." },
      why: { no_schedule: "DCM kan de week alleen aanpassen als Daikin Onecta het warmwaterschema doorgeeft. Stel de tijden in op de warmtepomp of in de app die je gebruikt.", off: "Het warmwaterschema in Onecta staat uit. Zet het aan in de Onecta-app om deze week te gebruiken.", smart: "Slim warm water heeft nu een run verplaatst. Je kunt de week aanpassen zodra het je eigen tijd heeft teruggezet." } },
    fr: {
      once: { text: "Une chauffe en plus, dès que possible. Daikin la lance 15 à 30 minutes après votre appui. Ensuite, DCM remet votre programme habituel. Si la journée est pleine, une chauffe plus tardive laisse sa place un moment.", start: "Lancer {what}", plan: "La chauffe en plus ({what}) démarre {time}. Ensuite, DCM remet votre programme habituel.", back: "La chauffe en plus est terminée. DCM remet votre programme habituel.",
        error: { running: "Rien n'a été envoyé : l'eau chaude est déjà active dans votre programme.", soon: "Rien n'a été envoyé : une chauffe habituelle démarre bientôt." } },
     title: "Semaine d'eau chaude", none: "Aucune chauffe", intro: "Les chauffes de votre programme Onecta. Touchez un jour pour le modifier. DCM ne propose rien tant que le même jour ne le montre pas à chaque fois.", use: "Votre usage habituel", run: "Chauffe", tip: "Proposition", today: "Aujourd'hui", open: "Modifier {day}", move: "Modifier", also: "Aussi le", take: "Utiliser la proposition", save: "Enregistrer dans Onecta",
      add: "Ajouter une chauffe", remove: "Supprimer", earlier: "Une demi-heure plus tôt", later: "Une demi-heure plus tard", cancel: "Annuler",
      ask: "Ajouter une chauffe à {time} chaque semaine : {days}", askDrop: "Supprimer la chauffe de {time} chaque semaine : {days}", askMove: "Modifier la chauffe de {from} chaque semaine : début à {time} : {days}",
      comfort: "Confort", eco: "Éco", heat: "Chauffer jusqu'à", ecoAt: "Éco chauffe jusqu'à {t}, comme réglé sur la pompe à chaleur.", ecoLow: "C'est trop peu pour une douche.", ecoAny: "Éco chauffe jusqu'à la température Éco réglée sur la pompe à chaleur. DCM ne peut pas la lire ici.",
      advice: { add: "Chauffe supplémentaire conseillée vers {time} : {n} des {of} dernières fois, le ballon était froid alors qu'on utilisait encore de l'eau.", watch: "Trop peu d'eau chaude {n} des {of} dernières fois, mais le ballon n'était alors pas chauffé à {t}. DCM vérifie d'abord si cela suffit maintenant.",
        remove: "La chauffe de {time} semble inutile : les {n} dernières fois, il restait assez d'eau chaude jusqu'à la suivante." },
      fine: "Chaque jour a les chauffes nécessaires, d'après ce que DCM a vu.", state: { busy: "Vérification du programme chez Daikin…", wait: "Envoyé. En attente que Daikin affiche le changement. Cela prend environ une minute.", done: "Confirmé : Daikin affiche le changement.", late: "Daikin n'affiche pas encore le changement. Vérifiez le programme dans l'application Onecta.", refused: "Daikin n'a pas accepté le changement. Votre programme est resté le même." },
      error: { changed: "Rien n'a été envoyé : le programme a changé entre-temps. Regardez-le à nouveau et choisissez encore une fois.", busy: "Un autre changement est en cours. Patientez un instant.", smart: "L'eau chaude intelligente a déplacé une chauffe. Vous pourrez modifier la semaine dès qu'elle aura remis votre heure.",
        quota: "Rien n'a été envoyé : Daikin n'accepte plus de demandes aujourd'hui. Réessayez demain.", offline: "Rien n'a été envoyé : Daikin n'a pas répondu.", overlap: "Rien n'a été envoyé : il n'y a pas de place pour une chauffe à cette heure. Choisissez une autre heure.", full: "Rien n'a été envoyé : Daikin n'autorise pas plus de changements d'état ce jour-là. Supprimez ou déplacez d'abord une chauffe.", last: "Rien n'a été envoyé : c'est la seule chauffe de la semaine.", unauthorized: "Vous ne pouvez pas modifier ceci.", failed: "Il n'est pas certain que la demande soit partie. Vérifiez le programme dans l'application Onecta." },
      why: { no_schedule: "DCM ne peut modifier la semaine que si Daikin Onecta lui donne le programme d'eau chaude. Réglez les heures sur la pompe à chaleur ou dans l'application que vous utilisez.", off: "Le programme d'eau chaude est désactivé dans Onecta. Activez-le dans l'application Onecta pour utiliser cette semaine.", smart: "L'eau chaude intelligente a déplacé une chauffe. Vous pourrez modifier la semaine dès qu'elle aura remis votre heure." } },
    it: {
      once: { text: "Un ciclo in più, appena possibile. Daikin lo avvia da 15 a 30 minuti dopo la pressione. Poi DCM ripristina il programma normale. Se il giorno è pieno, un ciclo più tardi lascia il posto per un po'.", start: "Avvia {what}", plan: "Il ciclo in più ({what}) parte {time}. Poi DCM ripristina il programma normale.", back: "Il ciclo in più è finito. DCM sta ripristinando il programma normale.",
        error: { running: "Non è stato inviato nulla: l'acqua calda è già attiva nel programma.", soon: "Non è stato inviato nulla: un ciclo normale parte tra poco." } },
     title: "Settimana dell'acqua calda", none: "Nessun ciclo", intro: "I cicli del tuo programma Onecta. Tocca un giorno per modificarlo. DCM propone qualcosa solo se lo stesso giorno lo mostra ogni volta.", use: "Il tuo uso abituale", run: "Ciclo", tip: "Proposta", today: "Oggi", open: "Modifica {day}", move: "Modifica", also: "Anche di", take: "Usa la proposta", save: "Salva in Onecta",
      add: "Aggiungi un ciclo", remove: "Rimuovi", earlier: "Mezz'ora prima", later: "Mezz'ora dopo", cancel: "Annulla",
      ask: "Aggiungi un ciclo alle {time} ogni settimana: {days}", askDrop: "Rimuovi il ciclo delle {time} ogni settimana: {days}", askMove: "Modifica il ciclo delle {from} ogni settimana: inizio alle {time}: {days}",
      comfort: "Comfort", eco: "Eco", heat: "Scalda fino a", ecoAt: "Eco scalda fino a {t}, come impostato sulla pompa di calore.", ecoLow: "È troppo poco per una doccia.", ecoAny: "Eco scalda fino alla temperatura Eco impostata sulla pompa di calore. DCM qui non può leggerla.",
      advice: { add: "Ciclo extra consigliato verso le {time}: {n} delle ultime {of} volte il serbatoio era freddo mentre si usava ancora acqua.", watch: "Poca acqua calda {n} delle ultime {of} volte, ma allora il serbatoio non era scaldato a {t}. DCM verifica prima se ora basta.",
        remove: "Il ciclo delle {time} sembra inutile: le ultime {n} volte restava abbastanza acqua calda fino al successivo." },
      fine: "Ogni giorno ha i cicli necessari, per quanto DCM ha visto.", state: { busy: "Controllo del programma presso Daikin…", wait: "Inviato. In attesa che Daikin mostri la modifica. Serve circa un minuto.", done: "Confermato: Daikin mostra la modifica.", late: "Daikin non mostra ancora la modifica. Controlla il programma nell'app Onecta.", refused: "Daikin non ha accettato la modifica. Il programma è rimasto com'era." },
      error: { changed: "Non è stato inviato nulla: nel frattempo il programma è cambiato. Guardalo di nuovo e scegli ancora.", busy: "È in corso un'altra modifica. Attendi un momento.", smart: "L'acqua calda intelligente ha spostato un ciclo. Potrai modificare la settimana quando avrà ripristinato il tuo orario.",
        quota: "Non è stato inviato nulla: Daikin non accetta altre richieste oggi. Riprova domani.", offline: "Non è stato inviato nulla: Daikin non ha risposto.", overlap: "Non è stato inviato nulla: a quell'ora non c'è posto per un ciclo. Scegli un altro orario.", full: "Non è stato inviato nulla: Daikin non consente altre commutazioni in questo giorno. Rimuovi o sposta prima un ciclo.", last: "Non è stato inviato nulla: è l'unico ciclo della settimana.", unauthorized: "Non puoi modificarlo.", failed: "Non è certo che sia stato inviato. Controlla il programma nell'app Onecta." },
      why: { no_schedule: "DCM può modificare la settimana solo se Daikin Onecta fornisce il programma dell'acqua calda. Imposta gli orari sulla pompa di calore o nell'app che usi.", off: "Il programma dell'acqua calda in Onecta è spento. Attivalo nell'app Onecta per usare questa settimana.", smart: "L'acqua calda intelligente ha spostato un ciclo. Potrai modificare la settimana quando avrà ripristinato il tuo orario." } },
    de: {
      once: { text: "Ein zusätzlicher Lauf, so bald wie möglich. Daikin startet ihn 15 bis 30 Minuten nach dem Drücken. Danach stellt DCM Ihren normalen Zeitplan wieder her. Ist der Tag voll, macht ein späterer Lauf vorübergehend Platz.", start: "{what} starten", plan: "Der zusätzliche Lauf ({what}) startet {time}. Danach stellt DCM Ihren normalen Zeitplan wieder her.", back: "Der zusätzliche Lauf ist vorbei. DCM stellt Ihren normalen Zeitplan wieder her.",
        error: { running: "Es wurde nichts gesendet: Warmwasser ist im Zeitplan bereits an.", soon: "Es wurde nichts gesendet: Ein normaler Lauf startet bald." } },
     title: "Warmwasser-Woche", none: "Kein Lauf", intro: "Die Läufe in Ihrem Onecta-Zeitplan. Tippen Sie auf einen Tag, um ihn zu ändern. DCM schlägt erst etwas vor, wenn derselbe Tag es immer wieder zeigt.", use: "Ihr üblicher Verbrauch", run: "Lauf", tip: "Vorschlag", today: "Heute", open: "{day} ändern", move: "Ändern", also: "Auch am", take: "Vorschlag nutzen", save: "In Onecta speichern",
      add: "Lauf hinzufügen", remove: "Entfernen", earlier: "Eine halbe Stunde früher", later: "Eine halbe Stunde später", cancel: "Abbrechen",
      ask: "Jede Woche einen Lauf um {time} hinzufügen: {days}", askDrop: "Den Lauf um {time} jede Woche entfernen: {days}", askMove: "Den Lauf von {from} jede Woche ändern: Start um {time}: {days}",
      comfort: "Komfort", eco: "Eco", heat: "Heizen auf", ecoAt: "Eco heizt auf {t}, wie an der Wärmepumpe eingestellt.", ecoLow: "Das ist zu wenig für eine Dusche.", ecoAny: "Eco heizt auf die Eco-Temperatur der Wärmepumpe. DCM kann sie hier nicht lesen.",
      advice: { add: "Zusätzlicher Lauf gegen {time} empfohlen: {n} der letzten {of} Male war der Speicher kalt, während noch Wasser gebraucht wurde.", watch: "{n} der letzten {of} Male zu wenig Warmwasser, aber damals wurde der Speicher nicht auf {t} geheizt. DCM prüft zuerst, ob das jetzt reicht.",
        remove: "Der Lauf um {time} scheint unnötig: Die letzten {n} Male war bis zum nächsten Lauf genug Warmwasser übrig." },
      fine: "Jeder Tag hat die nötigen Läufe, soweit DCM das gesehen hat.", state: { busy: "Zeitplan bei Daikin wird geprüft…", wait: "Gesendet. Warten, bis Daikin die Änderung zeigt. Das dauert etwa eine Minute.", done: "Bestätigt: Daikin zeigt die Änderung.", late: "Daikin zeigt die Änderung noch nicht. Prüfen Sie den Zeitplan in der Onecta-App.", refused: "Daikin hat die Änderung nicht angenommen. Der Zeitplan ist unverändert." },
      error: { changed: "Es wurde nichts gesendet: Der Zeitplan hat sich inzwischen geändert. Sehen Sie ihn sich an und wählen Sie erneut.", busy: "Eine andere Änderung läuft noch. Warten Sie einen Moment.", smart: "Intelligentes Warmwasser hat gerade einen Lauf verschoben. Sie können die Woche ändern, sobald es Ihre Zeit zurückgestellt hat.",
        quota: "Es wurde nichts gesendet: Daikin lässt heute keine Anfragen mehr zu. Versuchen Sie es morgen erneut.", offline: "Es wurde nichts gesendet: Daikin hat nicht geantwortet.", overlap: "Es wurde nichts gesendet: Zu dieser Zeit ist kein Platz für einen Lauf. Wählen Sie eine andere Zeit.", full: "Es wurde nichts gesendet: Daikin erlaubt an diesem Tag keine weiteren Schaltzeiten. Entfernen oder verschieben Sie zuerst einen Lauf.", last: "Es wurde nichts gesendet: Das ist der einzige Lauf der Woche.", unauthorized: "Sie dürfen das nicht ändern.", failed: "Es ist nicht sicher, dass dies gesendet wurde. Prüfen Sie den Zeitplan in der Onecta-App." },
      why: { no_schedule: "DCM kann die Woche nur ändern, wenn Daikin Onecta den Warmwasser-Zeitplan liefert. Stellen Sie die Zeiten an der Wärmepumpe oder in Ihrer App ein.", off: "Der Warmwasser-Zeitplan in Onecta ist aus. Schalten Sie ihn in der Onecta-App ein, um diese Woche zu nutzen.", smart: "Intelligentes Warmwasser hat gerade einen Lauf verschoben. Sie können die Woche ändern, sobald es Ihre Zeit zurückgestellt hat." } },
  };

  const RUN_S = 2 * 3600;
  const DAY_S = 86400;
  const facts = (m) => m.hw?.attributes?.week_plan || null;
  const scope = (m) => JSON.stringify([m.hwEntry, m.hass?.user?.id, m.hass?.user?.is_admin, facts(m)?.entity]);
  const local = (m, ui) => ui?.scope === scope(m) ? ui : null;
  const canEdit = (m) => !!m.hwEntry && !!m.hass?.user && m.hass.connected !== false
    && m.hw?.state !== "unavailable" && !!facts(m)?.entity && !!facts(m)?.seen;
  const clock = (sec) => String(Math.floor(sec / 3600)).padStart(2, "0") + ":" + String(Math.floor((sec % 3600) / 60)).padStart(2, "0");
  /* The weekday name in the language of the card; 1 January 2024 was a Monday. */
  const dayName = (index, lang, style = "long") => new Date(Date.UTC(2024, 0, 1 + index)).toLocaleDateString(lang, { weekday: style, timeZone: "UTC" });
  const pct = (sec) => (sec / DAY_S * 100).toFixed(2) + "%";

  function status(d, ui) {
    const known = d.request;
    if (ui?.busy) return "busy";
    /* Not known any more (Home Assistant restarted): do not wait for ever. */
    if (ui?.sent && !(known && known.at >= ui.sent)) return Date.now() / 1000 - ui.sent < 600 ? "wait" : null;
    return known && ["wait", "done", "late", "refused"].includes(known.state) ? known.state : null;
  }

  // Weekly edits and one-off runs share the same Onecta schedule.
  const busy = (d, ...contexts) => Boolean(d.once) || contexts.some(ui => ["busy", "wait"].includes(status(d, ui || {})));

  /* One extra run now (#1903). Null when the week cannot be changed here: then the page has nothing to start. */
  function once(m) {
    const d = facts(m), L = WORDS[m.lang] || WORDS.en, E = P.model.esc, fill = P.model.fill, ui = local(m, m.extraRun) || {}, O = L.once;
    if (!d || !d.entity || !Array.isArray(d.days)) return null;
    const mine = d.request?.change === "once" || ui.busy || ui.sent, state = mine ? status(d, ui) : null, row = d.once, now = Date.now() / 1000;
    const temp = (v) => (v === "eco" ? d.eco_c : d.target_c), what = (v) => L[v || "comfort"] + (typeof temp(v) === "number" ? " · " + Math.round(temp(v)) + " °C" : "");
    const when = (ts) => new Intl.DateTimeFormat(m.lang, { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      ...(m.hass?.config?.time_zone ? { timeZone: m.hass.config.time_zone } : {}) }).format(new Date(ts * 1000));
    const wait = state === "busy" || state === "wait", locked = busy(d, ui, local(m, m.weekPlan)), say = ui.error ? O.error[ui.error] || L.error[ui.error] || L.error.failed : state ? L.state[state] : "";
    const button = (v) => `<button type="button" class="btn pri" data-hw-once="${v || ""}" data-entry="${E(m.hwEntry || "")}"${canEdit(m) ? "" : " disabled"}>${E(fill(O.start, { what: what(v) }))}</button>`;
    return `<section class="hw-extra" aria-label="${E(m.T.waterComfort.extraBoost.title)}" aria-busy="${wait}"><div><h4>${E(m.T.waterComfort.extraBoost.title)}</h4><p>${E(O.text)}</p>`
      + (say ? `<div role="status" class="hw-extra-status">${E(say)}</div>` : "")
      + (row && state !== "refused" ? `<p>${E(now < row.end_ts ? fill(O.plan, { what: what(row.level), time: when(row.start_ts) }) : O.back)}</p>` : "")
      + (d.reason ? `<p class="note">${E(L.why[d.reason] || L.why.no_schedule)}</p>` : d.eco && d.eco_c !== null && d.eco_c < 45 && !row ? `<p class="muted">${E(fill(L.ecoAt, { t: Math.round(d.eco_c) + " °C" }) + " " + L.ecoLow)}</p>` : "")
      + `</div>` + (d.reason || row || locked ? "" : `<div class="hw-extra-action">${(d.eco ? ["eco", "comfort"] : [null]).map(button).join("")}</div>`) + `</section>`;
  }

  function startOnce(card, el) {
    const m = card._m, d = m && facts(m), level = el.getAttribute("data-hw-once");
    if (el.disabled || !d || !canEdit(m) || d.reason || busy(d, local(m, card._ui.weekPlan), local(m, card._ui.extraRun))
        || (d.eco ? !["eco", "comfort"].includes(level) : level !== "")) return;
    const key = scope(m), entry = m.hwEntry, seen = d.seen, user = m.hass.user;
    if (el.getAttribute("data-entry") !== entry) return;
    const request = { type: "daikin_cycle_ml/hot_water_once", entry_id: entry, entity: d.entity, seen, ...(level ? { level } : {}) };
    const keep = (next) => { const value = { ...next, scope: key }; card._ui.extraRun = value; card._draw(true); return value; };
    const pending = keep({ busy: true });
    const matching = () => card.isConnected && card._m && scope(card._m) === key && canEdit(card._m)
      && card._hass?.connected !== false && !!card._hass?.user
      && card._hass.user.id === user.id && card._hass.user.is_admin === user.is_admin && card._ui.extraRun === pending;
    Promise.resolve().then(async () => {
      if (!matching()) return;
      const latest = facts(card._m);
      if (latest.seen !== seen || latest.reason || busy(latest, local(card._m, card._ui.weekPlan))
          || (latest.eco ? !["eco", "comfort"].includes(level) : level !== "")) {
        keep({ error: "changed" }); return;
      }
      try {
        const r = await card._hass.callWS(request);
        if (matching()) keep({ sent: r?.at || 0 });
      } catch (e) {
        if (matching()) keep({ error: WORDS.en.once.error[e?.code] || WORDS.en.error[e?.code] ? e.code : "failed" });
      }
    }).finally(() => {
      if (card._ui.extraRun === pending) { card._ui.extraRun = null; card._draw(true); }
    });
  }

  /* Can the change being made also be done on this day? */
  function fits(row, edit) {
    if (edit.change === "add") return !row.runs.some((at) => Math.abs(at - edit.time) < RUN_S);
    return row.runs.includes(edit.from);
  }
  const chosen = (d, edit) => d.days.map((row, i) => i).filter((i) => edit.days.includes(i) && fits(d.days[i], edit));

  /* Midnight to midnight: the usual use, the runs, the proposal and the change being made. */
  function track(m, row, index, edit, mine, L) {
    const E = P.model.esc, tip = row.advice, heat = m.waterWeek?.rows?.[index]?.cells || [], top = m.waterWeek?.max || 1;
    const block = (sec, cls, label) => `<i class="run ${cls}" style="left:${pct(Math.min(sec, DAY_S - RUN_S))};width:${pct(RUN_S)}" title="${E(label + " " + clock(sec))}"></i>`;
    let html = heat.map((c, i) => (c && c.p > 0 ? `<i class="use" style="left:${pct(i * 1800)};width:${pct(1800)};opacity:${(0.12 + 0.4 * c.p / top).toFixed(2)}"></i>` : "")).join("");
    for (const sec of row.runs) html += block(sec, (row.eco?.includes(sec) ? "is-eco " : "") + (mine && edit.change !== "add" && edit.from === sec ? "is-old" : tip?.kind === "remove" && tip.time_s === sec ? "is-doubt" : ""), row.eco?.includes(sec) ? L.eco : L.run);
    if (mine && edit.change !== "remove") html += block(edit.time, "is-new" + (edit.level === "eco" ? " is-eco" : ""), L.run);
    else if (!mine && tip?.kind === "add") html += block(tip.time_s, "is-tip", L.tip);
    if (row.today !== undefined) html += `<i class="now" style="left:${pct(row.today)}"></i>`;
    return `<span class="hw-plan7-track">${html}</span>`;
  }

  function render(m) {
    const d = facts(m), L = WORDS[m.lang] || WORDS.en, E = P.model.esc, fill = P.model.fill, ui = local(m, m.weekPlan) || {};
    if (!d || !Array.isArray(d.days) || !d.days.some((r) => r.runs.length || r.advice)) return "";
    const now = d.request?.change === "once" && !ui.busy && !ui.sent ? null : status(d, ui);
    const locked = !canEdit(m) || Boolean(d.reason) || busy(d, ui, local(m, m.extraRun)), edit = locked ? null : ui.edit || null;
    const button = (act, label, data = {}, cls = "", title = "") => `<button type="button" class="btn${cls}" data-hw-week="${act}" data-entry="${E(m.hwEntry || "")}"`
      + Object.entries(data).map(([k, v]) => ` data-${k}="${E(v)}"`).join("") + (title ? ` aria-label="${E(title)}" title="${E(title)}"` : "") + `>${E(label)}</button>`;
    const what = (tip) => fill(L.advice[tip.kind] || "", { time: clock(tip.time_s), n: tip.times, of: tip.of, t: d.target_c === null ? "—" : Math.round(d.target_c) + " °C" });
    // Onecta's weekday schedule is in the home's civil timezone, not the viewer's.
    let today = -1, seconds = 0;
    if (m.hass?.config?.time_zone) {
      try {
        const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {timeZone: m.hass.config.time_zone,
          weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23"}).formatToParts(new Date()).map(({type, value}) => [type, value]));
        today = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(parts.weekday);
        seconds = Number(parts.hour) * 3600 + Number(parts.minute) * 60;
      } catch { /* Unknown home timezone: leave out the marker rather than guess. */ }
    }
    const picked = edit ? chosen(d, edit) : [], names = edit ? d.days.map((_, i) => i).filter(i => edit.days.includes(i)).map(i => dayName(i, m.lang)).join(", ") : "";
    let html = `<section class="hw-plan7" aria-label="${E(L.title)}"><h4>${E(L.title)}</h4><p class="muted">${E(L.intro)}</p>`;
    if (ui.error) html += `<p class="hw-plan7-state is-error" role="status">${E(L.error[ui.error] || L.error.failed)}</p>`;
    else if (now) html += `<p class="hw-plan7-state is-${now}" role="status">${E(L.state[now])}</p>`;
    if (d.reason) html += `<p class="note">${E(L.why[d.reason] || L.why.no_schedule)}</p>`;
    html += `<div class="hw-plan7-axis" aria-hidden="true"><span></span><span>${[0, 6, 12, 18, 24].map((h) => `<em style="left:${h / 24 * 100}%">${h}</em>`).join("")}</span></div>`;
    d.days.forEach((raw, index) => {
      const row = index === today ? { ...raw, today: seconds } : raw, day = dayName(index, m.lang), tip = row.advice, open = ui.open === index, name = (sec) => clock(sec) + (row.eco?.includes(sec) ? " " + L.eco : ""), times = row.runs.length ? row.runs.map(name).join(" · ") : L.none;
      html += `<div class="hw-plan7-day${open ? " is-open" : ""}${index === today ? " is-today" : ""}"><button type="button" class="hw-plan7-row" data-hw-week="open" data-day="${index}" aria-expanded="${open}" aria-label="${E(fill(L.open, { day }) + ": " + times + (index === today ? ", " + L.today : "") + (tip ? ", " + L.tip : ""))}">`
        + `<b>${E(dayName(index, m.lang, "short"))}</b>${track(m, row, index, edit, picked.includes(index), L)}<small>${E(times)}</small>${tip && tip.kind !== "watch" ? `<span class="hw-plan7-badge">${E(L.tip)}</span>` : ""}</button>`;
      if (open) {
        html += `<div class="hw-plan7-panel"><h5>${E(day)}</h5>`;
        if (tip) html += `<p class="hw-plan7-tip is-${E(tip.kind)}">${E(what(tip))}</p>` + (!locked && !edit && tip.kind !== "watch" ? button("take", L.take, {}, " pri") : "");
        if (!locked && !edit) html += row.runs.map((sec) => `<div class="hw-plan7-run"><b>${E(name(sec))}</b>${button("move", L.move, { time: sec }, "", L.move + ": " + clock(sec))}${button("remove", L.remove, { time: sec }, "", L.remove + ": " + clock(sec))}</div>`).join("")
          + button("add", "＋ " + L.add);
        if (edit) {
          if (edit.change !== "remove") html += `<div class="hw-plan7-time">${button("earlier", "−", {}, "", L.earlier)}<output aria-live="polite">${clock(edit.time)}</output>${button("later", "+", {}, "", L.later)}</div>`;
          if (d.eco && edit.change !== "remove") {
            const low = d.eco_c === null ? L.ecoAny : fill(L.ecoAt, { t: Math.round(d.eco_c) + " °C" }) + (d.eco_c < 45 ? " " + L.ecoLow : "");
            html += `<fieldset><legend>${E(L.heat)}</legend>${["comfort", "eco"].map((v) => { const t = v === "eco" ? d.eco_c : d.target_c; return `<button type="button" class="hw-plan7-chip" data-hw-week="level" data-level="${v}" aria-pressed="${edit.level === v}">${E(L[v] + (t === null ? "" : " · " + Math.round(t) + " °C"))}</button>`; }).join("")}</fieldset>${edit.level === "eco" ? `<p class="muted">${E(low)}</p>` : ""}`;
          }
          html += `<fieldset><legend>${E(L.also)}</legend>` + d.days.map((r, i) => (i === index ? "" : `<button type="button" class="hw-plan7-chip" data-hw-week="also" data-day="${i}" aria-pressed="${edit.days.includes(i)}" aria-label="${E(dayName(i, m.lang))}"${fits(r, edit) || edit.days.includes(i) ? "" : " disabled"}>${E(dayName(i, m.lang, "short"))}</button>`)).join("") + "</fieldset>"
            + `<p><b>${E(fill(edit.change === "add" ? L.ask : edit.change === "move" ? L.askMove : L.askDrop, { time: clock(edit.change === "remove" ? edit.from : edit.time), from: clock(edit.from ?? 0), days: names }) + (d.eco && edit.change !== "remove" ? ` (${L[edit.level]})` : ""))}</b></p>`
            + `<div class="hw-plan7-end">${edit.change === "move" && edit.time === edit.from && edit.level === edit.was ? "" : button("send", L.save, {}, " pri")}${button("cancel", L.cancel)}</div>`;
        }
        html += "</div>";
      }
      html += "</div>";
    });
    const tips = d.days.map((r) => r.advice?.kind);
    html += `<p class="hw-plan7-key muted"><span><i class="run"></i>${E(L.run)}</span>${d.days.some((r) => r.eco?.length) ? `<span><i class="run is-eco"></i>${E(L.eco)}</span>` : ""}${tips.some((k) => k && k !== "watch") ? `<span><i class="run is-tip"></i>${E(L.tip)}</span>` : ""}${m.waterWeek ? `<span><i class="use"></i>${E(L.use)}</span>` : ""}</p>`;
    if (!tips.some(Boolean)) html += `<p class="muted">${E(L.fine)}</p>`;
    return html + "</section>";
  }

  function click(card, el) {
    if (el.getAttribute("data-hw-once") !== null) { startOnce(card, el); return true; }
    const act = el.getAttribute("data-hw-week");
    if (!act) return false;
    const m = card._m, d = m && facts(m), ui = m && local(m, card._ui.weekPlan) || {}, edit = ui.edit;
    if (el.disabled || !d || ui.busy) return true;
    const key = scope(m);
    const keep = (next) => { const value = { ...next, scope: key }; card._ui.weekPlan = value; card._draw(true); return value; };
    const index = Number(el.getAttribute("data-day")), at = Number(el.getAttribute("data-time")), open = ui.open;
    if (act === "open") { keep({ ...ui, error: undefined, edit: null, open: open === index ? null : index }); return true; }
    if (!canEdit(m) || d.reason || busy(d, ui, local(m, card._ui.extraRun))) return true;
    const start = (change, from, time) => {
      const level = from !== null && d.days[open].eco?.includes(from) ? "eco" : "comfort";
      keep({ open, edit: { change, from, time, level, was: level, days: [open] } });
    };
    if (act === "add") start("add", null, d.days[open].runs.some((s) => Math.abs(s - LATEST + 1800) < RUN_S) ? 6 * 3600 : LATEST - 1800);
    else if (act === "move" || act === "remove") start(act, at, at);
    else if (act === "take") { const tip = d.days[open].advice; start(tip.kind, tip.kind === "remove" ? tip.time_s : null, tip.time_s); }
    else if (act === "cancel") keep({ open });
    else if (!edit) return true;
    else if (act === "earlier" || act === "later") keep({ open, edit: { ...edit, time: Math.min(LATEST, Math.max(0, edit.time + (act === "later" ? 1800 : -1800))) } });
    else if (act === "level") keep({ open, edit: { ...edit, level: el.getAttribute("data-level") } });
    else if (act === "also") keep({ open, edit: { ...edit, days: edit.days.includes(index) ? edit.days.filter((i) => i !== index) : [...edit.days, index] } });
    else if (act === "send") {
      const days = chosen(d, edit);
      if (!days.length || days.length !== edit.days.length) { keep({ open, edit, error: "overlap" }); return true; }
      const entry = m.hwEntry, seen = d.seen, user = m.hass.user;
      if (el.getAttribute("data-entry") !== entry) return true;
      const request = { type: COMMAND, entry_id: entry, entity: d.entity, seen,
        change: edit.change, weekdays: days.map((i) => d.days[i].weekday), time: clock(edit.change === "add" ? edit.time : edit.from), ...(edit.change === "move" ? { to: clock(edit.time) } : {}), ...(d.eco && edit.change !== "remove" ? { level: edit.level } : {}) };
      const pending = keep({ open, busy: true });
      const matching = () => card.isConnected && card._m && scope(card._m) === key && canEdit(card._m)
        && card._hass?.connected !== false && !!card._hass?.user
        && card._hass.user.id === user.id && card._hass.user.is_admin === user.is_admin && card._ui.weekPlan === pending;
      /* Revalidate after the draw and before sending. A late reply belongs only to its original draft. */
      Promise.resolve().then(async () => {
        if (!matching()) return;
        const latest = facts(card._m);
        if (latest.seen !== seen || latest.reason || busy(latest, local(card._m, card._ui.extraRun))) {
          keep({ open, edit, error: "changed" }); return;
        }
        try {
          const r = await card._hass.callWS(request);
          if (matching()) keep({ sent: r?.at || 0 });
        } catch (e) {
          if (matching()) keep({ open, error: WORDS.en.error[e?.code] ? e.code : "failed" });
        }
      }).finally(() => {
        if (card._ui.weekPlan === pending) { card._ui.weekPlan = null; card._draw(true); }
      });
    }
    return true;
  }

  const style = `
    .hw-plan7{min-width:0;margin:12px 0;padding:14px;border:1px solid var(--divider-color,#8884);border-radius:16px;background:var(--secondary-background-color)}
    .hw-plan7 h4,.hw-plan7 p{margin:0 0 8px}.hw-plan7 h5{margin:0 0 6px;font-size:1.05em}.hw-plan7 h5::first-letter{text-transform:uppercase}
    .hw-plan7 .btn{min-height:44px;min-width:44px;margin:0;white-space:normal}
    .hw-plan7-axis,.hw-plan7-row{display:grid;grid-template-columns:2.6em minmax(0,1fr);column-gap:8px;align-items:center}
    .hw-plan7-axis{padding:0 8px;color:var(--secondary-text-color)}.hw-plan7-axis span{position:relative;height:1.4em}
    .hw-plan7-axis em{position:absolute;font-size:.75em;font-style:normal;transform:translateX(-50%)}
    .hw-plan7-day{border-radius:12px;margin-top:4px}.hw-plan7-day.is-open{background:var(--card-background-color,#fff);box-shadow:0 1px 4px #0003}
    .hw-plan7-row{width:100%;min-height:52px;padding:6px 8px;border:0;border-radius:12px;background:none;color:inherit;font:inherit;text-align:left;cursor:pointer}
    .hw-plan7-row:hover{background:color-mix(in srgb,var(--primary-color,#0288d1) 8%,transparent)}.hw-plan7-row:focus-visible,.hw-plan7-chip:focus-visible{outline:2px solid var(--primary-color,#0288d1);outline-offset:1px}
    .hw-plan7-row b::first-letter{text-transform:uppercase}.hw-plan7-day.is-today b{color:var(--primary-color,#0288d1)}
    .hw-plan7-row small{grid-column:2;color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
    .hw-plan7-badge{grid-column:2;justify-self:end;margin-top:-1.5em;padding:1px 8px;border-radius:10px;font-size:.75em;font-weight:700;color:#7a3e00;background:#ffe2b8}
    .hw-plan7-track{position:relative;display:block;height:22px;border-radius:6px;overflow:hidden;background:repeating-linear-gradient(90deg,transparent 0 calc(25% - 1px),var(--divider-color,#8884) calc(25% - 1px) 25%),color-mix(in srgb,var(--divider-color,#8884) 35%,transparent)}
    .hw-plan7 i.use{position:absolute;top:0;bottom:0;background:#8e6bbf}.hw-plan7 i.now{position:absolute;top:0;bottom:0;width:2px;background:var(--error-color,#db4437)}
    .hw-plan7 i.run{position:absolute;top:3px;bottom:3px;box-sizing:border-box;border-radius:5px;background:var(--primary-color,#0288d1)}
    .hw-plan7 i.run.is-eco{background:#3f8f5b}.hw-plan7 i.run.is-eco.is-new{box-shadow:0 0 0 2px var(--card-background-color,#fff),0 0 0 4px #3f8f5b}
    .hw-plan7 i.run.is-tip{background:#ffe2b8;border:2px dashed #b26a00}.hw-plan7 i.run.is-doubt{border:2px dashed #b26a00;opacity:.55}
    .hw-plan7 i.run.is-old{opacity:.25}.hw-plan7 i.run.is-new{box-shadow:0 0 0 2px var(--card-background-color,#fff),0 0 0 4px var(--primary-color,#0288d1)}
    .hw-plan7-panel{padding:4px 12px 12px}.hw-plan7-run,.hw-plan7-time,.hw-plan7-end{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
    .hw-plan7-run>b{min-width:3.4em;font-variant-numeric:tabular-nums}.hw-plan7-time output{min-width:3.2em;text-align:center;font-size:1.5em;font-weight:700;font-variant-numeric:tabular-nums}
    .hw-plan7 fieldset{border:0;margin:0 0 8px;padding:0;display:flex;flex-wrap:wrap;gap:6px}.hw-plan7 legend{padding:0 0 4px;color:var(--secondary-text-color)}
    .hw-plan7-chip{min-width:44px;min-height:44px;padding:0 8px;border:1px solid var(--divider-color,#8884);border-radius:22px;background:none;color:inherit;font:inherit;cursor:pointer}
    .hw-plan7-chip[aria-pressed=true]{background:var(--primary-color,#0288d1);border-color:transparent;color:var(--text-primary-color,#fff);font-weight:700}.hw-plan7-chip:disabled{opacity:.35;cursor:default}
    .hw-plan7-key{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:10px!important;font-size:.85em}.hw-plan7-key span{display:inline-flex;align-items:center;gap:6px}
    .hw-plan7-key i.run,.hw-plan7-key i.use{position:static;width:16px;height:12px;border-radius:3px}.hw-plan7-key i.use{opacity:.5}
    .hw-plan7-state{font-weight:700}.hw-plan7-state.is-error,.hw-plan7-state.is-late,.hw-plan7-state.is-refused{color:var(--error-color,#b3261e)}`;

  P.week = { render, once, click, style, WORDS };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
