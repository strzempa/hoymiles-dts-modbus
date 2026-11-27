# hoymiles2mqtt — falownik Hoymiles HIT w Home Assistant

Dodatek (add-on) do Home Assistant OS, który czyta falownik **Hoymiles
HIT-10L-G3** przez stick **DTS-WL-G3** (Modbus TCP, port 502) i publikuje
pomiary do MQTT. Home Assistant tworzy encje sam (MQTT Discovery) — nic nie
trzeba wpisywać do `configuration.yaml`.

Rozmowę z falownikiem robi `hoymiles_hit.py` (ten sam moduł co w
[HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor)), a `hoymiles2mqtt.py`
spłaszcza wynik `read_live()`, integruje moc do kWh i wysyła to do brokera.
Dodatek **tylko czyta** — nie zapisuje żadnego rejestru.

## Zawartość katalogu

| Plik | Rola |
| --- | --- |
| `hoymiles2mqtt.py` | most Modbus → MQTT, discovery, liczniki energii, pętla z ponawianiem |
| `hoymiles_hit.py` | moduł Modbus: mapa rejestrów, `ModbusTCP`, `resolve_host` |
| `hoymiles_forecast_ha.py` | prognoza PV: Open-Meteo + kalibracja na realnej produkcji; historia godzinowa w `/data` |
| `tariff_g13.py` | strefy G13 (dni robocze, święta, lato/zima) i cena poboru brutto ze stawek w opcjach |
| `config.yaml` | metadane i opcje dodatku HA |
| `Dockerfile`, `build.yaml`, `run.sh` | obraz dodatku (obraz bazowy per architektura), jego start (pobiera dane Mosquitto z Supervisora) |
| `hoymiles2mqtt.service` | alternatywa: unit systemd, gdy chcesz to uruchamiać na zwykłym Linuksie |

## Ważne, zanim zaczniesz

**Stick obsługuje jednego klienta Modbus.** Jeśli falownik czyta już coś innego
(logger, monitor, S-Miles Toolkit), wyłącz to przed startem dodatku — inaczej oba
procesy dostaną ucięte odpowiedzi.

Dodatek liczy energię od momentu uruchomienia (falownik nie udostępnia liczników kWh).

## Krok 1 — broker MQTT (Mosquitto)

1. HA → **Ustawienia → Dodatki → Sklep dodatków** → wyszukaj **Mosquitto broker** → **Zainstaluj**.
2. Włącz **Uruchamiaj przy starcie** i **Watchdog**, kliknij **Uruchom**. Domyślna konfiguracja
   wystarcza — dodatek Hoymiles dostanie login od Supervisora automatycznie.
3. **Ustawienia → Urządzenia i usługi**: HA sam wykryje integrację **MQTT** — kliknij
   **Konfiguruj** i potwierdź (używa danych z dodatku Mosquitto).

## Krok 2 — dodaj repozytorium dodatków

**Ustawienia → Dodatki → Sklep dodatków** → menu **⋮** → **Repozytoria** → dodaj
`https://github.com/strzempa/hoymiles-dts-modbus` → Zamknij.

## Krok 3 — zainstaluj i skonfiguruj dodatek

1. W sklepie dodatków pojawi się sekcja z repozytorium i pozycją **Hoymiles HIT to MQTT**
   (jeśli nie: **⋮ → Sprawdź aktualizacje**).
2. **Zainstaluj** (pierwsza instalacja buduje obraz — minutę lub dwie na Raspberry Pi).
3. Zakładka **Konfiguracja**:

   | Opcja | Znaczenie |
   | --- | --- |
   | `host` | `auto` = szukanie po numerze seryjnym (ARP, potem skan podsieci). Jeśli masz rezerwację DHCP dla sticka, wpisz jego IP — start będzie natychmiastowy. |
   | `serial` | numer seryjny falownika (S/N z tabliczki albo z dziennika dodatku); gdy podany, znaleziony host jest potwierdzany po S/N. Puste = pierwszy znaleziony falownik SunSpec. |
   | `interval` | co ile sekund odczyt; 10 s to dobry kompromis (stick odpowiada ~1 s na 2 transakcje) |
   | `device_name` | nazwa urządzenia w HA |
   | `base_topic` | stan idzie na `hoymiles/state`, dostępność na `hoymiles/availability` |
   | `log_level` | `debug` wypisuje każdy odczyt; potem wróć do `info` |
   | `mqtt_override` | zostaw `enabled: false` — dane brokera przychodzą z Supervisora. Włącz tylko, gdy broker jest poza HA. |

4. Zakładka **Informacje**: włącz **Uruchamiaj przy starcie** i **Watchdog**, kliknij **Uruchom**.
5. Zakładka **Dziennik** — powinno być:

   ```
   INFO Pobieram dane brokera MQTT z Supervisora (dodatek Mosquitto)
   INFO połączono z brokerem core-mosquitto:1883
   INFO falownik pod 192.168.1.50:502
   INFO opublikowano discovery dla 54 encji
   ```

   Jeśli zamiast tego jest `inverter not at ... -- searching the network`, skrypt
   skanuje podsieć (do minuty). Gdy stick w ogóle nie odpowiada, dostaniesz ten sam
   komunikat o braku falownika, a dodatek będzie próbował dalej co 15 s → 5 min.

## Krok 4 — sprawdź encje

**Ustawienia → Urządzenia i usługi → MQTT → 1 urządzenie** → **Falownik Hoymiles HIT**.
Zobaczysz około 55 encji; najważniejsze:

| Encja | Co to jest |
| --- | --- |
| `sensor.hoymiles_hit_pv_power` | moc PV łącznie (0x00BF) oraz `pv1/pv2/pv3_power` per MPPT |
| `sensor.hoymiles_hit_battery_soc` | SOC baterii (%) |
| `sensor.hoymiles_hit_battery_power` | moc baterii DC: **dodatnia = rozładowanie, ujemna = ładowanie** |
| `sensor.hoymiles_hit_battery_charge_power` / `_discharge_power` | to samo rozbite na dwa nieujemne sygnały (wygodne do kart i automatyzacji) |
| `sensor.hoymiles_hit_load_power` | zużycie domu, moc czynna (√(S²−Q²), jak w S-Miles) |
| `sensor.hoymiles_hit_ac_output_power` | moc wyjściowa falownika (suma faz) |
| `sensor.hoymiles_hit_grid_power` | sieć, **wyliczana** = AC out − zużycie; dodatnia = oddawanie. Do tego `grid_export_power` / `grid_import_power`. |
| `sensor.hoymiles_hit_efficiency` | sprawność PV→AC (%) |
| `sensor.hoymiles_hit_*_energy` | liczniki kWh (`total_increasing`) — patrz krok 5 |
| diagnostyczne | napięcia/prądy faz i MPPT, moc bierna, częstotliwości, temperatury, stan falownika, limit mocy, adres IP, licznik błędów |

Kiedy falownik nie odpowiada 3 razy z rzędu, dodatek publikuje `offline` i encje
przechodzą w **niedostępne** zamiast pokazywać stare wartości. Po 6 błędach szuka
falownika od nowa (nowy adres z DHCP, restart sticka).

Podgląd surowych danych: **Ustawienia → Urządzenia i usługi → MQTT → Konfiguruj →
Nasłuchuj tematu** `hoymiles/state` (płaski JSON, to z niego biorą się encje)
albo `hoymiles/live` (pełny słownik z `read_live()` jak w `--json`).

## Krok 5 — Energy Dashboard

Falownik nie ma rejestrów energii (albo ich nie znamy), więc dodatek sam
integruje moc do kWh metodą trapezów (co próbkę, przerwy > 2 min nie są
zasypywane). Liczniki są zapisywane
w `/data` dodatku i przeżywają restart. Ponieważ mają `state_class:
total_increasing`, HA sam robi z nich statystyki godzinowe.

**Ustawienia → Panele → Energia** (lub *Ustawienia → Energia*):

| Sekcja | Encja |
| --- | --- |
| **Sieć elektryczna → Zużycie z sieci** | `sensor.hoymiles_hit_grid_import_energy` |
| **Sieć elektryczna → Zwrót do sieci** | `sensor.hoymiles_hit_grid_export_energy` |
| **Panele słoneczne → Produkcja** | `sensor.hoymiles_hit_pv_energy` |
| **Magazyn energii → Energia do baterii** | `sensor.hoymiles_hit_battery_charge_energy` |
| **Magazyn energii → Energia z baterii** | `sensor.hoymiles_hit_battery_discharge_energy` |

Po dodaniu poczekaj do pełnej godziny — Energy Dashboard rysuje słupki
z statystyk godzinowych, więc pierwsze dane pojawią się po ~1 h. Encja
`load_energy` nie jest potrzebna w panelu (HA liczy zużycie sam z bilansu), ale
jest dostępna do własnych wykresów.

Dwie uwagi o dokładności, przeniesione z komentarzy w `hoymiles_hit.py`:
sieć jest **wyliczana**, nie mierzona, więc import/eksport dziedziczą błąd
z pomiaru zużycia; SOC jest oznaczony w kodzie jako tentative.

## Krok 6 (opcjonalnie) — karta na dashboardzie

```yaml
type: vertical-stack
cards:
  - type: gauge
    entity: sensor.hoymiles_hit_battery_soc
    name: Bateria
    min: 0
    max: 100
    severity: { green: 60, yellow: 30, red: 0 }
  - type: entities
    title: Falownik Hoymiles
    entities:
      - sensor.hoymiles_hit_pv_power
      - sensor.hoymiles_hit_load_power
      - sensor.hoymiles_hit_grid_power
      - sensor.hoymiles_hit_battery_power
      - sensor.hoymiles_hit_efficiency
      - sensor.hoymiles_hit_temp_heatsink
  - type: history-graph
    hours_to_show: 24
    entities:
      - sensor.hoymiles_hit_pv_power
      - sensor.hoymiles_hit_load_power
```

Jeszcze lepiej wygląda to w karcie **Power Flow Card Plus** (HACS) — podaj jej
`pv_power`, `load_power`, `grid_power` i `battery_power`; znaki są zgodne
z jej konwencją (bateria: + rozładowanie, sieć: + eksport → w karcie ustaw
`invert` odpowiednio).

## Krok 7 — prognoza produkcji (opcjonalnie)

Włącz `forecast.enabled` i wpisz współrzędne instalacji (`forecast.lat` / `forecast.lon`).
Dodatek pobiera z Open-Meteo nasłonecznienie godzinowe (7 dni wstecz + 2 do przodu),
dopasowuje „waty na W/m²” do tego, co dach naprawdę wyprodukował, i mnoży przez prognozę.
Historię produkcji zbiera sam w `/data/hoymiles2mqtt_hours.json`, więc prognoza
nabiera trafności po kilku słonecznych dniach. Odświeża co 30 min i publikuje na
`hoymiles/forecast` oraz jako sensory: `Prognoza PV dziś`, `Prognoza PV do końca dnia`,
`Prognoza PV jutro`, `Prognoza nadwyżki dziś`, `Okno nadwyżki dziś` (+ kalibracja i R² w diagnostyce).

## Krok 8 — koszty (G13) i przychód z net-billingu (RCE)

**Pobór.** Dodatek publikuje `Cena poboru` (zł/kWh brutto) zależną od strefy
G13 i `Strefa taryfy G13`. Stawki w opcjach dodatku (`tariff_g13`) to suma
składników zmiennych netto z faktury — domyślne wartości to przykład (Tauron G13, 2026):

| Strefa | Godziny (dni robocze) | netto zł/kWh | brutto |
| --- | --- | --- | --- |
| szczyt przedpołudniowy | 7–13 | 0,7336 | **0,902** |
| szczyt popołudniowy | 19–22 (IV–IX) / 16–21 (X–III) | 1,2130 | **1,492** |
| pozostałe godziny | reszta + soboty, niedziele, święta | 0,5069 | **0,624** |

Opłaty stałe (handlowa 25,61 + mocowa 10,31 + abonament 4,56 + przesyłowa
stała 10,86 = 51,34 netto → **63,15 zł/mies.**) nie zależą od zużycia i nie są
w cenie za kWh. Wpisz stawki ze swojej faktury i aktualizuj je po zmianie cennika.

W **Ustawienia → Panele → Energia → Sieć elektryczna → ołówek** →
„Śledzenie kosztów” → **Użyj encji z bieżącą ceną** → `sensor.hoymiles_hit_import_price`.

**Zwrot do sieci.** W net-billingu depozyt = energia oddana × RCE (rynkowa
cena godzinowa z PSE; RCEm na fakturze to jej miesięczna średnia). Zainstaluj
z HACS integrację **RCE PSE** (repozytorium `Lewa-Reka/ha-rce-pse`):
HACS → wyszukaj „RCE PSE” → Pobierz → restart HA → **Dodaj integrację → RCE PSE**;
w opcjach ustaw jednostkę **PLN/kWh**. Potem w tym samym oknie sieci:
„Śledzenie zwrotu” → **Użyj encji z bieżącą ceną** → `sensor.rce_pse_cena`.


---

## Alternatywa: zwykły Linux / Mac + systemd zamiast dodatku

Most można uruchomić poza HAOS (dowolny Linux / macOS), skrypt działa samodzielnie:

```
pip3 install paho-mqtt            # jedyna zależność poza biblioteką standardową
python3 hoymiles2mqtt.py --once   # jeden odczyt, JSON stanu, bez MQTT — test
python3 hoymiles2mqtt.py --mqtt-host homeassistant.local --mqtt-user mqtt --mqtt-password '***' \
    --state-file ~/.local/share/hoymiles2mqtt_energy.json --interval 10
```

W HA musisz wtedy założyć użytkownika MQTT: **Ustawienia → Osoby → Użytkownicy → Dodaj**
(np. `mqtt`, bez uprawnień administratora) — Mosquitto z HA akceptuje konta HA.
Broker musi być osiągalny z zewnątrz, czyli port 1883 na `homeassistant.local`
(dodatek Mosquitto domyślnie go wystawia).

Linux, systemd (plik `hoymiles2mqtt.service` jest w tym katalogu):

```
sudo mkdir -p /opt/hoymiles2mqtt && sudo cp hoymiles2mqtt.py hoymiles_hit.py hoymiles_forecast_ha.py tariff_g13.py /opt/hoymiles2mqtt/
sudo cp hoymiles2mqtt.service /etc/systemd/system/
sudo nano /etc/systemd/system/hoymiles2mqtt.service     # wpisz MQTT_HOST / MQTT_USER / MQTT_PASSWORD
sudo systemctl daemon-reload
sudo systemctl enable --now hoymiles2mqtt
journalctl -u hoymiles2mqtt -f
```

Docker (dowolny host):

```
docker build --build-arg BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.20 -t hoymiles2mqtt .
docker run -d --name hoymiles2mqtt --restart unless-stopped --network host \
  -e MQTT_HOST=homeassistant.local -e MQTT_USER=mqtt -e MQTT_PASSWORD='***' \
  -e HOYMILES_HOST=auto -e POLL_INTERVAL=10 -v hoymiles2mqtt-data:/data \
  --entrypoint python3 hoymiles2mqtt /app/hoymiles2mqtt.py
```

(`run.sh` z bashio działa tylko pod Supervisorem HA, stąd `--entrypoint python3` i zmienne
środowiskowe podane wprost.)

## Rozwiązywanie problemów

| Objaw | Co sprawdzić |
| --- | --- |
| `Brak brokera MQTT` w dzienniku | dodatek Mosquitto nie działa albo nie jest zainstalowany |
| encje `niedostępne`, w dzienniku `timeout (fc=4 ...)` | drugi klient Modbus (logger, S-Miles Toolkit, monitor w terminalu) — zostaw jeden; albo stick po restarcie: odczekaj 2 min |
| `could not find an inverter with serial ...` | stick offline lub w innej podsieci niż HA; w opcjach wpisz `host` na sztywno i zrób rezerwację DHCP |
| encje są, ale bez wartości | *Nasłuchuj tematu* `hoymiles/state` — jeśli JSON przychodzi, przeładuj integrację MQTT |
| liczniki kWh skoczyły / chcesz wyzerować | zatrzymaj dodatek, usuń `/data/hoymiles2mqtt_energy.json` (przez SSH: `ls /mnt/data/supervisor/addons/data/local_hoymiles2mqtt/`), uruchom; w Energy Dashboard HA ignoruje spadek licznika (`total_increasing`) |
| chcesz zmienić nazwy encji | rób to w HA (ikona ołówka przy encji) — `unique_id` jest stałe, więc zmiany przeżyją restarty |
