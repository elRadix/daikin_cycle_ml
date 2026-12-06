/*
 * Daikin Efficiency card — the Control tab (#574).
 *
 * Who controls the heat pump (you, a blueprint, something else), how every
 * official blueprint is doing (stabilizing / good / watch / act and why),
 * which ones are paused because another one steers the same thing, an on /
 * off switch per blueprint (daikin_cycle_ml.set_blueprint_active: turning
 * one on turns off the ones it would fight), the changes of the last 24 h
 * and the settings that suit this house. Data: the control sensor.
 * #596: the forecast trim advice (opt-in, shadow mode) with its on / off
 * button (set_card_settings). Data: the recommended_lwt_trim sensor.
 */
(function () {
  "use strict";
  const P = (window.DaikinEfficiencyCardParts = window.DaikinEfficiencyCardParts || {});
  const GUIDE = "https://github.com/elRadix/daikin_cycle_ml/blob/main/docs/BLUEPRINTS.md";
  /* #611: the official blueprints, in the order a new user should try them,
     with Home Assistant's import link (the same URLs as docs/BLUEPRINTS.md) */
  const CATALOG = [["damped_lwt_comfort_trim", "automation"], ["room_temp_climate_start_stop", "automation"],
    ["mild_weather_turnover_guard", "automation"], ["learning_phase_guard", "automation"], ["p1p2_curve_sync", "script"]];
  const BP_SRC = "https://github.com/elRadix/daikin_cycle_ml/blob/main/blueprints/";
  const MY_BLUEPRINTS = "https://my.home-assistant.io/redirect/blueprints/";
  const importUrl = (id, kind) => "https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url="
    + encodeURIComponent(`${BP_SRC}${kind}/daikin_cycle_ml/${id}.yaml`);
  /* the same table as engine/control_tracker.py (EXCLUSIVE / SINGLE); a test keeps them equal */
  const EXCLUSIVE = [["room_temp_climate_start_stop", "mild_weather_turnover_guard"],
    ["room_temp_climate_start_stop", "damped_lwt_comfort_trim"]];
  const SINGLE = ["damped_lwt_comfort_trim", "room_temp_climate_start_stop", "mild_weather_turnover_guard"];
  const LVL = { act: "bad", watch: "watch", stabilizing: "info", good: "good", blocked: "info", off: "info", waiting: "info", idle: "info" };
  const ICON = { good: "✅", watch: "⚠️", bad: "⛔", info: "ℹ️" };
  const SUGG = ["cooldown_h", "deadband_k", "offset", "lwt", "hysteresis_k", "min_on_min", "min_off_min", "frost_guard_c", "turnover_c", "guard_hysteresis_k"];

  const T = {
    en: {
      who_title: "Who controls the heat pump",
      who: { manual: "You (manual)", blueprint: "Blueprints", external: "Another app or automation", mixed: "Blueprints + changes by hand" },
      who_a: { manual: "No blueprint changed anything in the last 7 days: settings only change when you (or the Daikin app) change them.",
        blueprint: "{n} blueprint(s) steer the heat pump. Leave the settings they control alone: change the blueprint instead.",
        external: "Settings changed without a person or a blueprint: another automation, the Daikin app or the controller itself.",
        mixed: "A blueprint steers the heat pump and a setting it controls was changed by hand in the last 24 h. Change the blueprint's settings instead." },
      overall: { none: "", good: "Working well", stabilizing: "Still stabilizing: judge it later", watch: "Keep an eye on it", act: "Needs a change" },
      vd: { off: "Off", blocked: "Paused", waiting: "Waiting for its first change", idle: "Idle", good: "Good", stabilizing: "Stabilizing", watch: "Watch", act: "Act" },
      rs: { no_reports: "No change reported for 7 days.", hunting: "The offset went up and down {n} times in 48 h: raise the cooldown or the deadband.",
        flapping: "{n} stops and starts in 24 h: raise the minimum on / off time or the hysteresis.", refused: "{n} changes refused in 24 h: check the entity and the limits.",
        no_writes_needed: "Nothing needed changing so far.", first_48h: "First 48 h after its first change: judge it from {t}.",
        settling: "Waiting for the last step to work, until {t}.", at_limit: "At its limit for over a day: the heating curve itself needs a change.",
        off_target: "The room is {e} K away from the target on average (24 h).", near_target: "The room is {e} K away from the target on average (24 h).",
        on_target: "The room stays within {e} K of the target (24 h).", few_room_samples: "Too few room readings yet to judge the comfort.", working: "Working." },
      why: { exclusive: "Paused: {by} has control (they steer the same thing).", deferred: "Waits while {by} holds the heat pump back.", off: "Turned off." },
      paused_by: "Paused by {by} during the learning phase.",
      names: { damped_lwt_comfort_trim: "Comfort trim (water offset)", room_temp_climate_start_stop: "Room start / stop", mild_weather_turnover_guard: "Mild-weather guard",
        learning_phase_guard: "Learning-phase guard", p1p2_curve_sync: "Heating-curve sync (P1/P2)" },
      sec_bp: "Blueprints", sec_changes: "Changes in the last 24 h", sec_sugg: "Settings that suit your house",
      on: "Turn on", off: "Turn off", take: "Give it control", script: "Script: runs when you start it.",
      ask: "Turning on {name} turns off {list}: they steer the same thing.", confirm: "Turn on, turn the others off", cancel: "Cancel",
      busy: "Working…", failed: "Not changed: {msg}", last: "Last: {kind} {chg} at {t}",
      kinds: { step: "step", stop: "stop", start: "start", hold: "hold", release: "release", pause: "pause", resume: "resume", sync: "sync",
        refresh: "refresh", refused: "refused", notify: "message" },
      by: { user: "by hand", external: "outside Home Assistant or by another automation" },
      none_bp: "No automation uses a Daikin Cycle ML blueprint yet. Blueprints can trim the water temperature, stop the heating when the room is warm or keep the unit quiet in mild weather.",
      add: { title: "Add a blueprint", more: "More blueprints",
        intro: "New here? Blueprints are ready-made automations for your heat pump. Daikin Cycle ML watches them and shows on this tab how each one does. Start with one:",
        btn: "Add to Home Assistant", inuse: "In use", rec: "Start here", open: "Open my blueprints",
        steps: "1. Tap Add to Home Assistant and confirm the import. 2. Open the blueprint (Settings → Automations & scenes → Blueprints) and tap Create automation. 3. Pick your entities and save: it shows up here.",
        what: { damped_lwt_comfort_trim: "Keeps the room on its target by moving the water temperature 1 K at a time and waiting for the floor or radiators to react. Cooler water when the room is warm (saves energy), warmer when it is cool.",
          room_temp_climate_start_stop: "Turns the heating off when the room is warm enough and on again when it cools down, with a minimum on and off time against short runs.",
          mild_weather_turnover_guard: "In mild weather, holds the heat pump back (quiet mode or off) while the room is too warm: fewer short runs in spring and autumn.",
          learning_phase_guard: "Pauses your own water-temperature automations while the heating-curve advice is still learning, so they do not disturb its measurements.",
          p1p2_curve_sync: "A script you start yourself: writes the heating curve the advice suggests into the unit (field settings 1-00 to 1-03)." },
        needs: { damped_lwt_comfort_trim: "Needs a room temperature and a water offset or setpoint (P1/P2, Onecta or ESPAltherma v2).", room_temp_climate_start_stop: "Needs a thermostat or a heating switch. Use it instead of the comfort trim, not together.", mild_weather_turnover_guard: "Needs quiet mode, a thermostat or a switch; without one it only sends a message.",
          learning_phase_guard: "Needs nothing extra: it turns your own automations off and on.", p1p2_curve_sync: "Needs P1/P2 with field settings. It writes to the unit's memory: use it rarely." } },
      guide: "Blueprint guide", nochanges: "No change by hand or from outside.",
      s: { cooldown_h: "Cooldown between steps", deadband_k: "Deadband", offset: "Offset range", lwt: "Water temperature range",
        hysteresis_k: "Room hysteresis", min_on_min: "Minimum on time", min_off_min: "Minimum off time", frost_guard_c: "Frost guard below",
        turnover_c: "Heating off above (turnover)", guard_hysteresis_k: "Guard hysteresis" },
      learned: "learned", basis: { home_profile: "From your home profile ({hs}).", default: "Defaults: set the heating system in Building → Profile for values that suit your house." },
      curve_owner: "{name} steers the water temperature: change the blueprint's settings instead of the curve by hand.",
      fc: { title: "Forecast trim advice", off: "Off. When on, Daikin Cycle ML looks ahead over the time your floor or radiators need to react (weather forecast, sun, the measured heat loss) and says which water offset the heat pump should have now: lower before a sunny or mild afternoon, higher before a cold night. It only advises: nothing changes on the heat pump.",
        turn_on: "Turn on (advice only)", turn_off: "Turn off", now: "Advice: {v} K on the water temperature from now (next {h} h)", zero: "Advice: keep the water as it is (next {h} h)",
        wait: "No advice yet: {r}", held: "Kept while {r}.", conf: "Confidence {c} %",
        shadow: "Shadow mode: nothing follows this advice yet. The comfort trim keeps its own room rule; the comparison below shows after a few weeks whether following the forecast would help.",
        follow: "Following: the comfort trim steps the way this advice points (1 K per cooldown, within its limits, never against a room that is too cold or too warm) and uses its room rule while the advice is unknown.", follow_btn: "Let the trim follow it", advise_btn: "Advice only",
        fcmp: "Last 7 days: {f} of {n} trim steps followed the advice.",
        cmp: "Last 7 days: {a} of {n} trim steps went the way the advice said, {d} the other way.", nocmp: "No trim step to compare yet (the comfort trim blueprint reports its steps).",
        admin: "Only an administrator can change this.",
        d: { sun: "Sun", cold_ahead: "Colder ahead", mild_ahead: "Milder ahead", room_error: "Room off target" },
        r: { disabled: "turned off", not_computed: "starting", heat_loss_not_learned: "the heat loss is still being measured (Building card)", no_forecast: "no hourly weather forecast (set a weather entity in Setup)",
          forecast_stale: "the weather forecast is older than 3 h", curve_learning: "the heating-curve advice is still learning", cooling: "cooling", source_stale: "the heat pump's data is not updating",
          no_room: "no room temperature", no_target: "no room target", no_lwt: "no water setpoint", no_outdoor: "no outdoor temperature", no_heat_demand: "the house needs no heating now", dhw: "hot water", defrost: "defrost" } },
    },
    nl: {
      who_title: "Wie regelt de warmtepomp",
      who: { manual: "Jij (handmatig)", blueprint: "Blueprints", external: "Een andere app of automatisering", mixed: "Blueprints + wijzigingen met de hand" },
      who_a: { manual: "Geen blueprint wijzigde iets in de laatste 7 dagen: instellingen veranderen alleen als jij (of de Daikin-app) ze wijzigt.",
        blueprint: "{n} blueprint(s) sturen de warmtepomp. Laat de instellingen die ze regelen met rust: pas de blueprint aan.",
        external: "Instellingen gewijzigd zonder persoon of blueprint: een andere automatisering, de Daikin-app of de regelaar zelf.",
        mixed: "Een blueprint stuurt de warmtepomp en een instelling die hij regelt is in de laatste 24 u met de hand gewijzigd. Pas liever de blueprint aan." },
      overall: { none: "", good: "Werkt goed", stabilizing: "Stabiliseert nog: beoordeel later", watch: "Blijf opletten", act: "Vraagt een aanpassing" },
      vd: { off: "Uit", blocked: "Gepauzeerd", waiting: "Wacht op zijn eerste wijziging", idle: "Inactief", good: "Goed", stabilizing: "Stabiliseert", watch: "Opletten", act: "Actie" },
      rs: { no_reports: "Geen wijziging gemeld in 7 dagen.", hunting: "De offset ging {n} keer op en neer in 48 u: verhoog de wachttijd of de dode band.",
        flapping: "{n} keer stoppen en starten in 24 u: verhoog de minimale aan- / uittijd of de hysterese.", refused: "{n} wijzigingen geweigerd in 24 u: controleer de entiteit en de grenzen.",
        no_writes_needed: "Er hoefde nog niets te veranderen.", first_48h: "Eerste 48 u na zijn eerste wijziging: beoordeel vanaf {t}.",
        settling: "Wacht tot de laatste stap werkt, tot {t}.", at_limit: "Al meer dan een dag op zijn grens: de stooklijn zelf moet aangepast worden.",
        off_target: "De kamer zit gemiddeld {e} K van het doel (24 u).", near_target: "De kamer zit gemiddeld {e} K van het doel (24 u).",
        on_target: "De kamer blijft binnen {e} K van het doel (24 u).", few_room_samples: "Nog te weinig kamermetingen om het comfort te beoordelen.", working: "Werkt." },
      why: { exclusive: "Gepauzeerd: {by} heeft de regeling (ze sturen hetzelfde).", deferred: "Wacht zolang {by} de warmtepomp tegenhoudt.", off: "Uitgezet." },
      paused_by: "Gepauzeerd door {by} tijdens de leerfase.",
      names: { damped_lwt_comfort_trim: "Comfortbijsturing (wateroffset)", room_temp_climate_start_stop: "Kamer start / stop", mild_weather_turnover_guard: "Bewaking zacht weer",
        learning_phase_guard: "Bewaking leerfase", p1p2_curve_sync: "Stooklijnsync (P1/P2)" },
      sec_bp: "Blueprints", sec_changes: "Wijzigingen in de laatste 24 u", sec_sugg: "Instellingen die bij je huis passen",
      on: "Aanzetten", off: "Uitzetten", take: "Geef hem de regeling", script: "Script: draait als je het start.",
      ask: "{name} aanzetten zet {list} uit: ze sturen hetzelfde.", confirm: "Aanzetten, de andere uit", cancel: "Annuleren",
      busy: "Bezig…", failed: "Niet gewijzigd: {msg}", last: "Laatste: {kind} {chg} om {t}",
      kinds: { step: "stap", stop: "stop", start: "start", hold: "vasthouden", release: "vrijgeven", pause: "pauze", resume: "hervat", sync: "sync",
        refresh: "vernieuwd", refused: "geweigerd", notify: "bericht" },
      by: { user: "met de hand", external: "buiten Home Assistant of door een andere automatisering" },
      none_bp: "Nog geen automatisering gebruikt een Daikin Cycle ML-blueprint. Blueprints kunnen de watertemperatuur bijsturen, de verwarming stoppen als de kamer warm is of de unit stil houden bij zacht weer.",
      add: { title: "Blueprint toevoegen", more: "Meer blueprints",
        intro: "Nieuw? Blueprints zijn kant-en-klare automatiseringen voor je warmtepomp. Daikin Cycle ML volgt ze en toont op dit tabblad hoe elk het doet. Begin met één:",
        btn: "Toevoegen aan Home Assistant", inuse: "In gebruik", rec: "Begin hier", open: "Open mijn blueprints",
        steps: "1. Tik op Toevoegen aan Home Assistant en bevestig de import. 2. Open de blueprint (Instellingen → Automatiseringen & scènes → Blueprints) en tik op Automatisering maken. 3. Kies je entiteiten en sla op: hij verschijnt hier.",
        what: { damped_lwt_comfort_trim: "Houdt de kamer op zijn doel door de watertemperatuur 1 K per keer te verschuiven en te wachten tot vloer of radiatoren reageren. Koeler water als de kamer warm is (bespaart energie), warmer als hij koel is.",
          room_temp_climate_start_stop: "Zet de verwarming uit als de kamer warm genoeg is en weer aan als hij afkoelt, met een minimale aan- en uittijd tegen korte runs.",
          mild_weather_turnover_guard: "Houdt bij zacht weer de warmtepomp tegen (stille modus of uit) zolang de kamer te warm is: minder korte runs in voor- en najaar.",
          learning_phase_guard: "Pauzeert je eigen watertemperatuur-automatiseringen zolang het stooklijnadvies nog leert, zodat ze zijn metingen niet verstoren.",
          p1p2_curve_sync: "Een script dat je zelf start: schrijft de stooklijn die het advies voorstelt in de unit (veldinstellingen 1-00 tot 1-03)." },
        needs: { damped_lwt_comfort_trim: "Nodig: een kamertemperatuur en een wateroffset of -setpoint (P1/P2, Onecta of ESPAltherma v2).", room_temp_climate_start_stop: "Nodig: een thermostaat of een verwarmingsschakelaar. Gebruik hem in plaats van de comfortbijsturing, niet samen.", mild_weather_turnover_guard: "Nodig: stille modus, een thermostaat of een schakelaar; zonder stuurt hij alleen een bericht.",
          learning_phase_guard: "Niets extra nodig: hij zet je eigen automatiseringen uit en aan.", p1p2_curve_sync: "Nodig: P1/P2 met veldinstellingen. Hij schrijft in het geheugen van de unit: gebruik hem zelden." } },
      guide: "Blueprint-handleiding", nochanges: "Geen wijziging met de hand of van buitenaf.",
      s: { cooldown_h: "Wachttijd tussen stappen", deadband_k: "Dode band", offset: "Offsetbereik", lwt: "Bereik watertemperatuur",
        hysteresis_k: "Kamerhysterese", min_on_min: "Minimale aantijd", min_off_min: "Minimale uittijd", frost_guard_c: "Vorstbeveiliging onder",
        turnover_c: "Verwarming uit boven (omslagpunt)", guard_hysteresis_k: "Hysterese bewaking" },
      learned: "geleerd", basis: { home_profile: "Uit je woningprofiel ({hs}).", default: "Standaardwaarden: stel het afgiftesysteem in bij Gebouw → Profiel voor waarden die bij je huis passen." },
      curve_owner: "{name} stuurt de watertemperatuur: pas de instellingen van de blueprint aan in plaats van de stooklijn met de hand.",
      fc: { title: "Voorspellend correctie-advies", off: "Uit. Aan: Daikin Cycle ML kijkt vooruit over de tijd die je vloer of radiatoren nodig hebben om te reageren (weersverwachting, zon, het gemeten warmteverlies) en zegt welke wateroffset de warmtepomp nu zou moeten hebben: lager voor een zonnige of zachte middag, hoger voor een koude nacht. Het adviseert alleen: er verandert niets aan de warmtepomp.",
        turn_on: "Aanzetten (alleen advies)", turn_off: "Uitzetten", now: "Advies: {v} K op de watertemperatuur vanaf nu (komende {h} u)", zero: "Advies: laat het water zoals het is (komende {h} u)",
        wait: "Nog geen advies: {r}", held: "Vastgehouden tijdens {r}.", conf: "Betrouwbaarheid {c} %",
        shadow: "Schaduwmodus: nog niets volgt dit advies. De comfortbijsturing houdt zijn eigen kamerregel; de vergelijking hieronder toont na enkele weken of het volgen van de voorspelling helpt.",
        follow: "Volgen: de comfortbijsturing stapt de kant op van dit advies (1 K per wachttijd, binnen zijn grenzen, nooit tegen een te koude of te warme kamer in) en gebruikt zijn kamerregel zolang het advies onbekend is.", follow_btn: "Laat de bijsturing het volgen", advise_btn: "Alleen advies",
        fcmp: "Laatste 7 dagen: {f} van {n} stappen volgden het advies.",
        cmp: "Laatste 7 dagen: {a} van {n} bijstuurstappen gingen de kant van het advies op, {d} de andere kant.", nocmp: "Nog geen bijstuurstap om te vergelijken (de comfortbijsturing-blueprint meldt zijn stappen).",
        admin: "Alleen een beheerder kan dit wijzigen.",
        d: { sun: "Zon", cold_ahead: "Kouder op komst", mild_ahead: "Zachter op komst", room_error: "Kamer naast doel" },
        r: { disabled: "uitgezet", not_computed: "start", heat_loss_not_learned: "het warmteverlies wordt nog gemeten (Gebouw-kaart)", no_forecast: "geen weersverwachting per uur (stel een weer-entiteit in bij Instellingen)",
          forecast_stale: "de weersverwachting is ouder dan 3 u", curve_learning: "het stooklijnadvies leert nog", cooling: "koelen", source_stale: "de gegevens van de warmtepomp worden niet bijgewerkt",
          no_room: "geen kamertemperatuur", no_target: "geen kamerdoel", no_lwt: "geen water-setpoint", no_outdoor: "geen buitentemperatuur", no_heat_demand: "het huis heeft nu geen verwarming nodig", dhw: "warm tapwater", defrost: "ontdooien" } },
    },
    fr: {
      who_title: "Qui pilote la pompe à chaleur",
      who: { manual: "Vous (manuel)", blueprint: "Blueprints", external: "Une autre application ou automatisation", mixed: "Blueprints + changements manuels" },
      who_a: { manual: "Aucun blueprint n'a rien changé ces 7 derniers jours : les réglages ne changent que si vous (ou l'application Daikin) les modifiez.",
        blueprint: "{n} blueprint(s) pilotent la pompe à chaleur. Ne touchez pas aux réglages qu'ils pilotent : modifiez plutôt le blueprint.",
        external: "Réglages modifiés sans personne ni blueprint : une autre automatisation, l'application Daikin ou le régulateur lui-même.",
        mixed: "Un blueprint pilote la pompe à chaleur et un réglage qu'il pilote a été modifié à la main ces dernières 24 h. Modifiez plutôt les réglages du blueprint." },
      overall: { none: "", good: "Fonctionne bien", stabilizing: "Se stabilise encore : jugez plus tard", watch: "À surveiller", act: "Demande un changement" },
      vd: { off: "Arrêté", blocked: "En pause", waiting: "Attend son premier changement", idle: "Inactif", good: "Bon", stabilizing: "Stabilisation", watch: "À surveiller", act: "À corriger" },
      rs: { no_reports: "Aucun changement signalé depuis 7 jours.", hunting: "Le décalage est monté et descendu {n} fois en 48 h : augmentez le délai ou la zone morte.",
        flapping: "{n} arrêts et démarrages en 24 h : augmentez la durée minimale de marche / d'arrêt ou l'hystérésis.", refused: "{n} changements refusés en 24 h : vérifiez l'entité et les limites.",
        no_writes_needed: "Rien n'a eu besoin de changer jusqu'ici.", first_48h: "Premières 48 h après son premier changement : jugez-le à partir de {t}.",
        settling: "Attend que le dernier pas agisse, jusqu'à {t}.", at_limit: "À sa limite depuis plus d'un jour : la loi d'eau elle-même doit changer.",
        off_target: "La pièce est en moyenne à {e} K de la consigne (24 h).", near_target: "La pièce est en moyenne à {e} K de la consigne (24 h).",
        on_target: "La pièce reste à {e} K près de la consigne (24 h).", few_room_samples: "Trop peu de mesures de la pièce pour juger le confort.", working: "Fonctionne." },
      why: { exclusive: "En pause : {by} a la main (ils pilotent la même chose).", deferred: "Attend tant que {by} retient la pompe à chaleur.", off: "Désactivé." },
      paused_by: "Mis en pause par {by} pendant la phase d'apprentissage.",
      names: { damped_lwt_comfort_trim: "Ajustement confort (décalage d'eau)", room_temp_climate_start_stop: "Marche / arrêt selon la pièce", mild_weather_turnover_guard: "Garde temps doux",
        learning_phase_guard: "Garde phase d'apprentissage", p1p2_curve_sync: "Synchro de la loi d'eau (P1/P2)" },
      sec_bp: "Blueprints", sec_changes: "Changements des dernières 24 h", sec_sugg: "Réglages adaptés à votre maison",
      on: "Activer", off: "Désactiver", take: "Lui donner la main", script: "Script : s'exécute quand vous le lancez.",
      ask: "Activer {name} désactive {list} : ils pilotent la même chose.", confirm: "Activer, désactiver les autres", cancel: "Annuler",
      busy: "En cours…", failed: "Pas changé : {msg}", last: "Dernier : {kind} {chg} à {t}",
      kinds: { step: "pas", stop: "arrêt", start: "marche", hold: "retenue", release: "libération", pause: "pause", resume: "reprise", sync: "synchro",
        refresh: "rafraîchi", refused: "refusé", notify: "message" },
      by: { user: "à la main", external: "hors de Home Assistant ou par une autre automatisation" },
      none_bp: "Aucune automatisation n'utilise encore un blueprint Daikin Cycle ML. Les blueprints peuvent ajuster la température de l'eau, arrêter le chauffage quand la pièce est chaude ou garder l'unité silencieuse par temps doux.",
      add: { title: "Ajouter un blueprint", more: "Autres blueprints",
        intro: "Nouveau ? Les blueprints sont des automatisations prêtes à l'emploi pour votre pompe à chaleur. Daikin Cycle ML les suit et montre dans cet onglet comment chacun se comporte. Commencez par un :",
        btn: "Ajouter à Home Assistant", inuse: "Utilisé", rec: "Commencez ici", open: "Ouvrir mes blueprints",
        steps: "1. Touchez Ajouter à Home Assistant et confirmez l'import. 2. Ouvrez le blueprint (Paramètres → Automatisations et scènes → Blueprints) et touchez Créer une automatisation. 3. Choisissez vos entités et enregistrez : il apparaît ici.",
        what: { damped_lwt_comfort_trim: "Garde la pièce à sa consigne en déplaçant la température de l'eau de 1 K à la fois et en attendant que le plancher ou les radiateurs réagissent. Eau plus fraîche quand la pièce est chaude (économie d'énergie), plus chaude quand elle est fraîche.",
          room_temp_climate_start_stop: "Arrête le chauffage quand la pièce est assez chaude et le relance quand elle refroidit, avec une durée minimale de marche et d'arrêt contre les cycles courts.",
          mild_weather_turnover_guard: "Par temps doux, retient la pompe à chaleur (mode silencieux ou arrêt) tant que la pièce est trop chaude : moins de cycles courts au printemps et en automne.",
          learning_phase_guard: "Met en pause vos propres automatisations de température d'eau tant que le conseil de loi d'eau apprend encore, pour ne pas fausser ses mesures.",
          p1p2_curve_sync: "Un script que vous lancez vous-même : écrit dans l'unité la loi d'eau que le conseil propose (réglages sur site 1-00 à 1-03)." },
        needs: { damped_lwt_comfort_trim: "Il faut une température de pièce et un décalage ou une consigne d'eau (P1/P2, Onecta ou ESPAltherma v2).", room_temp_climate_start_stop: "Il faut un thermostat ou un interrupteur de chauffage. À utiliser à la place de l'ajustement confort, pas avec.", mild_weather_turnover_guard: "Il faut le mode silencieux, un thermostat ou un interrupteur ; sans, il envoie seulement un message.",
          learning_phase_guard: "Rien de plus : il désactive et réactive vos propres automatisations.", p1p2_curve_sync: "Il faut P1/P2 avec les réglages sur site. Il écrit dans la mémoire de l'unité : à utiliser rarement." } },
      guide: "Guide des blueprints", nochanges: "Aucun changement manuel ou extérieur.",
      s: { cooldown_h: "Délai entre deux pas", deadband_k: "Zone morte", offset: "Plage de décalage", lwt: "Plage de température d'eau",
        hysteresis_k: "Hystérésis de la pièce", min_on_min: "Durée minimale de marche", min_off_min: "Durée minimale d'arrêt", frost_guard_c: "Hors-gel sous",
        turnover_c: "Chauffage arrêté au-dessus de", guard_hysteresis_k: "Hystérésis de la garde" },
      learned: "appris", basis: { home_profile: "D'après votre profil de maison ({hs}).", default: "Valeurs par défaut : indiquez le système de chauffage dans Bâtiment → Profil pour des valeurs adaptées à votre maison." },
      curve_owner: "{name} pilote la température de l'eau : modifiez les réglages du blueprint plutôt que la loi d'eau à la main.",
      fc: { title: "Conseil de correction prévisionnel", off: "Désactivé. Activé : Daikin Cycle ML anticipe sur le temps de réaction de votre plancher ou de vos radiateurs (prévision météo, soleil, déperditions mesurées) et indique le décalage d'eau que la pompe à chaleur devrait avoir maintenant : plus bas avant un après-midi ensoleillé ou doux, plus haut avant une nuit froide. Il ne fait que conseiller : rien ne change sur la pompe à chaleur.",
        turn_on: "Activer (conseil seulement)", turn_off: "Désactiver", now: "Conseil : {v} K sur la température de l'eau à partir de maintenant ({h} h à venir)", zero: "Conseil : garder l'eau telle quelle ({h} h à venir)",
        wait: "Pas encore de conseil : {r}", held: "Conservé pendant {r}.", conf: "Confiance {c} %",
        shadow: "Mode fantôme : rien ne suit encore ce conseil. L'ajustement confort garde sa propre règle de pièce ; la comparaison ci-dessous montre après quelques semaines si suivre la prévision aiderait.",
        follow: "Suivi : l'ajustement confort fait un pas dans le sens de ce conseil (1 K par temps d'attente, dans ses limites, jamais contre une pièce trop froide ou trop chaude) et garde sa règle de pièce tant que le conseil est inconnu.", follow_btn: "Laisser l'ajustement le suivre", advise_btn: "Conseil seulement",
        fcmp: "7 derniers jours : {f} des {n} pas ont suivi le conseil.",
        cmp: "7 derniers jours : {a} pas d'ajustement sur {n} sont allés dans le sens du conseil, {d} dans l'autre sens.", nocmp: "Pas encore de pas d'ajustement à comparer (le blueprint d'ajustement confort signale ses pas).",
        admin: "Seul un administrateur peut modifier ceci.",
        d: { sun: "Soleil", cold_ahead: "Plus froid à venir", mild_ahead: "Plus doux à venir", room_error: "Pièce hors consigne" },
        r: { disabled: "désactivé", not_computed: "démarrage", heat_loss_not_learned: "les déperditions sont encore mesurées (carte Bâtiment)", no_forecast: "pas de prévision météo horaire (choisissez une entité météo dans Réglages)",
          forecast_stale: "la prévision météo date de plus de 3 h", curve_learning: "le conseil de loi d'eau apprend encore", cooling: "rafraîchissement", source_stale: "les données de la pompe à chaleur ne sont plus mises à jour",
          no_room: "pas de température de pièce", no_target: "pas de consigne de pièce", no_lwt: "pas de consigne d'eau", no_outdoor: "pas de température extérieure", no_heat_demand: "la maison n'a pas besoin de chauffage maintenant", dhw: "eau chaude", defrost: "dégivrage" } },
    },
    it: {
      who_title: "Chi controlla la pompa di calore",
      who: { manual: "Tu (manuale)", blueprint: "Blueprint", external: "Un'altra app o automazione", mixed: "Blueprint + modifiche manuali" },
      who_a: { manual: "Nessun blueprint ha cambiato nulla negli ultimi 7 giorni: le impostazioni cambiano solo quando le modifichi tu (o l'app Daikin).",
        blueprint: "{n} blueprint regolano la pompa di calore. Non toccare le impostazioni che controllano: modifica il blueprint.",
        external: "Impostazioni cambiate senza una persona o un blueprint: un'altra automazione, l'app Daikin o il regolatore stesso.",
        mixed: "Un blueprint regola la pompa di calore e un'impostazione che controlla è stata cambiata a mano nelle ultime 24 h. Modifica invece le impostazioni del blueprint." },
      overall: { none: "", good: "Funziona bene", stabilizing: "Ancora in stabilizzazione: giudica più tardi", watch: "Da tenere d'occhio", act: "Serve una modifica" },
      vd: { off: "Spento", blocked: "In pausa", waiting: "Attende la prima modifica", idle: "Inattivo", good: "Buono", stabilizing: "Stabilizzazione", watch: "Da osservare", act: "Da correggere" },
      rs: { no_reports: "Nessuna modifica segnalata da 7 giorni.", hunting: "L'offset è salito e sceso {n} volte in 48 h: aumenta l'attesa o la banda morta.",
        flapping: "{n} arresti e avvii in 24 h: aumenta il tempo minimo di accensione / spegnimento o l'isteresi.", refused: "{n} modifiche rifiutate in 24 h: controlla l'entità e i limiti.",
        no_writes_needed: "Finora non serviva cambiare nulla.", first_48h: "Prime 48 h dopo la prima modifica: giudicalo da {t}.",
        settling: "Attende che l'ultimo passo agisca, fino alle {t}.", at_limit: "Al suo limite da più di un giorno: va cambiata la curva climatica stessa.",
        off_target: "La stanza è in media a {e} K dall'obiettivo (24 h).", near_target: "La stanza è in media a {e} K dall'obiettivo (24 h).",
        on_target: "La stanza resta entro {e} K dall'obiettivo (24 h).", few_room_samples: "Ancora troppo poche letture della stanza per giudicare il comfort.", working: "Funziona." },
      why: { exclusive: "In pausa: {by} ha il controllo (regolano la stessa cosa).", deferred: "Attende mentre {by} trattiene la pompa di calore.", off: "Spento." },
      paused_by: "Messo in pausa da {by} durante la fase di apprendimento.",
      names: { damped_lwt_comfort_trim: "Regolazione comfort (offset acqua)", room_temp_climate_start_stop: "Avvio / arresto dalla stanza", mild_weather_turnover_guard: "Protezione clima mite",
        learning_phase_guard: "Protezione fase di apprendimento", p1p2_curve_sync: "Sincronizzazione curva (P1/P2)" },
      sec_bp: "Blueprint", sec_changes: "Modifiche nelle ultime 24 h", sec_sugg: "Impostazioni adatte alla tua casa",
      on: "Accendi", off: "Spegni", take: "Dagli il controllo", script: "Script: si avvia quando lo lanci.",
      ask: "Accendere {name} spegne {list}: regolano la stessa cosa.", confirm: "Accendi, spegni gli altri", cancel: "Annulla",
      busy: "In corso…", failed: "Non cambiato: {msg}", last: "Ultima: {kind} {chg} alle {t}",
      kinds: { step: "passo", stop: "arresto", start: "avvio", hold: "trattenuta", release: "rilascio", pause: "pausa", resume: "ripresa", sync: "sincronizzazione",
        refresh: "aggiornato", refused: "rifiutata", notify: "messaggio" },
      by: { user: "a mano", external: "fuori da Home Assistant o da un'altra automazione" },
      none_bp: "Nessuna automazione usa ancora un blueprint di Daikin Cycle ML. I blueprint possono regolare la temperatura dell'acqua, fermare il riscaldamento quando la stanza è calda o tenere l'unità silenziosa con clima mite.",
      add: { title: "Aggiungi un blueprint", more: "Altri blueprint",
        intro: "Nuovo? I blueprint sono automazioni pronte per la tua pompa di calore. Daikin Cycle ML le segue e mostra in questa scheda come va ognuna. Inizia con una:",
        btn: "Aggiungi a Home Assistant", inuse: "In uso", rec: "Inizia da qui", open: "Apri i miei blueprint",
        steps: "1. Tocca Aggiungi a Home Assistant e conferma l'importazione. 2. Apri il blueprint (Impostazioni → Automazioni e scene → Blueprint) e tocca Crea automazione. 3. Scegli le tue entità e salva: compare qui.",
        what: { damped_lwt_comfort_trim: "Tiene la stanza sull'obiettivo spostando la temperatura dell'acqua di 1 K alla volta e attendendo che pavimento o radiatori reagiscano. Acqua più fresca quando la stanza è calda (risparmio), più calda quando è fresca.",
          room_temp_climate_start_stop: "Spegne il riscaldamento quando la stanza è abbastanza calda e lo riaccende quando si raffredda, con un tempo minimo di accensione e spegnimento contro i cicli brevi.",
          mild_weather_turnover_guard: "Con clima mite trattiene la pompa di calore (modalità silenziosa o spenta) finché la stanza è troppo calda: meno cicli brevi in primavera e autunno.",
          learning_phase_guard: "Mette in pausa le tue automazioni sulla temperatura dell'acqua finché il consiglio sulla curva sta imparando, così non disturbano le sue misure.",
          p1p2_curve_sync: "Uno script che avvii tu: scrive nell'unità la curva climatica suggerita dal consiglio (impostazioni di campo da 1-00 a 1-03)." },
        needs: { damped_lwt_comfort_trim: "Serve una temperatura della stanza e un offset o setpoint dell'acqua (P1/P2, Onecta o ESPAltherma v2).", room_temp_climate_start_stop: "Serve un termostato o un interruttore del riscaldamento. Usalo al posto della regolazione comfort, non insieme.", mild_weather_turnover_guard: "Serve la modalità silenziosa, un termostato o un interruttore; senza, invia solo un messaggio.",
          learning_phase_guard: "Non serve altro: spegne e riaccende le tue automazioni.", p1p2_curve_sync: "Serve P1/P2 con le impostazioni di campo. Scrive nella memoria dell'unità: usalo di rado." } },
      guide: "Guida ai blueprint", nochanges: "Nessuna modifica manuale o esterna.",
      s: { cooldown_h: "Attesa tra i passi", deadband_k: "Banda morta", offset: "Intervallo offset", lwt: "Intervallo temperatura acqua",
        hysteresis_k: "Isteresi stanza", min_on_min: "Tempo minimo acceso", min_off_min: "Tempo minimo spento", frost_guard_c: "Antigelo sotto",
        turnover_c: "Riscaldamento spento sopra", guard_hysteresis_k: "Isteresi protezione" },
      learned: "appreso", basis: { home_profile: "Dal profilo della tua casa ({hs}).", default: "Valori predefiniti: imposta il sistema di riscaldamento in Edificio → Profilo per valori adatti alla tua casa." },
      curve_owner: "{name} regola la temperatura dell'acqua: modifica le impostazioni del blueprint invece della curva a mano.",
      fc: { title: "Consiglio di correzione previsionale", off: "Spento. Acceso: Daikin Cycle ML guarda avanti sul tempo che pavimento o radiatori impiegano a reagire (previsioni meteo, sole, dispersione misurata) e indica l'offset dell'acqua che la pompa di calore dovrebbe avere adesso: più basso prima di un pomeriggio soleggiato o mite, più alto prima di una notte fredda. Dà solo consigli: sulla pompa di calore non cambia nulla.",
        turn_on: "Accendi (solo consiglio)", turn_off: "Spegni", now: "Consiglio: {v} K sulla temperatura dell'acqua da adesso (prossime {h} h)", zero: "Consiglio: lascia l'acqua com'è (prossime {h} h)",
        wait: "Ancora nessun consiglio: {r}", held: "Mantenuto durante {r}.", conf: "Affidabilità {c} %",
        shadow: "Modalità ombra: niente segue ancora questo consiglio. La regolazione comfort mantiene la propria regola sulla stanza; il confronto qui sotto mostra dopo qualche settimana se seguire la previsione aiuterebbe.",
        follow: "Segue: la regolazione comfort fa un passo nella direzione di questo consiglio (1 K per attesa, entro i suoi limiti, mai contro una stanza troppo fredda o troppo calda) e usa la sua regola sulla stanza finché il consiglio è sconosciuto.", follow_btn: "Lascia che la regolazione lo segua", advise_btn: "Solo consiglio",
        fcmp: "Ultimi 7 giorni: {f} dei {n} passi hanno seguito il consiglio.",
        cmp: "Ultimi 7 giorni: {a} passi di regolazione su {n} sono andati nel verso del consiglio, {d} nel verso opposto.", nocmp: "Ancora nessun passo di regolazione da confrontare (il blueprint di regolazione comfort segnala i suoi passi).",
        admin: "Solo un amministratore può modificarlo.",
        d: { sun: "Sole", cold_ahead: "Più freddo in arrivo", mild_ahead: "Più mite in arrivo", room_error: "Stanza fuori obiettivo" },
        r: { disabled: "spento", not_computed: "avvio", heat_loss_not_learned: "la dispersione è ancora in misura (scheda Edificio)", no_forecast: "nessuna previsione meteo oraria (imposta un'entità meteo in Impostazioni)",
          forecast_stale: "la previsione meteo ha più di 3 h", curve_learning: "il consiglio sulla curva sta ancora imparando", cooling: "raffrescamento", source_stale: "i dati della pompa di calore non si aggiornano",
          no_room: "nessuna temperatura della stanza", no_target: "nessun obiettivo della stanza", no_lwt: "nessun setpoint dell'acqua", no_outdoor: "nessuna temperatura esterna", no_heat_demand: "la casa ora non ha bisogno di riscaldamento", dhw: "acqua calda", defrost: "sbrinamento" } },
    },
  };

  const tr = (lang) => T[lang] || T.en;
  function conflicts(a, b) {
    if (a === b) return SINGLE.includes(a);
    return EXCLUSIVE.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
  }

  /* the control sensor + names and states of the blueprint automations (from buildModel) */
  function model(hass, st) {
    if (!st) return null;
    const a = st.attributes || {}, names = {};
    const autos = new Set(Object.keys(a.blueprints || {}).concat(Object.keys(a.controllers || {}), a.active || []));
    for (const c of a.changes || []) if (c.entity) autos.add(c.entity);
    for (const id of autos) {
      const s = hass && hass.states && hass.states[id];
      names[id] = (s && s.attributes && s.attributes.friendly_name) || id;
    }
    return { state: st.state, a, names };
  }

  /* the tab's dot: act -> bad, watch or a change by hand on a controlled setting -> watch */
  function level(m) {
    const c = m && m.ctl;
    if (!c) return null;
    if (c.a.verdict === "act") return "bad";
    return c.a.verdict === "watch" || c.state === "mixed" ? "watch" : null;
  }

  /* the active blueprint that steers the water temperature (trim or curve sync), else null */
  function curveOwner(m) {
    const c = m && m.ctl;
    if (!c) return null;
    for (const auto of c.a.active || []) {
      const ctrl = (c.a.controllers || {})[auto] || {};
      if (ctrl.role === "lwt_offset" || ctrl.role === "curve") return { id: auto, name: c.names[auto] || auto };
    }
    return null;
  }

  /* enabled instances that turning `auto` on would turn off */
  function wouldTurnOff(bps, auto) {
    const me = bps[auto] || {};
    return Object.keys(bps).filter((k) => k !== auto && bps[k].enabled && conflicts(me.blueprint, bps[k].blueprint)).sort();
  }

  const val = (v) => (v === null || v === undefined || v === "" ? "—" : String(v));
  const chg = (x) => (x.old === undefined && x.new === undefined ? "" : `${val(x.old)} → ${val(x.new)}`);

  function row(c, auto, bp, t, f, ui) {
    const esc = P.data.esc, ctrl = (c.a.controllers || {})[auto] || {}, name = esc(c.names[auto] || auto);
    const lvl = LVL[bp.verdict] || "info";
    const by = (bp.blocked_by || []).map((x) => c.names[x] || x).join(", ");
    const pausedBy = Object.keys(c.a.controllers || {}).filter((g) => ((c.a.controllers[g] || {}).paused || []).includes(auto));
    let why = "";
    if (bp.verdict === "blocked") why = f.fill(t.why[bp.reason] || "", { by });
    else if (bp.verdict === "off") why = pausedBy.length ? f.fill(t.paused_by, { by: pausedBy.map((g) => c.names[g] || g).join(", ") }) : t.why.off;
    else if (bp.reason_verdict) {
      const n = ctrl.reversals_48h !== undefined && bp.reason_verdict === "hunting" ? ctrl.reversals_48h : ctrl.switches_24h !== undefined && bp.reason_verdict === "flapping" ? ctrl.switches_24h : ctrl.refused_24h;
      why = f.fill(t.rs[bp.reason_verdict] || "", { n, e: ctrl.room_error_k, t: ctrl.until_ts ? f.time(ctrl.until_ts * 1000) : null });
    }
    const last = (ctrl.recent || []).slice(-1)[0];
    const lastTxt = last ? f.fill(t.last, { kind: t.kinds[last.kind] || last.kind, chg: chg(last), t: f.time(last.ts * 1000) }) : "";
    const isScript = auto.startsWith("script.");
    let btns = "";
    if (isScript) btns = `<span class="muted">${esc(t.script)}</span>`;
    else if (ui.ctlBusy === auto) btns = `<span class="muted">${esc(t.busy)}</span>`;
    else if (ui.ctlAsk === auto) {
      const list = wouldTurnOff(c.a.blueprints, auto).map((x) => c.names[x] || x).join(", ");
      btns = `<div class="note warn">${esc(f.fill(t.ask, { name: c.names[auto] || auto, list }))}</div>`
        + `<button class="go" data-act="bp-yes" data-bp="${esc(auto)}">${esc(t.confirm)}</button> <button class="go" data-act="bp-no">${esc(t.cancel)}</button>`;
    } else if (!bp.enabled) btns = `<button class="go" data-act="bp-on" data-bp="${esc(auto)}">${esc(t.on)}</button>`;
    else {
      btns = (bp.verdict === "blocked" && bp.reason === "exclusive" ? `<button class="go" data-act="bp-on" data-bp="${esc(auto)}">${esc(t.take)}</button> ` : "")
        + `<button class="go" data-act="bp-off" data-bp="${esc(auto)}">${esc(t.off)}</button>`;
    }
    return `<li class="bp ${lvl}" data-bp-row="${esc(auto)}"><div class="bph">${ICON[lvl]} <b>${name}</b> <span class="muted">${esc(t.names[bp.blueprint] || bp.blueprint || "")}`
      + `${ctrl.version ? " · " + esc(ctrl.version) : ""}</span> <span class="bpv ${lvl}">${esc(t.vd[bp.verdict] || bp.verdict)}</span></div>`
      + (why ? `<div class="bpw">${esc(why)}</div>` : "") + (lastTxt ? `<div class="muted">${esc(lastTxt)}</div>` : "")
      + `<div class="bpb">${btns}</div></li>`;
  }

  function suggestions(sg, t, f) {
    if (!sg) return "";
    const esc = P.data.esc;
    const v = {
      cooldown_h: f.n1(sg.cooldown_h) + " h", deadband_k: f.n1(sg.deadband_k) + " K", offset: `${sg.min_offset_k} … +${sg.max_offset_k} K`,
      lwt: `${sg.min_lwt_c} … ${sg.max_lwt_c} °C`, hysteresis_k: f.n1(sg.hysteresis_k) + " K", min_on_min: sg.min_on_min + " min", min_off_min: sg.min_off_min + " min",
      frost_guard_c: f.n1(sg.frost_guard_c) + " °C", turnover_c: f.n1(sg.turnover_c) + " °C" + (sg.turnover_learned ? ` (${t.learned})` : ""),
      guard_hysteresis_k: f.n1(sg.guard_hysteresis_k) + " K",
    };
    const rows = SUGG.map((k) => `<div class="sgr"><span>${esc(t.s[k])}</span><b>${esc(v[k])}</b></div>`).join("");
    return `<div class="sg">${rows}</div><div class="note">${esc(f.fill(t.basis[sg.basis] || t.basis.default, { hs: sg.heating_system }))}</div>`;
  }

  /* #611: the blueprints to add, each with what it does, what it needs and
     Home Assistant's import link; new users see all of them first, the
     others only the ones no automation uses yet */
  function catalog(bps, t, fresh) {
    const esc = P.data.esc, x = t.add;
    const used = new Set(Object.values(bps || {}).map((b) => b.blueprint));
    const todo = fresh ? CATALOG : CATALOG.filter(([id]) => !used.has(id));
    if (!todo.length) return "";
    const link = (href, txt, cls) => `<a class="${cls}" href="${href}" target="_blank" rel="noopener noreferrer">${esc(txt)}</a>`;
    const items = todo.map(([id, kind], i) => `<li class="add" data-add="${id}"><div class="bph"><b>${esc(t.names[id])}</b>`
      + (fresh && i === 0 ? ` <span class="bpv good">${esc(x.rec)}</span>` : used.has(id) ? ` <span class="bpv">${esc(x.inuse)}</span>` : "") + `</div>`
      + `<div class="bpw">${esc(x.what[id])}</div><div class="muted">${esc(x.needs[id])}</div>`
      + `<div class="bpb">${link(importUrl(id, kind), "➕ " + x.btn, "imp")}</div></li>`).join("");
    return `<div class="sect">${esc(fresh ? x.title : x.more)}</div>` + (fresh ? `<div class="note">${esc(x.intro)}</div>` : "")
      + `<ul class="bps">${items}</ul><div class="note">${esc(x.steps)}</div>`
      + `<div class="note">${link(MY_BLUEPRINTS, "📂 " + x.open, "")} · ${link(GUIDE, "📘 " + t.guide, "")}</div>`;
  }

  /* #596: the forecast trim advice (opt-in): on / off, the advice, its drivers, the shadow comparison */
  function forecast(m, t, f, ui) {
    const esc = P.data.esc, st = m.trim;
    if (!st) return "";
    const a = st.attributes || {}, x = t.fc, on = a.enabled === true, mode = on ? (a.mode === "follow" ? "follow" : "advise") : "off";
    let s = `<div class="sect">${esc(x.title)}</div><div class="fc" data-fc="${mode === "off" ? "off" : "on"}" data-fc-mode="${mode}">`;
    if (!on) s += `<div class="note">${esc(x.off)}</div>`;
    else {
      const wh = Number(a.window_h) || 0, v = Number(st.state), h = Number.isInteger(wh) ? String(wh) : f.n1(wh);
      if (st.state !== "unknown" && st.state !== "unavailable" && Number.isFinite(v)) {
        s += `<div class="fcv"><b>${esc(v === 0 ? f.fill(x.zero, { h }) : f.fill(x.now, { v: (v > 0 ? "+" : "") + v, h }))}</b>`
          + (a.confidence !== null && a.confidence !== undefined ? ` <span class="muted">${esc(f.fill(x.conf, { c: Math.round(a.confidence * 100) }))}</span>` : "") + `</div>`;
        const dr = a.drivers || {};
        const rows = Object.keys(x.d).filter((k) => dr[k]).map((k) => `<div class="sgr"><span>${esc(x.d[k])}</span><b>${(dr[k] > 0 ? "+" : "") + f.n1(dr[k])} K</b></div>`).join("");
        if (rows) s += `<div class="sg">${rows}</div>`;
        if (a.held_by) s += `<div class="muted">${esc(f.fill(x.held, { r: x.r[a.held_by] || a.held_by }))}</div>`;
      } else s += `<div class="note">${esc(f.fill(x.wait, { r: x.r[a.reason_unknown] || a.reason_unknown || x.r.not_computed }))}</div>`;
      s += `<div class="note">${esc(mode === "follow" ? x.follow : x.shadow)}</div>`;
      const sh = m.ctl && m.ctl.a.shadow;
      s += `<div class="muted">${esc(!sh || !sh.steps ? x.nocmp : mode === "follow" ? f.fill(x.fcmp, { f: sh.followed || 0, n: sh.steps })
        : f.fill(x.cmp, { a: sh.agree, n: sh.steps, d: sh.disagree }))}</div>`;
    }
    const btn = (act, txt) => `<button class="go" data-act="${act}">${esc(txt)}</button>`;
    s += `<div class="bpb">${ui.fcBusy ? `<span class="muted">${esc(t.busy)}</span>`
      : mode === "off" ? btn("fc-on", x.turn_on)
        : (mode === "follow" ? btn("fc-on", x.advise_btn) : btn("fc-follow", x.follow_btn)) + btn("fc-off", x.turn_off)}</div>`;
    if (ui.fcMsg) s += `<div class="note warn" role="status">${esc(ui.fcMsg)}</div>`;
    return s + `</div>`;
  }

  function render(m, tt, f, ui) {
    const esc = P.data.esc, c = m.ctl, lang = T[m.lang] ? m.lang : "en", t = tr(lang);
    if (!c) return `<div class="note">${esc(t.none_bp)}</div>` + catalog({}, t, true) + forecast(m, t, f, ui);
    const A = c.a, bps = A.blueprints || {}, who = c.state in t.who ? c.state : "manual";
    const n = (A.active || []).length;
    const top = A.verdict && A.verdict !== "none" ? (LVL[A.verdict] || "info") : who === "mixed" ? "watch" : "good";
    let s = `<div class="dx ${top}"><div class="dh">${esc(t.who_title)}: ${esc(t.who[who])}</div>`
      + `<div class="da">${esc(f.fill(t.who_a[who], { n }))}</div>`
      + (t.overall[A.verdict] ? `<div class="db">${esc(t.overall[A.verdict])}</div>` : "") + `</div>`;
    const keys = Object.keys(bps).sort((x, y) => (bps[y].enabled - bps[x].enabled) || x.localeCompare(y));
    s += `<div class="sect">${esc(t.sec_bp)}</div>`;
    s += keys.length ? `<ul class="bps">${keys.map((k) => row(c, k, bps[k], t, f, ui)).join("")}</ul>`
      : `<div class="note">${esc(t.none_bp)}</div>` + catalog(bps, t, true);
    if (ui.ctlMsg) s += `<div class="note warn" role="status">${esc(ui.ctlMsg)}</div>`;
    if (keys.length) s += `<div class="note">📘 <a href="${GUIDE}" target="_blank" rel="noopener noreferrer">${esc(t.guide)}</a></div>`;
    const ch = (A.changes || []).filter((x) => x.by === "user" || x.by === "external");
    s += `<div class="sect">${esc(t.sec_changes)}</div>`;
    s += ch.length ? `<ul class="chg">${ch.slice().reverse().map((x) => `<li${(A.controlled_entities || {})[x.entity] ? ' class="watch"' : ""}>`
      + `${esc(f.time(x.ts * 1000))} · <b>${esc(c.names[x.entity] || x.entity)}</b> ${esc(chg(x))} <span class="muted">${esc(t.by[x.by] || x.by)}</span></li>`).join("")}</ul>`
      : `<div class="note">${esc(t.nochanges)}</div>`;
    s += forecast(m, t, f, ui);
    s += `<div class="sect">${esc(t.sec_sugg)}</div>` + suggestions(A.suggestions, t, f);
    return keys.length ? s + catalog(bps, t, false) : s;
  }

  /* the curve advice under a blueprint that steers the water: the note replaces the apply buttons */
  function ownerNote(m) {
    const o = curveOwner(m);
    if (!o) return "";
    const t = tr(T[m.lang] ? m.lang : "en");
    return `<div class="note warn" data-ctl-owner="1">🤖 ${P.data.esc(t.curve_owner.replace("{name}", o.name))}</div>`;
  }

  const errText = (err) => (err && (err.message || (err.body && err.body.message))) || String(err);

  /* #596: fc-on (advise) / fc-follow / fc-off: the option through set_card_settings (an administrator; the integration reloads) */
  function fcClick(card, act, t) {
    const ui = card._ui;
    ui.fcBusy = true; ui.fcMsg = null;
    card._draw();
    const mode = { "fc-on": "advise", "fc-follow": "follow" }[act] || "off";
    const data = { card: "efficiency", settings: { lwt_trim_forecast: mode } };
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    const admin = !card._hass.user || card._hass.user.is_admin !== false;
    const call = admin ? card._hass.callService(P.data.DOMAIN, "set_card_settings", data) : Promise.reject(new Error(t.fc.admin));
    return Promise.resolve(call)
      .then(() => { ui.fcBusy = false; }, (err) => { ui.fcBusy = false; ui.fcMsg = t.failed.replace("{msg}", errText(err)); })
      .then(() => { card._sig = null; card._draw(); });
  }

  /* data-act bp-on / bp-off / bp-yes / bp-no / fc-on / fc-follow / fc-off of the card's click handler */
  function click(card, el, act) {
    const ui = card._ui, auto = el.getAttribute("data-bp");
    const m = card._lastModel, c = m && m.ctl, t = tr(m && T[m.lang] ? m.lang : "en");
    if (act.startsWith("fc-")) return fcClick(card, act, t);
    if (act === "bp-no") { ui.ctlAsk = null; return card._draw(); }
    if (act === "bp-on" && c && ui.ctlAsk !== auto && wouldTurnOff(c.a.blueprints || {}, auto).length) { ui.ctlAsk = auto; ui.ctlMsg = null; return card._draw(); }
    const active = act !== "bp-off";
    ui.ctlAsk = null; ui.ctlBusy = auto; ui.ctlMsg = null;
    card._draw();
    const data = { automation: auto, active, turn_off_conflicting: true };
    const entry = card._ctlEntry ? card._ctlEntry() : null;
    if (entry) data.entry_id = entry;
    return Promise.resolve(card._hass.callService(P.data.DOMAIN, "set_blueprint_active", data))
      .then(() => { ui.ctlBusy = null; }, (err) => { ui.ctlBusy = null; ui.ctlMsg = t.failed.replace("{msg}", errText(err)); })
      .then(() => { card._sig = null; card._draw(); });
  }

  const STYLE = `
    .bps, .chg { list-style: none; margin: 0 0 8px; padding: 0; }
    .bp { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); border-left: 5px solid #1E88E5; }
    .bp.good { border-left-color: #43A047; } .bp.watch { border-left-color: #FB8C00; } .bp.bad { border-left-color: #E53935; } .bp.info { border-left-color: #9E9E9E; }
    .bpb .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; margin: 2px 6px 2px 0; }
    .bph { line-height: 1.35; } .bpw { margin: 4px 0 2px; line-height: 1.4; } .bpb { margin-top: 6px; }
    .bpv { float: right; border-radius: 10px; padding: 1px 8px; font-size: .8em; font-weight: 700; color: #fff; background: #9E9E9E; }
    .bpv.good { background: #43A047; } .bpv.watch { background: #FB8C00; } .bpv.bad { background: #E53935; }
    .chg li { padding: 4px 0; border-bottom: 1px solid var(--divider-color); } .chg li.watch { color: #E65100; }
    .sg { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; margin-bottom: 6px; } .sgr { display: contents; }
    .sgr span { color: var(--secondary-text-color); } .sgr b { text-align: right; font-variant-numeric: tabular-nums; }
    .fc { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); }
    .fc .go { border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; margin: 2px 6px 2px 0; }
    .add { border-radius: 10px; padding: 8px 10px; margin: 6px 0; background: var(--secondary-background-color); border-left: 5px solid var(--dcm-accent, #0097E0); }
    .add .imp { display: inline-block; border: 1px solid var(--dcm-accent, #0097E0); border-radius: 8px; padding: 4px 10px; color: var(--dcm-accent, #0097E0); text-decoration: none; font-weight: 600; }
    .fcv { margin-bottom: 6px; line-height: 1.4; } .fc .note { background: none; padding: 0; margin: 6px 0; }
  `;

  Object.assign(P, { control: { T, EXCLUSIVE, SINGLE, GUIDE, CATALOG, importUrl, catalog, STYLE, conflicts, model, level, curveOwner, wouldTurnOff, render, ownerNote, click, forecast } });
  if (window.__dcmEffBoot) window.__dcmEffBoot();
})();
