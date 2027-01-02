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
  const FOLLOW = "daikin_cycle_ml/tank_follow";
  const WORDS = {
    en: { who: "Who chooses the temperature?", mine: "I choose", auto: "Automatic", follows: "DCM follows what you use: one temperature per run.", own: "Next run, {day}: {t}, your own setting. DCM has no learned temperature for this run.", short: "Next run, {day}: {t}, as hot as the heat pump gets by itself. You usually use more hot water than one tank holds.", sun: "Sun to spare: DCM heats the next run {k} warmer.", days: "Tank temperature per run", own_days: "{d}: your own setting. DCM has no learned temperature for this run.", days_say: "Learned from your use. This can be higher or lower than the temperature you chose yourself. With Automatic, DCM sets it in the hour before the run, never below 45 °C. Around a disinfection nothing changes.", learning: "DCM is still learning what you use per run. Until then your own temperature stays.", ended: "Another temperature was set. So DCM stopped following your use.", memory: "Automatic needs one setting in ESPAltherma: turn on 'working memory only' under Settings → Experimental. Otherwise every change wears the unit's permanent memory.", more: "How this works",
      title: "Tank target", now: "The unit heats the tank to", change: "Change it myself", set: "Set {t}", less: "1 degree lower", more_deg: "1 degree higher",
      restore: "Back to the unit's own curve", advice: "Advice from your use: {t}", range: "From {low} to {high}.",
      by: { curve: "The unit works this out from its own curve: {warm} in mild weather, {cold} in cold weather.", curve_plain: "The unit works this out from its own curve.",
        set: "This temperature was set by hand.", smart: "Smart hot water set this temperature for now. It puts your own setting back by itself." },
      saved: "Your temperature replaces the unit's own curve until you go back. The unit remembers it, also after a power cut.", held: "Your temperature replaces the unit's own curve until you go back. It is not stored in the unit's permanent memory. When ESPAltherma ends it sooner, DCM sets it again: see Release a held target after on its web page, under Settings → Experimental. Set that to 0 (never) to keep your temperature. It then also stays when Home Assistant stops.",
      smart: "Smart hot water picks the best time and keeps this temperature. It can also raise the temperature for a short time, if you choose an extra run in its settings and turn on 'working memory only' in ESPAltherma.",
      why: { not_linked: "DCM found a controller that can set the temperature, but it is not proven that it belongs to this heat pump. Link it to this heat pump in the Control tab.", no_control: "The temperature can only be changed on the heat pump itself. DCM found no controller here that may set it.", restoring: "The unit is getting its own curve back. One moment.", smart: "To change it yourself, first pause Smart hot water in the Control tab." },
      busy: "Sending…", wait: "Sent. Waiting until the unit confirms it.", done: "Confirmed by the unit.", late: "The unit has not confirmed it yet. Check the temperature on the heat pump.", released: "The unit confirmed {t} at {from} and went back to its own curve at {to}. Did you not do that yourself? ESPAltherma can end a temperature after a while. You can change that on ESPAltherma's own web page: Settings → Experimental → Release a held target after.", failed: "It is not certain that this was sent. Check the temperature on the heat pump.", changed: "Nothing was sent: something changed in the meantime. Look again and try once more.", denied: "You may not change this. Ask an administrator of Home Assistant." },
    pl: { who: "Kto wybiera temperaturę?", mine: "Ja wybieram", auto: "Automatycznie", follows: "DCM dopasowuje się do Twojego zużycia: jedna temperatura na cykl.", own: "Następny cykl, {day}: {t}, Twoje ustawienie. DCM nie ma wyuczonej temperatury dla tego cyklu.", short: "Następny cykl, {day}: {t}, tyle, ile pompa ciepła osiąga sama. Zwykle zużywasz więcej ciepłej wody, niż mieści zasobnik.", sun: "Nadmiar słońca: DCM grzeje następny cykl o {k} mocniej.", days: "Temperatura zasobnika na cykl", own_days: "{d}: Twoje ustawienie. DCM nie ma wyuczonej temperatury dla tego cyklu.", days_say: "Wyuczona z Twojego zużycia. Może być wyższa lub niższa od temperatury wybranej przez Ciebie. W trybie automatycznym DCM ustawia ją w ciągu godziny przed cyklem, nigdy poniżej 45 °C. W pobliżu dezynfekcji nic się nie zmienia.", learning: "DCM jeszcze uczy się zużycia na cykl. Do tego czasu obowiązuje Twoja temperatura.", ended: "Ustawiono inną temperaturę. Dlatego DCM przestał dopasowywać się do zużycia.", memory: "Tryb automatyczny wymaga jednego ustawienia w ESPAltherma: włącz tylko pamięć roboczą w Settings → Experimental. Inaczej każda zmiana zużywa pamięć trwałą urządzenia.", more: "Jak to działa",
      title: "Docelowa temperatura zasobnika", now: "Urządzenie grzeje zasobnik do", change: "Zmień samodzielnie", set: "Ustaw {t}", less: "1 stopień mniej", more_deg: "1 stopień więcej",
      restore: "Wróć do własnej krzywej urządzenia", advice: "Zalecenie według zużycia: {t}", range: "Od {low} do {high}.",
      by: { curve: "Urządzenie oblicza to z własnej krzywej: {warm} przy łagodnej pogodzie, {cold} przy mrozie.", curve_plain: "Urządzenie oblicza to z własnej krzywej.",
        set: "Tę temperaturę ustawiono ręcznie.", smart: "Inteligentna ciepła woda ustawiła tę temperaturę tymczasowo. Sama przywróci Twoje ustawienie." },
      saved: "Twoja temperatura zastępuje krzywą urządzenia, dopóki jej nie przywrócisz. Urządzenie ją pamięta, także po zaniku prądu.", held: "Twoja temperatura zastępuje krzywą urządzenia, dopóki jej nie przywrócisz. Nie jest zapisywana w pamięci trwałej urządzenia. Gdy ESPAltherma zakończy ją wcześniej, DCM ustawi ją ponownie: patrz Release a held target after na jej stronie WWW, w Settings → Experimental. Ustaw tam 0 (nigdy), aby zachować swoją temperaturę. Pozostanie ona wtedy także po zatrzymaniu Home Assistant.",
      smart: "Inteligentna ciepła woda wybiera najlepszą porę i zachowuje tę temperaturę. Może też na krótko ją podnieść, jeśli w jej ustawieniach wybierzesz dodatkowy cykl i włączysz w ESPAltherma tylko pamięć roboczą.",
      why: { not_linked: "DCM znalazł sterownik, który może ustawić temperaturę, ale nie ma dowodu, że należy do tej pompy ciepła. Połącz go z tą pompą na karcie Sterowanie.", no_control: "Temperaturę można zmienić tylko w samej pompie ciepła. DCM nie znalazł sterownika, który może ją ustawić.", restoring: "Urządzenie odzyskuje własną krzywą. Chwileczkę.", smart: "Aby zmienić ją samodzielnie, najpierw wstrzymaj inteligentną ciepłą wodę w karcie Sterowanie." },
      busy: "Wysyłanie…", wait: "Wysłano. Czekam na potwierdzenie urządzenia.", done: "Potwierdzone przez urządzenie.", late: "Urządzenie jeszcze tego nie potwierdziło. Sprawdź temperaturę w pompie ciepła.", released: "Urządzenie potwierdziło {t} o {from} i wróciło do własnej krzywej o {to}. To nie Ty? ESPAltherma może po pewnym czasie zakończyć taką temperaturę. Zmienisz to na stronie WWW ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Nie ma pewności, czy polecenie wysłano. Sprawdź temperaturę w pompie ciepła.", changed: "Nic nie wysłano: w międzyczasie coś się zmieniło. Sprawdź i spróbuj ponownie.", denied: "Nie możesz tego zmienić. Poproś administratora Home Assistant." },
    nl: { who: "Wie kiest de temperatuur?", mine: "Zelf kiezen", auto: "Automatisch", follows: "DCM volgt je verbruik: één temperatuur per beurt.", own: "Volgende beurt, {day}: {t}, je eigen instelling. DCM heeft voor deze beurt nog geen geleerde temperatuur.", short: "Volgende beurt, {day}: {t}, zo warm als de warmtepomp zelf haalt. Je gebruikt meestal meer warm water dan één tank bevat.", sun: "Zon over: DCM maakt de volgende beurt {k} warmer.", days: "Tanktemperatuur per beurt", own_days: "{d}: je eigen instelling. DCM heeft voor deze beurt geen geleerde temperatuur.", days_say: "Geleerd uit je verbruik. Dat kan hoger of lager zijn dan de temperatuur die je zelf koos. Op Automatisch stelt DCM ze in het uur vóór de beurt in, nooit onder 45 °C. Rond een ontsmetting verandert er niets.", learning: "DCM leert nog hoeveel je per beurt gebruikt. Tot dan blijft je eigen temperatuur staan.", ended: "Er is een andere temperatuur ingesteld. Daarom volgt DCM je verbruik niet meer.", memory: "Automatisch heeft één instelling in ESPAltherma nodig: zet 'alleen werkgeheugen' aan bij Settings → Experimental. Anders slijt elke wijziging het vaste geheugen van de unit.", more: "Hoe werkt dit?",
      title: "Doeltemperatuur tank", now: "De unit verwarmt de tank tot", change: "Zelf aanpassen", set: "Stel {t} in", less: "1 graad lager", more_deg: "1 graad hoger",
      restore: "Terug naar de eigen curve van de unit", advice: "Advies volgens je verbruik: {t}", range: "Van {low} tot {high}.",
      by: { curve: "De unit berekent dit met de eigen curve: {warm} bij zacht weer, {cold} bij koud weer.", curve_plain: "De unit berekent dit met de eigen curve.",
        set: "Deze temperatuur is met de hand ingesteld.", smart: "Slim warm water heeft deze temperatuur tijdelijk ingesteld. Het zet je eigen instelling zelf terug." },
      saved: "Jouw temperatuur vervangt de eigen curve van de unit tot je teruggaat. De unit onthoudt ze, ook na een stroomonderbreking.", held: "Jouw temperatuur vervangt de eigen curve van de unit tot je teruggaat. Ze komt niet in het vaste geheugen van de unit. Beëindigt ESPAltherma ze eerder, dan stelt DCM ze opnieuw in: zie Release a held target after op zijn webpagina, bij Settings → Experimental. Zet dat op 0 (nooit) om je temperatuur te houden. Ze blijft dan ook staan als Home Assistant stopt.",
      smart: "Slim warm water kiest de beste tijd en houdt deze temperatuur aan. Het kan de temperatuur ook even verhogen, als je in de instellingen ervan een extra run kiest en in ESPAltherma 'alleen werkgeheugen' aanzet.",
      why: { not_linked: "DCM vond een regelaar die de temperatuur kan instellen, maar het is niet bewezen dat die bij deze warmtepomp hoort. Koppel hem aan deze warmtepomp in het tabblad Regeling.", no_control: "De temperatuur kan alleen op de warmtepomp zelf worden aangepast. DCM vond hier geen regelaar die ze mag instellen.", restoring: "De unit krijgt de eigen curve terug. Even geduld.", smart: "Wil je ze zelf aanpassen, pauzeer dan eerst Slim warm water in het tabblad Regeling." },
      busy: "Versturen…", wait: "Verstuurd. Wachten tot de unit het bevestigt.", done: "Bevestigd door de unit.", late: "De unit heeft het nog niet bevestigd. Controleer de temperatuur op de warmtepomp.", released: "De unit bevestigde {t} om {from} en ging om {to} terug naar de eigen curve. Deed je dat niet zelf? ESPAltherma kan een temperatuur na een tijd beëindigen. Dat pas je aan op de webpagina van ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Het is niet zeker dat dit verstuurd is. Controleer de temperatuur op de warmtepomp.", changed: "Er is niets verstuurd: er is intussen iets veranderd. Kijk opnieuw en probeer het nog eens.", denied: "Je mag dit niet aanpassen. Vraag het aan een beheerder van Home Assistant." },
    fr: { who: "Qui choisit la température ?", mine: "Je choisis", auto: "Automatique", follows: "DCM suit votre usage : une température par chauffe.", own: "Prochaine chauffe, {day} : {t}, votre propre réglage. DCM n'a pas de température apprise pour cette chauffe.", short: "Prochaine chauffe, {day} : {t}, le maximum que la pompe à chaleur atteint seule. Vous utilisez en général plus d'eau chaude que le ballon n'en contient.", sun: "Soleil en trop : DCM chauffe la prochaine fois {k} de plus.", days: "Température du ballon par chauffe", own_days: "{d} : votre propre réglage. DCM n'a pas de température apprise pour cette chauffe.", days_say: "Apprise de votre usage. Elle peut être plus haute ou plus basse que celle que vous avez choisie. En automatique, DCM la règle dans l'heure avant la chauffe, jamais sous 45 °C. Autour d'une désinfection, rien ne change.", learning: "DCM apprend encore votre usage par chauffe. En attendant, votre propre température reste.", ended: "Une autre température a été réglée. DCM ne suit donc plus votre usage.", memory: "Le mode automatique demande un réglage dans ESPAltherma : activez la mémoire de travail seule sous Settings → Experimental. Sinon, chaque changement use la mémoire permanente de l'unité.", more: "Comment ça marche",
      title: "Consigne du ballon", now: "L'unité chauffe le ballon à", change: "Modifier moi-même", set: "Régler sur {t}", less: "1 degré de moins", more_deg: "1 degré de plus",
      restore: "Revenir à la courbe de l'unité", advice: "Conseil selon votre usage : {t}", range: "De {low} à {high}.",
      by: { curve: "L'unité la calcule avec sa propre courbe : {warm} par temps doux, {cold} par temps froid.", curve_plain: "L'unité la calcule avec sa propre courbe.",
        set: "Cette température a été réglée à la main.", smart: "L'eau chaude intelligente a réglé cette température pour un moment. Elle remet elle-même votre réglage." },
      saved: "Votre température remplace la courbe de l'unité jusqu'à ce que vous y reveniez. L'unité la retient, même après une coupure de courant.", held: "Votre température remplace la courbe de l'unité jusqu'à ce que vous y reveniez. Elle n'est pas écrite dans la mémoire permanente de l'unité. Si ESPAltherma y met fin plus tôt, DCM la règle à nouveau : voir Release a held target after sur sa page web, sous Settings → Experimental. Mettez 0 (jamais) pour garder votre température. Elle reste alors aussi quand Home Assistant s'arrête.",
      smart: "L'eau chaude intelligente choisit la meilleure heure et garde cette température. Elle peut aussi l'augmenter un court moment, si vous choisissez une chauffe supplémentaire dans ses réglages et activez la mémoire de travail seule dans ESPAltherma.",
      why: { not_linked: "DCM a trouvé un contrôleur qui peut régler la température, mais rien ne prouve qu'il appartient à cette pompe à chaleur. Associez-le dans l'onglet Contrôle.", no_control: "La température ne peut être modifiée que sur la pompe à chaleur. DCM n'a trouvé ici aucun contrôleur qui peut la régler.", restoring: "L'unité retrouve sa propre courbe. Un instant.", smart: "Pour la modifier vous-même, mettez d'abord l'eau chaude intelligente en pause dans l'onglet Contrôle." },
      busy: "Envoi…", wait: "Envoyé. En attente de la confirmation de l'unité.", done: "Confirmé par l'unité.", late: "L'unité ne l'a pas encore confirmé. Vérifiez la température sur la pompe à chaleur.", released: "L'unité a confirmé {t} à {from} et est revenue à sa propre courbe à {to}. Ce n'était pas vous ? ESPAltherma peut mettre fin à une température après un certain temps. Cela se règle sur la page web d'ESPAltherma : Settings → Experimental → Release a held target after.", failed: "Il n'est pas certain que la demande soit partie. Vérifiez la température sur la pompe à chaleur.", changed: "Rien n'a été envoyé : quelque chose a changé entre-temps. Vérifiez et réessayez.", denied: "Vous ne pouvez pas modifier ceci. Demandez à un administrateur de Home Assistant." },
    it: { who: "Chi sceglie la temperatura?", mine: "Scelgo io", auto: "Automatico", follows: "DCM segue il tuo uso: una temperatura per ciclo.", own: "Prossimo ciclo, {day}: {t}, la tua impostazione. DCM non ha una temperatura appresa per questo ciclo.", short: "Prossimo ciclo, {day}: {t}, il massimo che la pompa di calore raggiunge da sola. Di solito usi più acqua calda di quanta ne contiene un serbatoio.", sun: "Sole in più: DCM scalda il prossimo ciclo {k} in più.", days: "Temperatura del serbatoio per ciclo", own_days: "{d}: la tua impostazione. DCM non ha una temperatura appresa per questo ciclo.", days_say: "Appresa dal tuo uso. Può essere più alta o più bassa di quella scelta da te. In automatico DCM la imposta nell'ora prima del ciclo, mai sotto 45 °C. Vicino a una disinfezione non cambia nulla.", learning: "DCM sta ancora imparando il tuo uso per ciclo. Fino ad allora resta la tua temperatura.", ended: "È stata impostata un'altra temperatura. Per questo DCM non segue più il tuo uso.", memory: "L'automatico richiede un'impostazione in ESPAltherma: attiva la sola memoria di lavoro in Settings → Experimental. Altrimenti ogni modifica consuma la memoria permanente dell'unità.", more: "Come funziona",
      title: "Temperatura impostata del serbatoio", now: "L'unità scalda il serbatoio a", change: "Modifica da solo", set: "Imposta {t}", less: "1 grado in meno", more_deg: "1 grado in più",
      restore: "Torna alla curva dell'unità", advice: "Consiglio secondo il tuo uso: {t}", range: "Da {low} a {high}.",
      by: { curve: "L'unità la calcola con la propria curva: {warm} con tempo mite, {cold} con il freddo.", curve_plain: "L'unità la calcola con la propria curva.",
        set: "Questa temperatura è stata impostata a mano.", smart: "L'acqua calda intelligente ha impostato questa temperatura per ora. Ripristina da sola la tua impostazione." },
      saved: "La tua temperatura sostituisce la curva dell'unità finché non torni indietro. L'unità la ricorda, anche dopo un blackout.", held: "La tua temperatura sostituisce la curva dell'unità finché non torni indietro. Non viene scritta nella memoria permanente dell'unità. Se ESPAltherma la termina prima, DCM la imposta di nuovo: vedi Release a held target after nella sua pagina web, in Settings → Experimental. Imposta 0 (mai) per mantenere la tua temperatura. Resta allora anche se Home Assistant si ferma.",
      smart: "L'acqua calda intelligente sceglie l'ora migliore e mantiene questa temperatura. Può anche alzarla per poco, se nelle sue impostazioni scegli un ciclo extra e attivi la sola memoria di lavoro in ESPAltherma.",
      why: { not_linked: "DCM ha trovato un controllore che può impostare la temperatura, ma non è provato che appartenga a questa pompa di calore. Collegalo a questa pompa nella scheda Controllo.", no_control: "La temperatura si può cambiare solo sulla pompa di calore. DCM non ha trovato un controllore che possa impostarla.", restoring: "L'unità sta riprendendo la propria curva. Un momento.", smart: "Per cambiarla da solo, metti prima in pausa l'acqua calda intelligente nella scheda Controllo." },
      busy: "Invio…", wait: "Inviato. In attesa della conferma dell'unità.", done: "Confermato dall'unità.", late: "L'unità non l'ha ancora confermato. Controlla la temperatura sulla pompa di calore.", released: "L'unità ha confermato {t} alle {from} ed è tornata alla propria curva alle {to}. Non l'hai fatto tu? ESPAltherma può terminare una temperatura dopo un certo tempo. Si cambia nella pagina web di ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Non è certo che sia stato inviato. Controlla la temperatura sulla pompa di calore.", changed: "Non è stato inviato nulla: nel frattempo qualcosa è cambiato. Controlla e riprova.", denied: "Non puoi modificarlo. Chiedi a un amministratore di Home Assistant." },
    de: { who: "Wer wählt die Temperatur?", mine: "Selbst wählen", auto: "Automatisch", follows: "DCM folgt Ihrem Verbrauch: eine Temperatur pro Lauf.", own: "Nächster Lauf, {day}: {t}, Ihre eigene Einstellung. DCM hat für diesen Lauf noch keine gelernte Temperatur.", short: "Nächster Lauf, {day}: {t}, so warm, wie die Wärmepumpe allein schafft. Sie verbrauchen meistens mehr Warmwasser, als ein Speicher fasst.", sun: "Sonne übrig: DCM heizt den nächsten Lauf {k} wärmer.", days: "Speichertemperatur pro Lauf", own_days: "{d}: Ihre eigene Einstellung. DCM hat für diesen Lauf keine gelernte Temperatur.", days_say: "Aus Ihrem Verbrauch gelernt. Sie kann höher oder niedriger sein als die von Ihnen gewählte Temperatur. Bei Automatisch stellt DCM sie in der Stunde vor dem Lauf ein, nie unter 45 °C. Rund um eine Desinfektion ändert sich nichts.", learning: "DCM lernt noch, was Sie pro Lauf verbrauchen. Bis dahin bleibt Ihre eigene Temperatur.", ended: "Eine andere Temperatur wurde eingestellt. Deshalb folgt DCM Ihrem Verbrauch nicht mehr.", memory: "Automatisch braucht eine Einstellung in ESPAltherma: Schalten Sie unter Settings → Experimental nur den Arbeitsspeicher ein. Sonst nutzt jede Änderung den festen Speicher des Geräts ab.", more: "So funktioniert es",
      title: "Solltemperatur des Speichers", now: "Das Gerät heizt den Speicher auf", change: "Selbst ändern", set: "{t} einstellen", less: "1 Grad niedriger", more_deg: "1 Grad höher",
      restore: "Zurück zur Kurve des Geräts", advice: "Rat nach Ihrem Verbrauch: {t}", range: "Von {low} bis {high}.",
      by: { curve: "Das Gerät berechnet sie mit der eigenen Kurve: {warm} bei mildem Wetter, {cold} bei Kälte.", curve_plain: "Das Gerät berechnet sie mit der eigenen Kurve.",
        set: "Diese Temperatur wurde von Hand eingestellt.", smart: "Intelligentes Warmwasser hat diese Temperatur vorübergehend eingestellt. Es stellt Ihre Einstellung selbst wieder her." },
      saved: "Ihre Temperatur ersetzt die Kurve des Geräts, bis Sie zurückkehren. Das Gerät merkt sie sich, auch nach einem Stromausfall.", held: "Ihre Temperatur ersetzt die Kurve des Geräts, bis Sie zurückkehren. Sie wird nicht im festen Speicher des Geräts abgelegt. Beendet ESPAltherma sie früher, stellt DCM sie wieder ein: siehe Release a held target after auf der Webseite von ESPAltherma, unter Settings → Experimental. Stellen Sie dort 0 (nie) ein, damit Ihre Temperatur bleibt. Sie bleibt dann auch, wenn Home Assistant stoppt.",
      smart: "Intelligentes Warmwasser wählt die beste Zeit und behält diese Temperatur bei. Es kann sie auch kurz erhöhen, wenn Sie in seinen Einstellungen einen zusätzlichen Lauf wählen und in ESPAltherma nur den Arbeitsspeicher nutzen.",
      why: { not_linked: "DCM hat einen Regler gefunden, der die Temperatur einstellen kann, aber es ist nicht belegt, dass er zu dieser Wärmepumpe gehört. Verknüpfen Sie ihn im Tab Steuerung.", no_control: "Die Temperatur lässt sich nur an der Wärmepumpe selbst ändern. DCM hat hier keinen Regler gefunden, der sie einstellen darf.", restoring: "Das Gerät erhält seine eigene Kurve zurück. Einen Moment.", smart: "Um sie selbst zu ändern, pausieren Sie zuerst Intelligentes Warmwasser im Tab Steuerung." },
      busy: "Wird gesendet…", wait: "Gesendet. Warten auf die Bestätigung des Geräts.", done: "Vom Gerät bestätigt.", late: "Das Gerät hat es noch nicht bestätigt. Prüfen Sie die Temperatur an der Wärmepumpe.", released: "Das Gerät hat {t} um {from} bestätigt und ist um {to} zu seiner eigenen Kurve zurückgekehrt. Waren Sie das nicht? ESPAltherma kann eine Temperatur nach einiger Zeit beenden. Das ändern Sie auf der Webseite von ESPAltherma: Settings → Experimental → Release a held target after.", failed: "Es ist nicht sicher, dass dies gesendet wurde. Prüfen Sie die Temperatur an der Wärmepumpe.", changed: "Es wurde nichts gesendet: Inzwischen hat sich etwas geändert. Schauen Sie erneut und versuchen Sie es noch einmal.", denied: "Sie dürfen dies nicht ändern. Fragen Sie einen Administrator von Home Assistant." },
  };

  // This indicator explains the backend's permission gate; it never infers authority from a requested mode.
  const SOLAR = {
    en: { title: "Solar boost · hot water", manual: "Tank target is manual.", blocked: "Tank control unavailable.", not_automatic: "Solar boost is not actively Automatic.", paused: "Solar boost is paused or stopping.", waiting: "Not possible now: DCM cannot set the tank temperature yet.", ready: "Available when spare solar power is forecast.", rule: "Extra heat only when both the tank target and Solar boost are Automatic." },
    nl: { title: "Zonneboost · warm water", manual: "Je kiest de tanktemperatuur zelf.", blocked: "Tankregeling niet beschikbaar.", not_automatic: "Zonneboost staat niet effectief op Automatisch.", paused: "Zonneboost is gepauzeerd of stopt.", waiting: "Nu niet mogelijk: DCM kan de tanktemperatuur nog niet instellen.", ready: "Beschikbaar bij voorspelde overtollige zonne-energie.", rule: "Extra warmte alleen als de tanktemperatuur én Zonneboost op Automatisch staan." },
    fr: { title: "Boost solaire · eau chaude", manual: "La température du ballon est manuelle.", blocked: "Commande du ballon indisponible.", not_automatic: "Le boost solaire n’est pas effectivement automatique.", paused: "Le boost solaire est en pause ou s’arrête.", waiting: "Impossible pour l'instant : DCM ne peut pas encore régler la température du ballon.", ready: "Disponible si un surplus solaire est prévu.", rule: "Chauffe supplémentaire uniquement si la température du ballon et le boost solaire sont automatiques." },
    it: { title: "Boost solare · acqua calda", manual: "La temperatura del serbatoio è manuale.", blocked: "Controllo del serbatoio non disponibile.", not_automatic: "Il boost solare non è effettivamente automatico.", paused: "Il boost solare è in pausa o in arresto.", waiting: "Ora non possibile: DCM non può ancora impostare la temperatura del serbatoio.", ready: "Disponibile quando è previsto un surplus solare.", rule: "Calore extra solo se temperatura del serbatoio e boost solare sono automatici." },
    de: { title: "Solar-Boost · Warmwasser", manual: "Die Speichertemperatur wird manuell gewählt.", blocked: "Speicherregelung nicht verfügbar.", not_automatic: "Der Solar-Boost ist nicht effektiv automatisch.", paused: "Solar-Boost ist pausiert oder wird gestoppt.", waiting: "Derzeit nicht möglich: DCM kann die Speichertemperatur noch nicht einstellen.", ready: "Bei erwartetem Solarüberschuss verfügbar.", rule: "Zusätzliche Wärme nur, wenn Speichertemperatur und Solar-Boost auf Automatisch stehen." },
    pl: { title: "Dodatkowe grzanie solarne · ciepła woda", manual: "Temperatura zasobnika jest ustawiana ręcznie.", blocked: "Sterowanie zasobnikiem niedostępne.", not_automatic: "Grzanie solarne nie działa w trybie automatycznym.", paused: "Grzanie solarne jest wstrzymane lub zatrzymywane.", waiting: "Teraz niemożliwe: DCM nie może jeszcze ustawić temperatury zasobnika.", ready: "Dostępne przy prognozowanej nadwyżce energii słonecznej.", rule: "Dodatkowe grzanie tylko wtedy, gdy temperatura zasobnika i grzanie solarne są automatyczne." },
  };

  const TEMPORARY = {
    en: { description: "Automatic is temporary during a planned run. DCM returns the original setting when safe.", waiting: "Planned temperature is not held. DCM waits for a safe opportunity.", reverted: "Planned temperature is not held. DCM waits for a safe opportunity.", returning: "Returning your original setting…", uncertain: "The original target or ownership is unverified. Automatic writes are suspended.", held: "Temporary target confirmed." },
    nl: { description: "Automatisch is tijdelijk tijdens een geplande beurt. DCM zet de oorspronkelijke instelling veilig terug.", waiting: "De geplande temperatuur wordt niet aangehouden. DCM wacht op een veilig moment.", reverted: "De geplande temperatuur wordt niet aangehouden. DCM wacht op een veilig moment.", returning: "Oorspronkelijke instelling terugzetten…", uncertain: "Oorspronkelijke instelling of bevoegdheid is niet bevestigd. Automatische opdrachten zijn gepauzeerd.", held: "Tijdelijke doeltemperatuur bevestigd." },
    fr: { description: "Le mode automatique est temporaire pendant une chauffe prévue. DCM rétablit le réglage initial en sécurité.", waiting: "La consigne prévue n’est pas maintenue. DCM attend un moment sûr.", reverted: "La consigne prévue n’est pas maintenue. DCM attend un moment sûr.", returning: "Rétablissement du réglage initial…", uncertain: "Le réglage initial ou la commande n’est pas vérifié. Les commandes automatiques sont suspendues.", held: "Consigne temporaire confirmée." },
    it: { description: "La modalità automatica è temporanea durante il ciclo programmato. DCM ripristina l’impostazione iniziale quando è sicuro.", waiting: "La temperatura prevista non è mantenuta. DCM attende un momento sicuro.", reverted: "La temperatura prevista non è mantenuta. DCM attende un momento sicuro.", returning: "Ripristino dell’impostazione iniziale…", uncertain: "L’impostazione iniziale o l’autorizzazione non è verificata. I comandi automatici sono sospesi.", held: "Temperatura temporanea confermata." },
    de: { description: "Automatisch gilt vorübergehend für einen geplanten Lauf. DCM stellt die ursprüngliche Einstellung sicher wieder her.", waiting: "Die geplante Temperatur wird nicht gehalten. DCM wartet auf einen sicheren Zeitpunkt.", reverted: "Die geplante Temperatur wird nicht gehalten. DCM wartet auf einen sicheren Zeitpunkt.", returning: "Ursprüngliche Einstellung wird wiederhergestellt…", uncertain: "Die ursprüngliche Einstellung oder Berechtigung ist nicht bestätigt. Automatische Befehle sind angehalten.", held: "Vorübergehendes Ziel bestätigt." },
    pl: { description: "Tryb automatyczny jest tymczasowy podczas zaplanowanego cyklu. DCM bezpiecznie przywraca pierwotne ustawienie.", waiting: "Zaplanowana temperatura nie jest utrzymywana. DCM czeka na bezpieczny moment.", reverted: "Zaplanowana temperatura nie jest utrzymywana. DCM czeka na bezpieczny moment.", returning: "Przywracanie pierwotnego ustawienia…", uncertain: "Pierwotne ustawienie lub uprawnienie nie jest potwierdzone. Polecenia automatyczne są wstrzymane.", held: "Potwierdzono tymczasową temperaturę." },
  };

  /* #2043: how much reserve, under Automatic. Each: name, line under the buttons, what the popup adds. */
  const PROFILES = {
    en: { ask: "How much reserve?", saver: ["Saver", "As little electricity as possible. Hot water can run out on a busy day.", "Normally not above 50 °C. While DCM learns: 47 °C."], optimal: ["Optimal", "What you need, with some reserve.", "While DCM learns: 50 °C."], plenty: ["Plenty", "Extra reserve, for example for guests. Uses more electricity.", "While DCM learns: 55 °C, if the heat pump reaches that by itself."],
      sun: "With Solar boost, spare sun may heat the tank further.", close: "Close", begin: "Next run, {day}: {t}, the start temperature of your profile. DCM has no learned temperature for this run.", begin_days: "{d}: the start temperature of your profile. DCM has no learned temperature for this run.", learning: "DCM is still learning what you use per run. Until then it uses the start temperature of your profile." },
    nl: { ask: "Hoeveel reserve?", saver: ["Zuinig", "Zo weinig mogelijk stroom. Op een drukke dag kan het warme water opraken.", "Normaal niet boven 50 °C. Zolang DCM leert: 47 °C."], optimal: ["Optimaal", "Wat je nodig hebt, met wat reserve.", "Zolang DCM leert: 50 °C."], plenty: ["Ruim", "Extra reserve, bijvoorbeeld voor gasten. Verbruikt meer stroom.", "Zolang DCM leert: 55 °C, als de warmtepomp dat zelf haalt."],
      sun: "Met Zonneboost mag zon die over is de tank verder opwarmen.", close: "Sluiten", begin: "Volgende beurt, {day}: {t}, de starttemperatuur van je profiel. DCM heeft voor deze beurt nog geen geleerde temperatuur.", begin_days: "{d}: de starttemperatuur van je profiel. DCM heeft voor deze beurt geen geleerde temperatuur.", learning: "DCM leert nog hoeveel je per beurt gebruikt. Tot dan geldt de starttemperatuur van je profiel." },
    fr: { ask: "Quelle réserve ?", saver: ["Économe", "Le moins d'électricité possible. L'eau chaude peut manquer un jour chargé.", "Normalement pas au-dessus de 50 °C. Pendant l'apprentissage : 47 °C."], optimal: ["Optimal", "Ce qu'il vous faut, avec un peu de réserve.", "Pendant l'apprentissage : 50 °C."], plenty: ["Large", "Réserve supplémentaire, par exemple pour des invités. Consomme plus d'électricité.", "Pendant l'apprentissage : 55 °C, si la pompe à chaleur y arrive seule."],
      sun: "Avec le boost solaire, un surplus de soleil peut chauffer davantage le ballon.", close: "Fermer", begin: "Prochaine chauffe, {day} : {t}, la température de départ de votre profil. DCM n'a pas de température apprise pour cette chauffe.", begin_days: "{d} : la température de départ de votre profil. DCM n'a pas de température apprise pour cette chauffe.", learning: "DCM apprend encore votre usage par chauffe. En attendant, la température de départ de votre profil s'applique." },
    it: { ask: "Quanta riserva?", saver: ["Risparmio", "Meno elettricità possibile. In un giorno intenso l'acqua calda può finire.", "Di norma non sopra 50 °C. Mentre DCM impara: 47 °C."], optimal: ["Ottimale", "Quello che ti serve, con un po' di riserva.", "Mentre DCM impara: 50 °C."], plenty: ["Ampio", "Riserva extra, per esempio per gli ospiti. Consuma più elettricità.", "Mentre DCM impara: 55 °C, se la pompa di calore ci arriva da sola."],
      sun: "Con il boost solare, il sole in eccesso può scaldare ancora il serbatoio.", close: "Chiudi", begin: "Prossimo ciclo, {day}: {t}, la temperatura iniziale del tuo profilo. DCM non ha una temperatura appresa per questo ciclo.", begin_days: "{d}: la temperatura iniziale del tuo profilo. DCM non ha una temperatura appresa per questo ciclo.", learning: "DCM sta ancora imparando il tuo uso per ciclo. Fino ad allora vale la temperatura iniziale del tuo profilo." },
    de: { ask: "Wie viel Reserve?", saver: ["Sparsam", "So wenig Strom wie möglich. An einem Tag mit viel Verbrauch kann das Warmwasser ausgehen.", "Normalerweise nicht über 50 °C. Solange DCM lernt: 47 °C."], optimal: ["Optimal", "Was Sie brauchen, mit etwas Reserve.", "Solange DCM lernt: 50 °C."], plenty: ["Reichlich", "Zusätzliche Reserve, zum Beispiel für Gäste. Verbraucht mehr Strom.", "Solange DCM lernt: 55 °C, wenn die Wärmepumpe das allein schafft."],
      sun: "Mit Solar-Boost darf überschüssige Sonne den Speicher weiter aufheizen.", close: "Schließen", begin: "Nächster Lauf, {day}: {t}, die Starttemperatur Ihres Profils. DCM hat für diesen Lauf noch keine gelernte Temperatur.", begin_days: "{d}: die Starttemperatur Ihres Profils. DCM hat für diesen Lauf keine gelernte Temperatur.", learning: "DCM lernt noch, was Sie pro Lauf verbrauchen. Bis dahin gilt die Starttemperatur Ihres Profils." },
    pl: { ask: "Jaki zapas?", saver: ["Oszczędny", "Jak najmniej prądu. W intensywny dzień może zabraknąć ciepłej wody.", "Zwykle nie powyżej 50 °C. Gdy DCM się uczy: 47 °C."], optimal: ["Optymalny", "Tyle, ile potrzebujesz, z niewielkim zapasem.", "Gdy DCM się uczy: 50 °C."], plenty: ["Duży zapas", "Dodatkowy zapas, na przykład dla gości. Zużywa więcej prądu.", "Gdy DCM się uczy: 55 °C, jeśli pompa ciepła osiąga to sama."],
      sun: "Przy dodatkowym grzaniu solarnym nadwyżka słońca może mocniej nagrzać zasobnik.", close: "Zamknij", begin: "Następny cykl, {day}: {t}, temperatura początkowa Twojego profilu. DCM nie ma wyuczonej temperatury dla tego cyklu.", begin_days: "{d}: temperatura początkowa Twojego profilu. DCM nie ma wyuczonej temperatury dla tego cyklu.", learning: "DCM jeszcze uczy się zużycia na cykl. Do tego czasu obowiązuje temperatura początkowa Twojego profilu." },
  };
  const profileOf = (act) => (act.startsWith("profile-") ? act.slice(8) : null);

  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const facts = (m) => m.hw?.attributes?.tank_target || null;
  const scope = (m) => {
    const d = facts(m);
    return JSON.stringify([m.hwEntry, m.hass?.user?.id, m.hass?.user?.is_admin, d?.entity, d?.route]);
  };
  const canEdit = (m) => !!m.hwEntry && m.hass?.connected !== false && !!m.hass?.user && m.hw?.state !== "unavailable";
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

  function render(m) {
    const d = facts(m), R = PROFILES[m.lang] || PROFILES.en, words = WORDS[m.lang] || WORDS.en, chosen = d?.follow?.profile;
    const L = chosen ? { ...words, own: R.begin, own_days: R.begin_days, learning: R.learning } : words, E = P.model.esc, fill = P.model.fill, ui = local(m, m.tankTarget);
    if (!d || (num(d.target_c) === null && !d.entity)) return "";
    const t = (v) => deg(v, m.lang), curve = Array.isArray(d.curve) && d.curve.every((v) => num(v) !== null) ? d.curve : null;
    const by = d.by === "curve" ? (curve ? fill(L.by.curve, { warm: t(curve[0]), cold: t(curve[1]) }) : L.by.curve_plain) : L.by[d.by];
    const K = P.look, f = d.follow || {}, off = ui?.busy ? " disabled" : "", edit = canEdit(m), free = !d.reason && !!d.entity;
    const button = (act, label, extra = "", cls = "") => `<button type="button" class="btn${cls}" data-hw-target="${act}" data-entry="${E(m.hwEntry || "")}"${extra}${off}>${E(label)}</button>`;
    const pick = (act, text, on, no) => [`data-hw-target="${act}" data-entry="${E(m.hwEntry || "")}"${on ? "" : off}`, text, on, no];
    const choice = edit && d.follow && (free || f.on) ? `<div class="hw-goal-who">${K.seg(L.who, [pick("mine", L.mine, !f.on), pick("auto", L.auto, f.on, f.blocked === "memory" ? L.memory : "")])}</div>`
      + (f.on ? `<div class="hw-goal-who">${K.seg(R.ask, ["saver", "optimal", "plenty"].map((id) => pick("profile-" + id, R[id][0], id === (chosen || "optimal"))))}</div><p class="muted">${E(R[chosen || "optimal"][1])}</p>` : "") : "";
    const state = progress(d, ui), r = d.request || {}, hour = (ts) => (num(ts) === null || !m.hhmm ? "—" : m.hhmm(ts));
    const said = { t: num(r.value) === null ? "—" : t(r.value), from: hour(r.confirmed), to: hour(r.released) };
    const status = state ? `<p class="hw-goal-status is-${state}" role="status">${E(fill(L[state], said))}</p>` : "";
    const T = TEMPORARY[m.lang] || TEMPORARY.en;
    const temporary = d.route === "espaltherma" && T[f.temporary] ? `<p class="hw-goal-status" role="status" data-temporary="${E(f.temporary)}">${E(T[f.temporary])}</p>` : "";
    const n = f.on && !f.blocked && (f.next?.learned === false || f.next?.short) && (!(num(f.next.sun_k) > 0) || f.solar_status === "ready") ? fill(f.next.short ? L.short : L.own, { day: weekday(m, f.next.ts, "long") + " " + hour(f.next.ts), t: t(f.next.c) }).replace(m.waterComfort?.eco ? /^[^,]+, (.)/ : /^$/, (_, a) => a.toUpperCase()) : "";      // an Eco run comes first: this is not the next one
    const S = SOLAR[m.lang] || SOLAR.en;
    const solar = !f.on ? "manual" : f.blocked ? "blocked" : ["ready", "paused", "waiting", "not_automatic"].includes(f.solar_status) ? f.solar_status : "not_automatic";
    const solarLine = solar === "ready" && num(f.next?.sun_k) > 0 ? fill(L.sun, { k: t(f.next.sun_k) }) : S[solar];
    const solarCard = d.follow ? `<div class="hw-goal-solar${solar === "ready" ? " is-ready" : ""}" data-solar-status="${solar}">${K.icon("sun", "currentColor", 21)}<div><strong>${E(S.title)}</strong><span>${E(solarLine)}</span><small>${E(S.rule)}</small></div></div>` : "";
    let html = `<h3 class="dp-h">${E(L.title)}</h3><section class="hw-goal" aria-label="${E(L.title)}">`
      + K.row("drop", K.C.water, "", num(d.target_c) === null ? "—" : t(d.target_c), f.on ? (d.route === "espaltherma" ? T.description : L.follows) : by || L.now) + choice + temporary
      + (n ? `<p class="hw-goal-next">${E(n)}</p>` : "")
      + solarCard + (!f.on && f.ended ? `<p class="muted">${E(L.ended)}</p>` : "")
      + (f.blocked === "memory" ? `<p class="muted">${E(L.memory)}</p>` : "");
    if (!free) return html + `<p class="muted">${E(L.why[d.reason] || L.why.no_control)}</p>${status}</section>`;
    html += status;
    if (edit && !f.on) {
      const value = draft(d, ui), advice = num(m.hw.attributes.setpoint_advice?.advice?.setpoint_c);
      html += `<div class="hw-goal-pick" role="group" aria-label="${E(L.change)}">`
        + `<button type="button" class="btn" data-hw-target="less" aria-label="${E(L.less)}"${value <= d.min ? " disabled" : off}>−</button>`
        + `<output aria-live="polite">${E(t(value))}</output>`
        + `<button type="button" class="btn" data-hw-target="more" aria-label="${E(L.more_deg)}"${value >= d.max ? " disabled" : off}>+</button>`
        + button("set", fill(L.set, { t: t(value) }), d.by === "set" && num(d.target_c) !== null && Math.abs(value - d.target_c) < 0.6 ? " disabled" : "", " pri") + `</div>`
        + (advice !== null && advice >= d.min && advice <= d.max && advice !== value ? button("advice", fill(L.advice, { t: t(advice) }), ` data-value="${advice}"`) : "")
        + (d.restore ? button("restore", L.restore) : "");
    }
    return html + bars(m, f, L) + "</section>" + K.fold(m, "goal", L.more, "", `<p>${E(fill(L.range, { low: t(d.min), high: t(d.max) }))}${d.route === "espaltherma" ? " " + E(d.saved === false ? L.held : L.saved) : ""}</p><p>${E(L.smart)}</p>`);
  }

  const weekday = (m, ts, style) => new Intl.DateTimeFormat(m.lang, { weekday: style, ...(m.hass?.config?.time_zone ? { timeZone: m.hass.config.time_zone } : {}) }).format(ts * 1000).replace(".", "");

  /* One bar per hot-water run of the coming week: how hot the tank has to be for what is used until the next run. */
  function bars(m, f, L) {
    const runs = (f.runs || []).filter((x) => num(x.c) !== null && num(x.ts) !== null).slice(0, 8), E = P.model.esc;
    if (!runs.length) return f.on ? `<p class="muted">${E(L.learning)}</p>` : "";
    const first = f.next ? runs.findIndex((x) => Math.abs(x.ts - f.next.ts) < 43200) : -1;
    if (f.on && !f.blocked && first >= 0 && (!(num(f.next.sun_k) > 0) || f.solar_status === "ready")) runs[first] = { ...runs[first], c: f.next.c };        // do not display an older uplift without current authority
    const own = [...new Set(runs.filter((x) => x.own).map((x) => weekday(m, x.ts, "long")))], cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
    return `<h4 class="hw-goal-sub">${E(L.days)}</h4><ol class="hw-goal-days">${runs.map((x, i) => `<li class="${i === first ? "is-next" : ""}${x.own ? " is-own" : ""}" aria-label="${E(weekday(m, x.ts, "long") + " " + deg(x.c, m.lang))}">`
      + `<b>${E(P.model.fmt(x.c, 0, m.lang))}°</b><i style="height:${Math.round(Math.max(6, Math.min(48, (x.c - 40) * 2.4)))}px"></i><small>${E(weekday(m, x.ts, "short"))}</small></li>`).join("")}</ol>`
      + (own.length ? `<p class="muted">${E(cap(P.model.fill(L.own_days, { d: new Intl.ListFormat(m.lang).format(own) })))}</p>` : "") + `<p class="muted">${E(L.days_say)}</p>`;
  }

  /* The short line inside the tank panel. */
  function line(m) {
    const d = facts(m), L = WORDS[m.lang] || WORDS.en;
    return d && num(d.target_c) !== null ? `<div class="hw-goal-line">${P.model.esc(L.title)} · <b>${P.model.esc(deg(d.target_c, m.lang))}</b></div>` : "";
  }

  /* The explanation after a choice. Outside #root: a redraw leaves it and its nine seconds alone. */
  const SHOW_MS = 9000;
  function hush(card) { clearTimeout(card._hwPop?.timer); card._hwPop?.box.remove(); card._hwPop = null; }
  function explain(card, id) {
    hush(card);
    const R = PROFILES[card._m?.lang] || PROFILES.en, E = P.model.esc, [name, say, more] = R[id], box = document.createElement("div");
    const pop = card._hwPop = { box, left: SHOW_MS, since: 0, timer: 0 };
    const go = () => { clearTimeout(pop.timer); pop.since = Date.now(); pop.timer = setTimeout(() => { if (card._hwPop === pop) hush(card); }, pop.left); };
    const wait = () => { clearTimeout(pop.timer); if (pop.since) pop.left = Math.max(1000, pop.left - (Date.now() - pop.since)); pop.since = 0; };
    const resume = () => { if (card._hwPop === pop && !box.matches(":hover") && !box.matches(":focus-within")) go(); };
    box.className = "hw-pop"; box.setAttribute("role", "status");
    card.shadowRoot.appendChild(box);
    box.innerHTML = `<div><strong>${E(name)}</strong><span>${E(say)}</span><span>${E(more)}</span><span>${E(R.sun)}</span></div><button type="button" aria-label="${E(R.close)}">×</button>`;
    box.querySelector("button").addEventListener("click", () => hush(card));
    for (const on of ["pointerenter", "focusin"]) box.addEventListener(on, wait);
    for (const off of ["pointerleave", "focusout"]) box.addEventListener(off, () => setTimeout(resume));
    go();
  }

  function click(card, el) {
    const act = el.getAttribute("data-hw-target");
    if (!act) return false;
    const m = card._m, d = m && facts(m), ui = m && local(m, card._ui.tankTarget);
    const profile = profileOf(act), follow = act === "auto" || act === "mine" || !!profile;
    if (el.disabled || !d || (act !== "mine" && (d.reason || !d.entity)) || ui?.busy || !canEdit(m) || (profile ? !d.follow?.on || profile === d.follow.profile : follow && (act === "auto") === !!d.follow?.on)) return true;
    const key = scope(m), value = draft(d, ui);
    const current = () => card.isConnected && card._m && scope(card._m) === key && canEdit(card._m)
      && card._hass?.connected !== false && !!card._hass?.user && card._hass.user.id === m.hass?.user?.id
      && card._hass.user.is_admin === m.hass?.user?.is_admin;
    const keep = (patch) => { const next = { scope: key, entity: d.entity, value, ...patch }; card._ui.tankTarget = next; card._draw(true); return next; };
    if (act === "less" || act === "more") keep({ value: Math.min(d.max, Math.max(d.min, value + (act === "more" ? d.step : -d.step))) });
    else if (act === "advice") keep({ value: Number(el.getAttribute("data-value")) });
    else if (act === "set" || act === "restore" || follow) {
      /* What the user saw goes along: DCM refuses when another control, owner or way back applies by now. */
      const after = num(d.request?.at) ?? 0, seen = { type: COMMAND, entry_id: el.getAttribute("data-entry"), route: d.route, entity: d.entity, by: d.by };
      if (seen.entry_id !== m.hwEntry || (act === "restore" && !d.restore)) return true;
      const pending = keep({ busy: true });
      const matching = () => current() && card._ui.tankTarget === pending;
      Promise.resolve().then(async () => {
        if (!matching()) return;
        const live = facts(card._m);
        if (!follow && (live.reason || live.by !== d.by || (act === "restore" && live.restore !== d.restore))) {
          keep({ after, error: "changed" }); return;
        }
        const r = await card._hass.callWS(follow ? { type: FOLLOW, entry_id: seen.entry_id, on: act !== "mine", ...(profile ? { profile } : {}) } : { ...seen, ...(act === "restore" ? { restore: d.restore } : { value }) });
        if (profile && matching()) explain(card, profile);
        if (matching()) keep({ sent: num(r?.at) ?? 0 });
      }).catch((e) => { if (matching()) keep({ after, error: { changed: "changed", unauthorized: "denied" }[e?.code] || "failed" }); })
        .finally(() => { if (card._ui.tankTarget === pending) { card._ui.tankTarget = null; card._draw(true); } });
    }
    return true;
  }

  const style = `
    .hw-goal{min-width:0}.hw-goal p{margin:0 0 8px;color:var(--dp-body)}#root .hw-goal .muted{font-size:13px;color:var(--dp-mut)}.hw-goal .dp-row{border-top:0}
    .hw-goal .dp-row b{font-size:20px;line-height:1.3;font-variant-numeric:tabular-nums}
    .hw-goal-who{margin:4px 0 12px}#root .hw-goal .hw-goal-next{color:var(--dp-ink);font-weight:600}
    .hw-pop{position:fixed;z-index:9;left:50%;bottom:16px;transform:translateX(-50%);box-sizing:border-box;width:min(420px,calc(100vw - 24px));display:flex;gap:10px;align-items:flex-start;
      padding:14px 8px 14px 16px;border-radius:14px;background:#14324f;color:#fff;box-shadow:0 6px 24px rgba(0,0,0,.35);font-size:14px;line-height:1.4}
    .hw-pop div{flex:1;min-width:0;display:grid;gap:4px;overflow-wrap:anywhere}.hw-pop strong{font-size:16px}
    .hw-pop button{flex:0 0 44px;height:44px;margin:-8px 0 0;border:0;border-radius:10px;background:none;color:inherit;font-size:22px;cursor:pointer}.hw-pop button:focus-visible{outline:2px solid #fff}
    .hw-goal-solar{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;margin:6px 0 12px;border:1px solid var(--dp-line);border-radius:12px;background:var(--dp-soft);min-width:0}
    .hw-goal-solar.is-ready{background:color-mix(in srgb,#f7cf73 15%,var(--dp-soft));border-color:color-mix(in srgb,#d9a746 45%,var(--dp-line))}
    .hw-goal-solar svg{flex:0 0 21px;margin-top:2px;color:var(--dp-mut)}.hw-goal-solar.is-ready svg{color:#a86f00}
    :host(.dp-dark) .hw-goal-solar.is-ready svg{color:#f7cf73}.hw-goal-solar div{min-width:0;display:grid;gap:3px;overflow-wrap:anywhere}
    .hw-goal-solar strong{color:var(--dp-ink);font-size:13px;font-weight:650}.hw-goal-solar span{color:var(--dp-body);font-size:13px}.hw-goal-solar small{color:var(--dp-mut);font-size:12px;line-height:1.35}
    #root .hw-goal-pick{display:flex;flex-wrap:wrap;align-items:center;gap:14px;margin:0 0 10px}#root .hw-goal-pick .btn{margin:0}
    #root .hw-goal-pick .btn:is([data-hw-target=less],[data-hw-target=more]){width:44px;padding:0;font-size:20px}
    .hw-goal-pick output{text-align:center;font-size:24px;font-weight:700;font-variant-numeric:tabular-nums}
    #root .hw-goal-sub{margin:8px 0 6px;font-size:14px;font-weight:600;text-transform:none;letter-spacing:0;color:var(--dp-ink)}
    .hw-goal-days{display:flex;gap:6px;max-width:420px;margin:0 0 8px;padding:12px 10px 8px;list-style:none;background:var(--dp-soft);border-radius:12px}
    .hw-goal-days li{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;gap:4px}
    .hw-goal-days b{font-size:13px;font-weight:600;font-variant-numeric:tabular-nums}.hw-goal-days small{color:var(--dp-mut)}
    .hw-goal-days i{display:block;width:100%;max-width:26px;border-radius:5px;background:#9dc8f7}
    .hw-goal-days .is-own i{box-sizing:border-box;border:2px dashed #257de0;background:transparent}
    .hw-goal-days .is-next:not(.is-own) i{background:#257de0}.hw-goal-days .is-next :is(b,small){font-weight:700;color:var(--dp-ink)}
    #root .hw-goal-status{font-weight:700}#root .hw-goal-status:is(.is-failed,.is-denied,.is-changed,.is-late){color:var(--error-color,#b3261e)}
    .hw-goal-status.is-released{padding-left:10px;border-left:4px solid var(--warning-color,#d98a00);font-weight:600}
    .hw-goal-line{margin:2px 0 4px;font-size:.95em}`;

  P.target = { render, line, click, hush, style, WORDS, PROFILES };
  if (window.__dcmPlannerBoot) window.__dcmPlannerBoot();
})();
