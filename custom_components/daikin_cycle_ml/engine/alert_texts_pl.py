"""Alert texts, Polish. Same keys and placeholders as the English catalog."""
from __future__ import annotations

LEVELS = {
    "info": "Nie trzeba nic robić",
    "watch": "Obserwuj sytuację",
    "act": "Wymagane działanie",
}

WORDS = {"see": "Zobacz:", "or": " · lub ", "test": "TEST"}

CARDS = {"eff": "Karta Sprawność", "daily": "Karta Podsumowanie dnia"}
TABS = {
    "eff": {"live": "Na żywo", "today": "Dzisiaj", "eff": "Sprawność", "curve": "Krzywa", "advice": "Zalecenia", "control": "Sterowanie"},
    "daily": {"today": "Dzisiaj", "overview": "Przegląd", "quality": "Jakość", "cycles": "Cykle",
              "duration": "Czas trwania", "events": "Zdarzenia"},
}
GRAPHS = {
    "water": "Temperatury wody", "compressor": "Sprężarka", "hydraulics": "Przepływ i ΔT",
    "comfort": "Komfort", "strip": "Grzałka wspomagająca i odszranianie", "balance": "Bilans cieplny",
}

P1P2_SOURCE_STALE = {
    "title": "Źródło P1/P2 jest niedostępne w Home Assistant",
    "what": "Wybrane pomiary P1/P2 są niedostępne w Home Assistant.",
    "what_plain": "Wybrane pomiary P1/P2 są niedostępne w Home Assistant.",
    "todo": "Sprawdź, czy mostek MQTT jest dostępny i czy jego czujniki przesyłają odczyty do Home Assistant. Alert dotyczy dostępności pomiarów.",
}

ALERTS = {
    "pendulum_hourly": {
        "title": "Dużo uruchomień w tej godzinie",
        "what": "Liczba uruchomień sprężarki w ostatniej godzinie: {cph} (Twój limit: {target_cph}).",
        "what_plain": "Sprężarka uruchamiała się wiele razy w ostatniej godzinie.",
        "todo": "Przy łagodnej pogodzie minimalna moc pompy ciepła może przekraczać zapotrzebowanie budynku. Okresowe włączanie i wyłączanie jest wtedy normalne, podobnie jak po podgrzewaniu CWU lub odszranianiu. Jeśli sytuacja się utrzymuje, upewnij się, że zawory grzejników i pętle ogrzewania podłogowego są otwarte. Jeśli w pomieszczeniach jest za ciepło, obniż przesunięcie krzywej grzewczej o 1–2 °C w sterowniku Daikin lub aplikacji Onecta.",
    },
    "pendulum_daily": {
        "title": "Dużo cykli dzisiaj",
        "what": "Liczba dzisiejszych cykli: {cycles_today} (Twój limit: {target_cpd}).",
        "what_plain": "Pompa ciepła wykonała dziś wiele cykli.",
        "todo": "Długie cykle ze stabilną pracą są najbardziej efektywne. Jeśli sytuacja powtarza się codziennie, otwórz zawory grzejników i pętle ogrzewania podłogowego. Gdy w pomieszczeniach jest za ciepło, obniż przesunięcie krzywej grzewczej o 1–2 °C. W przeciwnym razie skontaktuj się z instalatorem.",
    },
    "short_run": {
        "title": "Krótki cykl",
        "what": "Sprężarka pracowała przez {duration_min} min, czyli krócej niż {threshold_min} min.",
        "what_plain": "Sprężarka wyłączyła się po krótkim cyklu.",
        "todo": "Krótki cykl po podgrzewaniu CWU, w okolicy odszraniania lub przy łagodnej pogodzie jest normalny. Jeśli takie cykle się powtarzają, sprawdź zalecenia w alercie „Powtarzające się krótkie cykle”.",
    },
    "short_cycling_pattern": {
        "title": "Powtarzające się krótkie cykle",
        "what": "Co najmniej {min_cycles} krótkich cykli w ciągu {window_min} min.",
        "what_plain": "Kilka krótkich cykli w krótkim czasie.",
        "todo": "To taktowanie. Obniża sprawność i przyspiesza zużycie sprężarki. Otwórz zawory grzejników i pętle ogrzewania podłogowego. Jeśli w pomieszczeniach jest za ciepło, obniż przesunięcie krzywej grzewczej o 1–2 °C. Gdy sytuacja trwa kilka dni, skontaktuj się z instalatorem.",
    },
    "short_off": {
        "title": "Krótki postój między cyklami",
        "what": "Sprężarka uruchomiła się ponownie po {off_min} min, czyli przed upływem {threshold_min} min.",
        "what_plain": "Sprężarka uruchomiła się ponownie po krótkim postoju.",
        "todo": "Pompa ciepła chroni sprężarkę, zachowując własny minimalny czas postoju. Krótką przerwę często wyjaśnia przełączenie między ogrzewaniem a CWU lub odszranianie. Jeśli regularnie występuje razem z krótkimi cyklami, sprawdź wykres sprężarki.",
    },
    "ml_anomaly": {
        "title": "Nietypowe zachowanie",
        "what": "Ten cykl różnił się od typowej pracy pompy ciepła przy temperaturze zewnętrznej {outdoor} °C.",
        "what_plain": "Ten cykl różnił się od typowej pracy pompy ciepła przy takiej pogodzie.",
        "todo": "Przyczyną często jest zmiana ustawień, podgrzewanie CWU, odszranianie lub gwałtowna zmiana pogody. Jeśli sytuacja powtarza się przez kilka dni bez takiej przyczyny, sprawdź wykresy lub skontaktuj się z instalatorem.",
    },
    "setpoint_osc": {
        "what_threshold": "Próg powiadomienia wynosi {threshold} zmian.",
        "title": "Częste zmiany zadanej temperatury zasilania",
        "what": "Zadana temperatura zasilania zmieniła się {osc_count} razy w ciągu {window_min} min.",
        "what_plain": "Zadana temperatura zasilania często się zmienia.",
        "todo": "Zwykle nie wymaga to interwencji. Krzywa grzewcza może zmieniać nastawę o stopień przy temperaturze zewnętrznej wahającej się wokół progu. Sterownik może też korygować ją na podstawie temperatury w pomieszczeniu. Jeśli aplikacja lub automatyzacja Home Assistant zmienia nastawę albo przesunięcie, zmniejsz częstotliwość tych zmian.",
    },
    "cop_degradation": {
        "title": "COP niższy niż w zeszłym tygodniu",
        "what": "Zmiana COP względem zeszłego tygodnia przy tej samej temperaturze zewnętrznej: {week_pct} %.",
        "what_plain": "COP jest niższy niż w zeszłym tygodniu przy tej samej temperaturze zewnętrznej.",
        "todo": "Usuń liście i śnieg z otoczenia jednostki zewnętrznej. Jednostka odszrania się sama, więc nie zeskrobuj lodu z lamel. Sprawdź, czy nie podniesiono krzywej grzewczej lub temperatury w pomieszczeniu. Jeśli spadek utrzymuje się przez dwa tygodnie lub lód nadal zalega, skontaktuj się z instalatorem.",
    },
    "defrost_excessive": {
        "title": "Częste odszranianie",
        "what": "Liczba odszraniań w ostatnich 7 dniach: {count_7d}.",
        "what_count": "Przekroczono tygodniowy limit: {threshold}.",
        "what_warm": "Liczba dni, w których było więcej odszraniań niż {warm_day_events}, chociaż średnia temperatura zewnętrzna podczas pracy wynosiła co najmniej {warm_c} °C: {warm_days}.",
        "what_plain": "W ostatnich 7 dniach zgłoszono częste odszranianie.",
        "todo": "Częste odszranianie jest typowe przy wilgotnej pogodzie między ok. −5 a +7 °C. Przy 10 °C i więcej powinno występować rzadziej. Usuń śnieg i liście z otoczenia jednostki. Zapewnij odpływ wody i sprawdź, czy zimne powietrze nie wraca do wlotu. Nie zeskrobuj lodu. Jeśli lód zostaje na jednostce lub sytuacja się powtarza, skontaktuj się z instalatorem.",
    },
    "buh_excessive": {
        "title": "Częsta praca grzałki wspomagającej",
        "what": "W ostatnich 7 dniach grzałka działała podczas {buh_count_7d} cykli i zajmowała znaczną część czasu pracy.",
        "what_plain": "W ostatnich 7 dniach grzałka działała przez znaczną część czasu pracy.",
        "todo": "To normalne podczas silnych mrozów, cotygodniowej dezynfekcji zasobnika i intensywnego podgrzewania CWU. W innych warunkach zwiększa zużycie prądu, ponieważ pompa ciepła wytwarza kilka kWh ciepła z 1 kWh prądu. Sprawdź w sterowniku Daikin lub aplikacji Onecta, czy widać błąd lub tryb awaryjny. Jeśli sytuacja się utrzymuje mimo braku błędów, poproś instalatora o sprawdzenie ustawień grzałki.",
    },
    "source_stale": {
        "title": "Brak danych z ESPAltherma",
        "what": "Od {age_s} s nie ma nowych danych. Wstrzymano wykrywanie cykli, obliczanie COP i alerty.",
        "what_plain": "ESPAltherma przestała wysyłać dane. Wstrzymano wykrywanie cykli, obliczanie COP i alerty.",
        "todo": "Przerwa dotyczy monitorowania. Pompa ciepła może nadal normalnie ogrzewać, a krótki restart ESP zwykle ustępuje samoistnie. Jeśli przerwa trwa dłużej, sprawdź zasilanie ESPAltherma, Wi-Fi oraz połączenie MQTT lub ESPHome w Home Assistant.",
    },
    "cop_physically_impossible": {
        "title": "Niemożliwa wartość COP",
        "what": "Pominięto dziś {count} odczytów COP przekraczających granice fizyczne.",
        "what_plain": "Pominięto dziś odczyty COP przekraczające granice fizyczne.",
        "todo": "Przyczyną jest zwykle zaniżony pomiar mocy (pomiar samej jednostki wewnętrznej, brak fazy lub odczyt kW jako W) albo błędny przepływ. Sprawdź licznik mocy w opcjach integracji, w sekcji Urządzenie. Pojedynczy nietypowy odczyt przy starcie lub zatrzymaniu można pominąć.",
    },
    "missing_attributes": {
        "title": "Brak wartości w źródle danych pompy ciepła",
        "what": "Liczba brakujących wartości: {missing_count}. Brakuje: {missing_list}.",
        "what_plain": "ESPAltherma lub mostek P1/P2 nie wysyła części wartości.",
        "todo": "Wykrywanie nadal działa w zakresie dostępnym dla odbieranych danych. Jeśli używasz ESPAltherma, włącz te wartości w definicji i ponownie wgraj oprogramowanie. Jeśli używasz mostka P1/P2, przypisz wartości w kroku zmiany konfiguracji.",
    },
    "dhw_pendulum": {
        "title": "Częste podgrzewanie CWU",
        "what": "Liczba cykli dogrzewania CWU w ostatniej godzinie: {dhw_cph} (limit: {target_cph}).",
        "what_plain": "W ostatniej godzinie wielokrotnie dogrzewano CWU.",
        "todo": "Kilka cykli dogrzewania w godzinę jest normalne podczas korzystania z ciepłej wody, na przykład przy kąpieli. Jeśli zdarza się przy małym zużyciu, poproś instalatora o sprawdzenie histerezy dogrzewania zasobnika i trybu CWU.",
    },
    "high_cycle_rate": {
        "title": "Bardzo dużo uruchomień w tej godzinie",
        "what": "Liczba uruchomień w ostatniej godzinie: {cph}. To znacznie powyżej docelowej wartości {target_cph}.",
        "what_plain": "Liczba uruchomień w ostatniej godzinie była bardzo duża.",
        "todo": "Częste uruchomienia obniżają sprawność i przyspieszają zużycie sprężarki. Sprawdź, czy zawory grzejników i pętle ogrzewania podłogowego są otwarte oraz czy termostat lub automatyzacja nie włącza i nie wyłącza pompy. Jeśli sytuacja się utrzymuje, skontaktuj się z instalatorem.",
    },
    "cop_vs_datasheet_low": {
        "title": "COP poniżej wartości z karty katalogowej",
        "what": "COP odbiega o {pct_diff} % od wartości z karty katalogowej ({cop_expected}) dla tej pogody.",
        "what_plain": "COP dla tej pogody jest poniżej wartości z karty katalogowej.",
        "todo": "Często wynika to ze sposobu pomiaru. Przy małym zapotrzebowaniu na ciepło różnica temperatur jest niewielka, a licznik może obejmować pompę obiegową i elektronikę. Jeśli COP pozostaje niski także w chłodniejsze dni, poproś instalatora o sprawdzenie urządzenia.",
    },
    "db_retention_warning": {
        "title": "Czyszczenie bazy danych nie działa",
        "what": "Liczba nieusuniętych starych wpisów: {stale_alerts} alertów i {stale_cycles} cykli.",
        "what_plain": "Stare alerty i cykle nie zostały usunięte.",
        "todo": "Nocne czyszczenie bazy o 03:00 nie zostało wykonane. Upewnij się, że jest włączone w opcjach integracji, i uruchom ponownie Home Assistant. Jeśli problem wróci, sprawdź dziennik pod kątem błędów Daikin Cycle ML.",
    },
    "kmeans_retrain_stale": {
        "title": "Uczenie wstrzymane",
        "what": "Cotygodniowe uczenie wzorców cykli nie zakończyło się od {hours_since_ok} godz.",
        "what_plain": "Cotygodniowe uczenie wzorców cykli nie zostało ukończone.",
        "todo": "Jeśli pompa ciepła wykonała ostatnio niewiele cykli, poczekaj na kolejne dane. W przeciwnym razie uruchom ponownie Home Assistant.",
    },
    "energy_daily_anomaly": {
        "title": "Wysokie zużycie prądu dzisiaj",
        "what": "Dzisiejsze zużycie prądu ({today_el_kwh} kWh) jest znacznie wyższe od typowego dziennego zużycia ({baseline_el_mean} kWh).",
        "what_plain": "Dzisiejsze zużycie prądu jest znacznie wyższe niż zazwyczaj.",
        "todo": "Przyczyną często jest zimny dzień, wyższa zadana temperatura w pomieszczeniu, większe zużycie CWU lub praca grzałki. Jeśli żadna z tych przyczyn nie pasuje, sprawdź dzisiejsze wykresy.",
    },
    "blueprint_manual_change": {
        "title": "Ręczna zmiana nastawy sterowanej przez automatyzację",
        "what": "Encję {entity} zmieniono ręcznie ({old} → {new}), choć steruje nią automatyzacja {automation}.",
        "what_plain": "Zmieniono ręcznie nastawę sterowaną przez automatyzację z szablonu.",
        "todo": "Automatyzacja może cofnąć zmianę przy kolejnym uruchomieniu, a jej ocena straci wiarygodność. Zmień ustawienia automatyzacji w Home Assistant lub wyłącz ją na czas ręcznego sterowania pompą ciepła.",
    },
    "blueprint_hunting": {
        "title": "Automatyzacja wielokrotnie cofa własne zmiany",
        "what": "Automatyzacja {automation} wielokrotnie cofa własne zmiany (liczba zmian w ciągu ostatniego dnia lub dwóch: {count}).",
        "what_plain": "Automatyzacja z szablonu wielokrotnie cofa własne zmiany.",
        "todo": "Temperatura w pomieszczeniu potrzebuje więcej czasu na reakcję. Wydłuż przerwę między zmianami lub minimalny czas pracy albo postoju. Możesz też zwiększyć strefę nieczułości lub histerezę. Sugerowane wartości znajdziesz na czujniku sterowania.",
        "todo_tuned": "Daikin Cycle ML zwiększył zalecane wartości dla tej automatyzacji: {tuned}. Jeśli włączono opcję „Użyj ustawień budynku”, automatyzacja użyje ich przy następnym uruchomieniu. W przeciwnym razie wybierz „Zastosuj ustawienia profilu budynku” na karcie Sprawność → Sterowanie.",
    },
}


# Titles of the two messages built outside build_rich_alert
# (status_report.build_cop_low_message / build_stooklijn_message).
OTHER_TITLES = {"cop_low": "Niski dzienny COP", "stooklijn_advies": "Zalecenie dla krzywej grzewczej"}

KMEANS_REASONS = {
    "too_few": "Za mało cykli do uczenia. Proces wznowi się sam po zebraniu danych.",
    "fetch_failed": "Nie udało się odczytać bazy danych. Uruchom Home Assistant ponownie. Jeśli problem wróci, sprawdź dziennik.",
    "kmeans_failed": "Uczenie nie powiodło się. Zgłoś problem w repozytorium Daikin Cycle ML na GitHubie.",
    "no_db": "Baza danych integracji nie została wczytana. Uruchom Home Assistant ponownie.",
    None: "Cotygodniowe uczenie nie zostało wykonane. Uruchom Home Assistant ponownie.",
}

# #625: names of the settings a hunting blueprint gets wider
TUNED_NAMES = {
    "cooldown_h": ("przerwa między zmianami", "h"),
    "deadband_k": ("strefa nieczułości", "K"),
    "hysteresis_k": ("histereza", "K"),
    "min_on_min": ("minimalny czas pracy", "min"),
    "min_off_min": ("minimalny czas postoju", "min"),
    "guard_hysteresis_k": ("histereza", "K"),
    "guard_min_hold_min": ("minimalny czas utrzymania nastawy", "min"),
}
