"""Alert texts, German. Same keys and placeholders as _en / _nl / _fr / _it."""
from __future__ import annotations

LEVELS = {
    "info": "Kein Handlungsbedarf",
    "watch": "Im Auge behalten",
    "act": "Handlung erforderlich",
}

WORDS = {"see": "Siehe:", "or": " · oder ", "test": "TEST"}

CARDS = {"eff": "Effizienz-Karte", "daily": "Tageszusammenfassung-Karte"}
TABS = {
    "eff": {"live": "Live", "today": "Heute", "eff": "Effizienz", "curve": "Heizkurve", "advice": "Empfehlung", "control": "Steuerung"},
    "daily": {"today": "Heute", "overview": "Übersicht", "quality": "Qualität", "cycles": "Takte",
              "duration": "Dauer", "events": "Ereignisse"},
}
GRAPHS = {
    "water": "Wassertemperaturen", "compressor": "Verdichter", "hydraulics": "Durchfluss und ΔT",
    "comfort": "Komfort", "strip": "Heizstab und Abtauung", "balance": "Wärmebilanz",
}

P1P2_SOURCE_STALE = {
    "title": "P1/P2-Quelle in Home Assistant nicht verfügbar",
    "what": "Die ausgewählten P1/P2-Messwerte sind in Home Assistant als nicht verfügbar markiert.",
    "what_plain": "Die ausgewählten P1/P2-Messwerte sind in Home Assistant als nicht verfügbar markiert.",
    "todo": "Prüfe die MQTT-Verfügbarkeit der ausgewählten Bridge und ob ihre Sensoren in Home Assistant Werte melden. Dieser Hinweis bedeutet nicht, dass die Wärmepumpe stehen geblieben ist.",
}

ALERTS = {
    "pendulum_hourly": {
        "title": "Viele Starts in dieser Stunde",
        "what": "{cph} Verdichterstarts in der letzten Stunde (dein Limit: {target_cph}).",
        "what_plain": "Viele Verdichterstarts in der letzten Stunde.",
        "todo": "Bei mildem Wetter kann die kleinste Leistung der Wärmepumpe über dem Bedarf des Hauses liegen. Etwas Ein- und Ausschalten ist dann normal, auch nach Warmwasser oder einer Abtauung. Hält es an, öffne alle Heizkörperventile und Fußbodenheizkreise. Sind die Räume wärmer als nötig, senke die Parallelverschiebung der witterungsgeführten Heizkurve am Daikin-Regler oder in der Onecta-App um 1–2 °C.",
    },
    "pendulum_daily": {
        "title": "Viele Takte heute",
        "what": "{cycles_today} Takte heute (dein Limit: {target_cpd}).",
        "what_plain": "Viele Takte heute.",
        "todo": "Lange, gleichmäßige Läufe sind am effizientesten. Passiert das jeden Tag, öffne alle Heizkörperventile und Fußbodenheizkreise. Sind die Räume wärmer als nötig, senke die Parallelverschiebung der witterungsgeführten Heizkurve um 1–2 °C, sonst frage deinen Installateur.",
    },
    "short_run": {
        "title": "Kurzer Lauf",
        "what": "Der Verdichter lief {duration_min} min, kürzer als {threshold_min} min.",
        "what_plain": "Der Verdichter hat nach einem kurzen Lauf gestoppt.",
        "todo": "Ein kurzer Lauf nach Warmwasser, rund um eine Abtauung oder bei mildem Wetter ist normal. Erst wenn sie sich häufen, folge der Empfehlung des Hinweises „Wiederholte kurze Läufe“.",
    },
    "short_cycling_pattern": {
        "title": "Wiederholte kurze Läufe",
        "what": "{min_cycles} oder mehr kurze Läufe innerhalb von {window_min} min.",
        "what_plain": "Mehrere kurze Läufe in kurzer Zeit.",
        "todo": "Das ist Takten: Es kostet Effizienz und verschleißt den Verdichter. Öffne alle Heizkörperventile und Fußbodenheizkreise. Sind die Räume wärmer als nötig, senke die Parallelverschiebung der witterungsgeführten Heizkurve um 1–2 °C. Hält es über Tage an, frage deinen Installateur.",
    },
    "short_off": {
        "title": "Kurze Pause zwischen Läufen",
        "what": "Der Verdichter startete nach {off_min} min wieder (weniger als {threshold_min} min).",
        "what_plain": "Der Verdichter startete nach einer kurzen Pause wieder.",
        "todo": "Die Wärmepumpe schützt ihren Verdichter mit einer eigenen Mindestpause. Oft ist das ein Wechsel zwischen Heizen und Warmwasser oder eine Abtauung. Nur wenn es häufig zusammen mit kurzen Läufen auftritt, sieh dir das Verdichter-Diagramm an.",
    },
    "ml_anomaly": {
        "title": "Ungewöhnliches Verhalten",
        "what": "Dieser Lauf verhielt sich anders, als es deine Wärmepumpe bei {outdoor} °C außen üblicherweise tut.",
        "what_plain": "Dieser Lauf verhielt sich anders, als es deine Wärmepumpe bei diesem Wetter üblicherweise tut.",
        "todo": "Oft erklärt durch eine geänderte Einstellung, Warmwasser, eine Abtauung oder einen plötzlichen Wetterumschwung. Wiederholt es sich mehrere Tage ohne solchen Grund, sieh dir die Diagramme an oder frage deinen Installateur.",
    },
    "setpoint_osc": {
        "what_threshold": "Die Meldeschwelle liegt bei {threshold} Änderungen.",
        "title": "Vorlaufsollwert ändert sich ständig",
        "what": "Der Vorlaufsollwert hat sich in {window_min} min {osc_count}-mal geändert.",
        "what_plain": "Der Vorlaufsollwert ändert sich häufig.",
        "todo": "Meist harmlos: Die witterungsgeführte Heizkurve verschiebt den Sollwert um ein Grad, wenn die Außentemperatur um eine Stufe pendelt, oder der Regler passt ihn an die Raumtemperatur an. Ändert eine App oder eine Home-Assistant-Automation den Sollwert oder die Verschiebung, lass sie seltener ändern.",
    },
    "cop_degradation": {
        "title": "COP niedriger als letzte Woche",
        "what": "Der COP hat sich bei gleicher Außentemperatur um {week_pct} % gegenüber letzter Woche verändert.",
        "what_plain": "Der COP ist bei gleicher Außentemperatur niedriger als letzte Woche.",
        "todo": "Halte das Außengerät frei von Laub und Schnee (nie Eis von den Lamellen kratzen: Das Gerät taut selbst ab) und prüfe, ob die Heizkurve oder die Raumtemperatur angehoben wurde. Hält der Rückgang zwei Wochen an oder bleibt Eis auf dem Gerät, frage deinen Installateur.",
    },
    "defrost_excessive": {
        "title": "Viele Abtauungen",
        "what": "{count_7d} Abtauungen in den letzten 7 Tagen.",
        "what_count": "Der Wochengrenzwert von {threshold} wurde überschritten.",
        "what_warm": "An {warm_days} Tagen gab es mehr als {warm_day_events} Abtauungen, obwohl die Außentemperatur während des Betriebs im Mittel bei mindestens {warm_c} °C lag.",
        "what_plain": "In den letzten 7 Tagen wurde häufiges Abtauen gemeldet.",
        "todo": "Häufiges Abtauen ist bei feuchtem Wetter zwischen etwa −5 und +7 °C normal, nicht aber ab 10 °C. Halte Schnee und Laub vom Gerät fern, sorge dafür, dass Tauwasser ablaufen kann und die kalte Luft nicht ins Gerät zurückströmt (nie Eis abkratzen). Bleibt Eis auf dem Gerät oder hält es an, frage deinen Installateur.",
    },
    "buh_excessive": {
        "title": "Heizstab oft in Betrieb",
        "what": "Der Heizstab war in den letzten 7 Tagen bei {buh_count_7d} Läufen an, für einen großen Teil der Laufzeit.",
        "what_plain": "Der Heizstab war in den letzten 7 Tagen für einen großen Teil der Laufzeit an.",
        "todo": "Normal an sehr kalten Tagen, bei der wöchentlichen Legionellenschaltung des Speichers und bei leistungsstarkem Warmwasser. Sonst kostet es Strom, denn die Wärmepumpe macht aus 1 kWh Strom mehrere kWh Wärme. Prüfe am Daikin-Regler oder in der Onecta-App, ob ein Fehler oder Notbetrieb vorliegt. Ist das nicht der Fall und hält es an, lass deinen Installateur die Heizstab-Einstellungen prüfen.",
    },
    "source_stale": {
        "title": "Keine Daten von ESPAltherma",
        "what": "Seit {age_s} s keine Aktualisierung. Takte, COP und Hinweise sind pausiert.",
        "what_plain": "ESPAltherma sendet keine Daten mehr. Takte, COP und Hinweise sind pausiert.",
        "todo": "Die Wärmepumpe heizt normal weiter, nur die Überwachung ist pausiert. Ein kurzer Neustart des ESP erledigt sich meist von selbst. Hält es an, prüfe, ob das ESPAltherma-Gerät Strom und WLAN hat und ob seine MQTT- oder ESPHome-Verbindung in Home Assistant funktioniert.",
    },
    "cop_physically_impossible": {
        "title": "Unmöglicher COP-Wert",
        "what": "Heute wurden {count} COP-Wert(e) ignoriert, die über dem physikalisch Möglichen liegen.",
        "what_plain": "Heute wurden COP-Werte ignoriert, die über dem physikalisch Möglichen liegen.",
        "todo": "Meist ein Stromzähler, der zu wenig misst (nur das Innengerät gemessen, eine fehlende Phase, kW als W gelesen) oder ein falscher Durchflusswert. Prüfe den Stromzähler in den Integrationsoptionen (Gerät). Ein einzelner Wert beim Start oder Stopp kann ignoriert werden.",
    },
    "missing_attributes": {
        "title": "Werte fehlen in der Wärmepumpenquelle",
        "what": "{missing_count} Wert(e) werden nicht gesendet: {missing_list}.",
        "what_plain": "Einige Werte werden von ESPAltherma oder der P1/P2-Bridge nicht gesendet.",
        "todo": "Die Erkennung arbeitet weiter, wo sie kann. Für alle Funktionen: Bei ESPAltherma diese Werte in deiner Definition aktivieren und neu flashen. Bei der P1/P2-Bridge sie über Neu konfigurieren zuordnen.",
    },
    "dhw_pendulum": {
        "title": "Warmwasser wird oft nachgeheizt",
        "what": "{dhw_cph} Warmwasser-Nachheizungen in der letzten Stunde (Limit {target_cph}).",
        "what_plain": "Viele Warmwasser-Nachheizungen in der letzten Stunde.",
        "todo": "Mehrere Nachheizungen pro Stunde sind normal, während Warmwasser genutzt wird (Duschen, ein Bad). Passiert es ohne viel Warmwasserverbrauch, lass deinen Installateur die Schalthysterese des Speichers und den Warmwassermodus prüfen.",
    },
    "high_cycle_rate": {
        "title": "Sehr viele Starts in dieser Stunde",
        "what": "{cph} Starts in der letzten Stunde, deutlich über deinem Ziel von {target_cph}.",
        "what_plain": "Sehr viele Starts in der letzten Stunde.",
        "todo": "Weit mehr Starts als dein Limit kosten Effizienz und verschleißen den Verdichter. Prüfe, ob Heizkörperventile und Fußbodenheizkreise offen sind und kein Thermostat und keine Automation die Wärmepumpe ein- und ausschaltet. Hält es an, frage deinen Installateur.",
    },
    "cop_vs_datasheet_low": {
        "title": "COP unter Datenblatt",
        "what": "Der COP weicht {pct_diff} % vom Datenblattwert ({cop_expected}) für dieses Wetter ab.",
        "what_plain": "Der COP liegt für dieses Wetter unter dem Datenblattwert.",
        "todo": "Oft ein Messeffekt: Bei geringem Wärmebedarf ist die Temperaturdifferenz klein, und dein Zähler misst eventuell Umwälzpumpe und Regelplatine mit. Bleibt er auch an kälteren Tagen niedrig, lass deinen Installateur das Gerät prüfen.",
    },
    "db_retention_warning": {
        "title": "Datenbankbereinigung läuft nicht",
        "what": "{stale_alerts} alte Hinweise und {stale_cycles} alte Takte wurden nicht entfernt.",
        "what_plain": "Alte Hinweise und Takte wurden nicht entfernt.",
        "todo": "Die nächtliche Bereinigung (03:00) ist nicht gelaufen. Prüfe, ob die Bereinigung in den Integrationsoptionen eingeschaltet ist, und starte Home Assistant neu. Tritt es wieder auf, suche im Protokoll nach Fehlern von Daikin Cycle ML.",
    },
    "kmeans_retrain_stale": {
        "title": "Lernen pausiert",
        "what": "Das wöchentliche Lernen deiner Laufmuster ist seit {hours_since_ok} h nicht abgeschlossen.",
        "what_plain": "Das wöchentliche Lernen deiner Laufmuster ist nicht abgeschlossen.",
        "todo": "Kein Handlungsbedarf, wenn deine Wärmepumpe zuletzt wenige Läufe hatte. Sonst starte Home Assistant neu.",
    },
    "energy_daily_anomaly": {
        "title": "Hoher Stromverbrauch heute",
        "what": "Der heutige Stromverbrauch ({today_el_kwh} kWh) liegt weit über deinem üblichen Tag ({baseline_el_mean} kWh).",
        "what_plain": "Der heutige Stromverbrauch liegt weit über deinem üblichen Tag.",
        "todo": "Oft ein kalter Tag, eine höher eingestellte Raumtemperatur, zusätzliches Warmwasser oder der Heizstab. Trifft nichts davon zu, sieh dir die heutigen Diagramme an.",
    },
    "blueprint_manual_change": {
        "title": "Von Hand geändert, während ein Blueprint steuert",
        "what": "{entity} wurde von Hand geändert ({old} → {new}), während die Automation {automation} es steuert.",
        "what_plain": "Eine Einstellung, die ein Blueprint steuert, wurde von Hand geändert.",
        "todo": "Der Blueprint macht die Änderung beim nächsten Schritt eventuell rückgängig, und seine Bewertung ist nicht mehr zuverlässig. Ändere stattdessen die Einstellungen des Blueprints (Einstellungen > Automationen) oder schalte die Automation aus, solange du die Wärmepumpe selbst steuerst.",
    },
    "blueprint_hunting": {
        "title": "Blueprint macht sich ständig rückgängig",
        "what": "Die Automation {automation} macht ihre eigenen Änderungen immer wieder rückgängig ({count}-mal in den letzten ein bis zwei Tagen).",
        "what_plain": "Ein Blueprint macht seine eigenen Änderungen immer wieder rückgängig.",
        "todo": "Der Raum braucht mehr Zeit zum Reagieren, als der Blueprint ihm lässt. Erhöhe seine Wartezeit oder die minimale Ein-/Auszeit oder vergrößere seine Totzone oder Hysterese. Die vorgeschlagenen Werte stehen am Steuerungssensor.",
        "todo_tuned": "Daikin Cycle ML hat die vorgeschlagenen Einstellungen für diese Automation erweitert: {tuned}. Mit „Haus-Einstellungen verwenden“ übernimmt der Blueprint sie ab dem nächsten Lauf. Sonst tippe in der Effizienz-Karte → Steuerung auf Synchronisieren.",
    },
}

# Titles of the two messages built outside build_rich_alert
# (status_report.build_cop_low_message / build_stooklijn_message).
OTHER_TITLES = {"cop_low": "Niedriger Tages-COP", "stooklijn_advies": "Heizkurvenempfehlung"}

KMEANS_REASONS = {
    "too_few": "Noch nicht genug Läufe zum Lernen. Kein Handlungsbedarf: Das Lernen läuft von selbst weiter.",
    "fetch_failed": "Die Datenbank konnte nicht gelesen werden. Starte Home Assistant neu. Tritt es wieder auf, prüfe das Protokoll.",
    "kmeans_failed": "Der Lernschritt ist fehlgeschlagen. Bitte melde es auf GitHub (Issues von Daikin Cycle ML).",
    "no_db": "Die Datenbank der Integration ist nicht geladen. Starte Home Assistant neu.",
    None: "Das wöchentliche Lernen ist nicht gelaufen. Starte Home Assistant neu.",
}

# Names of the settings a hunting blueprint gets wider
TUNED_NAMES = {'cooldown_h': ('Wartezeit', 'h'), 'deadband_k': ('Totzone', 'K'), 'hysteresis_k': ('Hysterese', 'K'), 'min_on_min': ('minimale Laufzeit', 'min'), 'min_off_min': ('minimale Pausenzeit', 'min'), 'guard_hysteresis_k': ('Hysterese', 'K'), 'guard_min_hold_min': ('minimale Haltezeit', 'min')}
