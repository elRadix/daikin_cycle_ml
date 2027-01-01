"""Alert texts, Italian (#543). Same keys and placeholders as _en / _nl / _fr."""
from __future__ import annotations

LEVELS = {
    "info": "Nessuna azione richiesta",
    "watch": "Da osservare",
    "act": "Azione richiesta",
}

WORDS = {"see": "Vedi:", "or": " · o ", "test": "TEST"}

CARDS = {"eff": "scheda Efficienza", "daily": "scheda Riepilogo giornaliero"}
TABS = {
    "eff": {"live": "Live", "today": "Oggi", "eff": "Efficienza", "curve": "Curva", "advice": "Consigli", "control": "Controllo"},
    "daily": {"today": "Oggi", "overview": "Panoramica", "quality": "Qualità", "cycles": "Cicli",
              "duration": "Durata", "events": "Eventi"},
}
GRAPHS = {
    "water": "Temperature acqua", "compressor": "Compressore", "hydraulics": "Portata e ΔT",
    "comfort": "Comfort", "strip": "Resistenza ausiliaria e sbrinamento", "balance": "Bilancio termico",
}

P1P2_SOURCE_STALE = {
    "title": "Sorgente P1/P2 non disponibile in Home Assistant",
    "what": "Le misure P1/P2 selezionate non sono disponibili in Home Assistant.",
    "what_plain": "Le misure P1/P2 selezionate non sono disponibili in Home Assistant.",
    "todo": "Controlla la disponibilità MQTT del bridge selezionato e che i suoi sensori trasmettano misure in Home Assistant. Questo avviso non indica che la pompa di calore si sia fermata.",
}

ALERTS = {
    "pendulum_hourly": {
        "title": "Molti avvii in quest'ora",
        "what": "{cph} avvii del compressore nell'ultima ora (il tuo limite: {target_cph}).",
        "what_plain": "Molti avvii del compressore nell'ultima ora.",
        "todo": "Con clima mite la potenza minima della pompa di calore può superare il fabbisogno della casa: un po' di accensioni e spegnimenti è normale, anche dopo una produzione di acqua calda o uno sbrinamento. Se continua, apri tutte le valvole dei radiatori e dei circuiti a pavimento; se le stanze sono più calde del necessario, abbassa lo spostamento della curva climatica di 1–2 °C sul comando Daikin o nell'app Onecta.",
    },
    "pendulum_daily": {
        "title": "Molti cicli oggi",
        "what": "{cycles_today} cicli oggi (il tuo limite: {target_cpd}).",
        "what_plain": "Molti cicli oggi.",
        "todo": "Cicli lunghi e regolari sono i più efficienti. Se succede ogni giorno, apri tutte le valvole dei radiatori e dei circuiti a pavimento; se le stanze sono più calde del necessario, abbassa lo spostamento della curva climatica di 1–2 °C, altrimenti chiedi al tuo installatore.",
    },
    "short_run": {
        "title": "Ciclo breve",
        "what": "Il compressore ha funzionato {duration_min} min, meno di {threshold_min} min.",
        "what_plain": "Il compressore si è fermato dopo un ciclo breve.",
        "todo": "Un ciclo breve dopo una produzione di acqua calda, intorno a uno sbrinamento o con clima mite è normale. Solo se si ripetono: segui il consiglio dell'avviso «Cicli brevi ripetuti».",
    },
    "short_cycling_pattern": {
        "title": "Cicli brevi ripetuti",
        "what": "{min_cycles} o più cicli brevi in {window_min} min.",
        "what_plain": "Diversi cicli brevi in poco tempo.",
        "todo": "Si tratta di funzionamento a cicli brevi: costa efficienza e usura il compressore. Apri tutte le valvole dei radiatori e dei circuiti a pavimento e, se le stanze sono più calde del necessario, abbassa lo spostamento della curva climatica di 1–2 °C; se dura diversi giorni, chiedi al tuo installatore.",
    },
    "short_off": {
        "title": "Pausa breve tra due cicli",
        "what": "Il compressore è ripartito dopo {off_min} min (meno di {threshold_min} min).",
        "what_plain": "Il compressore è ripartito dopo una breve pausa.",
        "todo": "La pompa di calore protegge il compressore con una propria pausa minima: spesso è un passaggio tra riscaldamento e acqua calda o uno sbrinamento. Solo se succede spesso insieme a cicli brevi, guarda il grafico del compressore.",
    },
    "ml_anomaly": {
        "title": "Comportamento insolito",
        "what": "Questo ciclo si è comportato in modo diverso dal solito per la tua pompa di calore a {outdoor} °C esterni.",
        "what_plain": "Questo ciclo si è comportato in modo diverso dal solito per la tua pompa di calore con questo clima.",
        "todo": "Spesso spiegato da un'impostazione modificata, dall'acqua calda, da uno sbrinamento o da un cambio improvviso del meteo. Se si ripete per diversi giorni senza un motivo del genere, guarda i grafici o chiedi al tuo installatore.",
    },
    "setpoint_osc": {
        "what_threshold": "La soglia di avviso è di {threshold} variazioni.",
        "title": "Il setpoint di mandata cambia continuamente",
        "what": "Il setpoint della temperatura di mandata è cambiato {osc_count} volte in {window_min} min.",
        "what_plain": "Il setpoint della temperatura di mandata cambia spesso.",
        "todo": "Di solito innocuo: la curva climatica sposta il setpoint di un grado quando la temperatura esterna oscilla intorno a un gradino, o il comando lo regola in base alla temperatura interna. Se un'app o un'automazione di Home Assistant modifica il setpoint o lo spostamento, falla intervenire meno spesso.",
    },
    "cop_degradation": {
        "title": "COP più basso della settimana scorsa",
        "what": "Il COP è variato del {week_pct} % rispetto alla settimana scorsa a parità di temperatura esterna.",
        "what_plain": "Il COP è più basso della settimana scorsa a parità di temperatura esterna.",
        "todo": "Tieni l'unità esterna libera da foglie e neve (non raschiare mai il ghiaccio dalle alette: l'unità sbrina da sola) e controlla che la curva climatica o la temperatura interna non siano state alzate. Se il calo dura due settimane o il ghiaccio resta sull'unità, chiedi al tuo installatore.",
    },
    "defrost_excessive": {
        "title": "Molti sbrinamenti",
        "what": "{count_7d} sbrinamenti negli ultimi 7 giorni.",
        "what_count": "È stata superata la soglia settimanale di {threshold}.",
        "what_warm": "In {warm_days} giorni ci sono stati più di {warm_day_events} sbrinamenti con una temperatura esterna media in funzionamento di almeno {warm_c} °C.",
        "what_plain": "Sono stati segnalati sbrinamenti frequenti negli ultimi 7 giorni.",
        "todo": "Sbrinamenti frequenti sono normali con tempo umido tra circa −5 e +7 °C, ma non a 10 °C o più. Togli neve e foglie dall'unità, assicurati che l'acqua di sbrinamento defluisca e che l'aria fredda non venga riaspirata dall'unità (non raschiare mai il ghiaccio). Se il ghiaccio resta sull'unità o se continua, chiedi al tuo installatore.",
    },
    "buh_excessive": {
        "title": "Resistenza ausiliaria usata spesso",
        "what": "La resistenza ausiliaria era in funzione durante {buh_count_7d} cicli negli ultimi 7 giorni, una grande parte del tempo di funzionamento.",
        "what_plain": "La resistenza ausiliaria era in funzione per una grande parte del tempo di funzionamento negli ultimi 7 giorni.",
        "todo": "Normale con freddo intenso, per la disinfezione settimanale del serbatoio e con l'acqua calda «potente»; altrimenti costa elettricità, perché la pompa di calore produce diversi kWh di calore con 1 kWh. Controlla sul comando Daikin o nell'app Onecta se c'è un errore o una modalità di emergenza; altrimenti, e se continua, chiedi al tuo installatore di controllare le impostazioni della resistenza ausiliaria.",
    },
    "source_stale": {
        "title": "Nessun dato da ESPAltherma",
        "what": "Nessun aggiornamento da {age_s} s. Cicli, COP e avvisi sono in pausa.",
        "what_plain": "ESPAltherma non invia più dati. Cicli, COP e avvisi sono in pausa.",
        "todo": "La pompa di calore continua a riscaldare normalmente; solo il monitoraggio è in pausa, e un breve riavvio dell'ESP di solito si risolve da solo. Se dura, controlla che il modulo ESPAltherma sia alimentato e connesso al Wi-Fi, e che il suo collegamento MQTT o ESPHome in Home Assistant funzioni.",
    },
    "cop_physically_impossible": {
        "title": "Valore di COP impossibile",
        "what": "{count} valore/i di COP fisicamente impossibili sono stati ignorati oggi.",
        "what_plain": "Valori di COP fisicamente impossibili sono stati ignorati oggi.",
        "todo": "Di solito un contatore di energia che misura troppo poco (solo l'unità interna misurata, una fase mancante, kW letti come W) o un valore di portata errato. Controlla il contatore nelle opzioni dell'integrazione (Dispositivo); un valore isolato all'avvio o all'arresto può essere ignorato.",
    },
    "missing_attributes": {
        "title": "Valori mancanti dalla sorgente",
        "what": "{missing_count} valore/i non vengono inviati: {missing_list}.",
        "what_plain": "Alcuni valori non vengono inviati da ESPAltherma o dal bridge P1/P2.",
        "todo": "Il rilevamento continua dove può. Per tutte le funzioni: ESPAltherma, abilita questi valori nella tua definizione e riprogramma il modulo; bridge P1/P2, associali tramite Riconfigura.",
    },
    "dhw_pendulum": {
        "title": "Il serbatoio dell'acqua calda si riscalda spesso",
        "what": "{dhw_cph} riscaldamenti dell'acqua calda nell'ultima ora (limite {target_cph}).",
        "what_plain": "Molti riscaldamenti dell'acqua calda nell'ultima ora.",
        "todo": "Diversi riscaldamenti in un'ora sono normali mentre si usa acqua calda (docce, bagno). Se succede senza un grande consumo, chiedi al tuo installatore di controllare l'isteresi di riscaldamento del serbatoio e la modalità acqua calda.",
    },
    "high_cycle_rate": {
        "title": "Moltissimi avvii in quest'ora",
        "what": "{cph} avvii nell'ultima ora, molto sopra il tuo obiettivo di {target_cph}.",
        "what_plain": "Moltissimi avvii nell'ultima ora.",
        "todo": "Molti più avvii del tuo limite costano efficienza e usurano il compressore. Controlla che le valvole dei radiatori e dei circuiti a pavimento siano aperte e che nessun termostato o automazione accenda e spenga la pompa di calore; se continua, chiedi al tuo installatore.",
    },
    "cop_vs_datasheet_low": {
        "title": "COP inferiore alla scheda tecnica",
        "what": "Il COP si discosta del {pct_diff} % dal valore della scheda tecnica ({cop_expected}) con questo clima.",
        "what_plain": "Il COP è inferiore al valore della scheda tecnica con questo clima.",
        "todo": "Spesso un effetto di misura: con basso fabbisogno di calore la differenza di temperatura è piccola, e il tuo contatore può includere il circolatore e l'elettronica. Se resta basso anche con clima più freddo, chiedi al tuo installatore di controllare l'unità.",
    },
    "db_retention_warning": {
        "title": "Pulizia del database non attiva",
        "what": "{stale_alerts} vecchi avvisi e {stale_cycles} vecchi cicli non sono stati eliminati.",
        "what_plain": "Vecchi avvisi e vecchi cicli non sono stati eliminati.",
        "todo": "La pulizia notturna (03:00) non è stata eseguita. Controlla che la pulizia sia abilitata nelle opzioni dell'integrazione e riavvia Home Assistant; se si ripresenta, cerca gli errori di Daikin Cycle ML nel log.",
    },
    "kmeans_retrain_stale": {
        "title": "Apprendimento in pausa",
        "what": "L'apprendimento settimanale dei tuoi cicli non è riuscito da {hours_since_ok} h.",
        "what_plain": "L'apprendimento settimanale dei tuoi cicli non è riuscito.",
        "todo": "Nessuna azione richiesta se la tua pompa di calore ha avuto pochi cicli di recente. Altrimenti, riavvia Home Assistant.",
    },
    "energy_daily_anomaly": {
        "title": "Consumo elevato oggi",
        "what": "Il consumo di oggi ({today_el_kwh} kWh) supera di molto la tua giornata abituale ({baseline_el_mean} kWh).",
        "what_plain": "Il consumo di oggi supera di molto la tua giornata abituale.",
        "todo": "Spesso una giornata fredda, una temperatura interna più alta, più acqua calda o la resistenza ausiliaria. Se nulla di questo si applica, guarda i grafici di oggi.",
    },
    "blueprint_manual_change": {
        "title": "Modificato a mano mentre un blueprint controlla",
        "what": "{entity} è stato modificato a mano ({old} → {new}) mentre l'automazione {automation} lo controlla.",
        "what_plain": "Un'impostazione controllata da un blueprint è stata modificata a mano.",
        "todo": "Il blueprint può annullarla al prossimo passo e il suo giudizio non è più affidabile. Modifica invece le impostazioni del blueprint (Impostazioni > Automazioni), oppure disattiva l'automazione finché controlli tu la pompa di calore.",
    },
    "blueprint_hunting": {
        "title": "Il blueprint annulla di continuo le sue modifiche",
        "what": "L'automazione {automation} annulla di continuo le proprie modifiche ({count} volte negli ultimi uno o due giorni).",
        "what_plain": "Un blueprint annulla di continuo le proprie modifiche.",
        "todo": "La stanza ha bisogno di più tempo per reagire di quanto il blueprint le conceda. Aumenta l'attesa o il tempo minimo di accensione / spegnimento, oppure allarga la banda morta o l'isteresi; i valori consigliati sono sul sensore di controllo.",
        "todo_tuned": "Daikin Cycle ML ha allargato le impostazioni che consiglia per questa automazione: {tuned}. Con \"Usa le impostazioni della casa\" attivo, il blueprint le usa dalla prossima esecuzione; altrimenti premi Sincronizza nella scheda Efficienza → Controllo.",
    },
}

# Titles of the two messages built outside build_rich_alert
# (status_report.build_cop_low_message / build_stooklijn_message).
OTHER_TITLES = {"cop_low": "COP di oggi basso", "stooklijn_advies": "Consiglio curva climatica"}

KMEANS_REASONS = {
    "too_few": "Non ancora abbastanza cicli per l'apprendimento. Nessuna azione richiesta: l'apprendimento riprende da solo.",
    "fetch_failed": "Non è stato possibile leggere il database. Riavvia Home Assistant; se si ripresenta, consulta il log.",
    "kmeans_failed": "La fase di apprendimento non è riuscita. Segnalalo su GitHub (Daikin Cycle ML issues).",
    "no_db": "Il database dell'integrazione non è caricato. Riavvia Home Assistant.",
    None: "L'apprendimento settimanale non è stato eseguito. Riavvia Home Assistant.",
}

# #625: names of the settings a hunting blueprint gets wider
TUNED_NAMES = {'cooldown_h': ('attesa', 'h'), 'deadband_k': ('banda morta', 'K'), 'hysteresis_k': ('isteresi', 'K'), 'min_on_min': ('accensione minima', 'min'), 'min_off_min': ('spegnimento minimo', 'min'), 'guard_hysteresis_k': ('isteresi', 'K'), 'guard_min_hold_min': ('attesa minima', 'min')}
