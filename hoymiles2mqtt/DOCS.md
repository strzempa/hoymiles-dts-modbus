🇵🇱 [Polski](#polski) | 🇬🇧 [English](#english)

<a id="polski"></a>

## 🇵🇱 Polski

# hoymiles2mqtt — falownik Hoymiles HIT w Home Assistant

Dodatek (add-on) do Home Assistant OS, który czyta falownik **Hoymiles
HIT-10L-G3** przez stick **DTS-WL-G3** (Modbus TCP, port 502) i publikuje
pomiary do MQTT. Home Assistant tworzy encje sam (MQTT Discovery) — nic nie
trzeba wpisywać do `configuration.yaml`.

Rozmowę z falownikiem robi `hoymiles_hit.py` (ten sam moduł co w
[HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor)), a `hoymiles2mqtt.py`
spłaszcza wynik `read_live()`, integruje moc do kWh i wysyła to do brokera.
Od wersji **1.2.0** dodatek także **steruje baterią**: wykonuje komendy z MQTT `hoymiles/ems/set` (tryb, progi SOC, moce) i tworzy w HA encje *select* „Tryb EMS” i *number* dla progów i mocy. Jest jedynym klientem sticka, więc evcc, Node-RED czy skrypty sterują przez MQTT, a nie własnym Modbusem. Opis tematów i komend: sekcja „Sterowanie baterią przez MQTT” w [README.pl.md](../README.pl.md). Opcja `ems.write: false` = sam odczyt.

## Zawartość katalogu

| Plik | Rola |
| --- | --- |
| `hoymiles2mqtt.py` | most Modbus → MQTT, discovery, liczniki energii, pętla z ponawianiem |
| `hoymiles_hit.py` | moduł Modbus: mapa rejestrów, `ModbusTCP`, `resolve_host` |
| `hoymiles_ems.py` | zapis ustawień EMS: presety, walidacja, zapis FC16 + odczyt kontrolny; też CLI `hoymiles-ems` |
| `hoymiles_forecast_ha.py` | prognoza PV: Open-Meteo + kalibracja na realnej produkcji; historia godzinowa w `/data` |
| `tariff_g13.py` | strefy G13 (dni robocze, święta, lato/zima) i cena poboru brutto ze stawek w opcjach |
| `config.yaml` | metadane i opcje dodatku HA |
| `Dockerfile`, `build.yaml`, `run.sh` | obraz dodatku (obraz bazowy per architektura), jego start (pobiera dane Mosquitto z Supervisora) |
| `hoymiles2mqtt.service` | alternatywa: unit systemd, gdy chcesz to uruchamiać na zwykłym Linuksie |
| `Dockerfile.standalone` | obraz bez Home Assistant (patrz `docker-compose.yml` i `.env.example` w katalogu głównym) |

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
   | `hosts` | opcjonalna kolejność adresów sticka, np. `["192.168.1.50=kabel", "192.168.1.51=wifi"]` (stick ma osobne IP po kablu i po Wi-Fi). Wygrywa pierwszy, który odpowie, potem szukanie jak przy `auto`; z adresu niższego dodatek co ~5 min wraca na wyższy. Etykieta używanego adresu: encja „Połączenie falownika”. |
   | `interval` | co ile sekund odczyt; 10 s to dobry kompromis (stick odpowiada ~1 s na 2 transakcje) |
   | `device_name` | nazwa urządzenia w HA |
   | `base_topic` | stan idzie na `hoymiles/state`, dostępność na `hoymiles/availability` |
   | `log_level` | `debug` wypisuje każdy odczyt; potem wróć do `info` |
   | `mqtt_override` | zostaw `enabled: false` — dane brokera przychodzą z Supervisora. Włącz tylko, gdy broker jest poza HA. |
   | `ems.write` | `true` = wykonuj komendy z `<baza>/ems/set` i pokaż encje select/number; `false` = tylko odczyt ustawień |
   | `ems.read_every` | co który cykl czytać ustawienia EMS (domyślnie 30 × 10 s = 5 min; 0 = nigdy) |
   | `ems.rated_power_w` | moc znamionowa falownika = 100 % rejestrów mocy (HIT-10L: 10000) |
   | `ems.min_soc` | podłoga SOC dla presetów `normal` i `discharge` |
   | `ems.charge_power_w` / `ems.discharge_power_w` | domyślna moc presetów `charge` / `discharge` |
   | `ems.allow_any_register` | pozwól na surowy zapis poza 306–311 / 4300–4472 |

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

Najprościej Dockerem: `cp .env.example .env`, popraw broker i adres sticka, `docker compose up -d --build` (pliki w katalogu głównym repozytorium). Bez Dockera most też działa poza HAOS (dowolny Linux / macOS), skrypt jest samodzielny:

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

---

<a id="english"></a>

## 🇬🇧 English

# hoymiles2mqtt — Hoymiles HIT inverter in Home Assistant

A Home Assistant OS add-on that reads the **Hoymiles HIT-10L-G3** inverter through the **DTS-WL-G3** stick (Modbus TCP, port 502) and publishes the measurements to MQTT. Home Assistant creates the entities by itself (MQTT Discovery) — nothing goes into `configuration.yaml`.

Talking to the inverter is done by `hoymiles_hit.py` (the same module as in [HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor)); `hoymiles2mqtt.py` flattens the result of `read_live()`, integrates power into kWh and sends it to the broker. Since **1.2.0** the add-on also **controls the battery**: it executes commands from MQTT `hoymiles/ems/set` (mode, SOC thresholds, power) and creates a *select* "Tryb EMS" and *number* entities in HA. It is the stick's only client, so evcc, Node-RED or scripts control it through MQTT, not their own Modbus. Topics and commands: "Battery control over MQTT" in the [README](../README.md). `ems.write: false` = read-only.

```mermaid
flowchart LR
    STICK["DTS-WL-G3 :502"] -->|"FC03 / FC04, every 10 s"| A["hoymiles2mqtt"]
    A -->|"hoymiles/state, hoymiles/live"| MQTT[("Mosquitto")]
    A -->|"homeassistant/…/config (discovery)"| MQTT
    A -->|"hoymiles/availability"| MQTT
    A -->|"hoymiles/forecast (optional)"| MQTT
    MQTT --> HA["Home Assistant entities + Energy dashboard"]
    OM["Open-Meteo"] -.->|"irradiance (optional)"| A
```

### Files

| File | Role |
| --- | --- |
| `hoymiles2mqtt.py` | Modbus → MQTT bridge, discovery, energy counters, retry loop |
| `hoymiles_hit.py` | Modbus module: register map, `ModbusTCP`, `resolve_host` |
| `hoymiles_ems.py` | EMS writes: presets, validation, FC16 write + read-back; also the `hoymiles-ems` CLI |
| `hoymiles_forecast_ha.py` | PV forecast: Open-Meteo + calibration on real production; hourly history in `/data` |
| `tariff_g13.py` | G13 zones (working days, holidays, summer/winter) and gross import price from the rates in the options |
| `config.yaml` | add-on metadata and options |
| `Dockerfile`, `build.yaml`, `run.sh` | add-on image (base image per architecture) and start-up (gets the Mosquitto credentials from the Supervisor) |
| `hoymiles2mqtt.service` | alternative: systemd unit for a plain Linux box |
| `Dockerfile.standalone` | image without Home Assistant (see `docker-compose.yml` and `.env.example` in the repository root) |

### Before you start

**The stick serves one Modbus client.** If something else already reads the inverter (a logger, a monitor, S-Miles Toolkit), stop it before starting the add-on — otherwise both processes get truncated replies.

The add-on counts energy from the moment it starts (the inverter doesn't expose kWh counters).

### Step 1 — MQTT broker (Mosquitto)

1. HA → **Settings → Add-ons → Add-on store** → search **Mosquitto broker** → **Install**.
2. Enable **Start on boot** and **Watchdog**, click **Start**. The default configuration is fine — the Hoymiles add-on gets its login from the Supervisor automatically.
3. **Settings → Devices & services**: HA discovers the **MQTT** integration — click **Configure** and confirm (it uses the Mosquitto add-on's credentials).

### Step 2 — add the add-on repository

**Settings → Add-ons → Add-on store** → **⋮** menu → **Repositories** → add `https://github.com/strzempa/hoymiles-dts-modbus` → Close.

### Step 3 — install and configure

1. The store shows a section with this repository and **Hoymiles HIT to MQTT** (if not: **⋮ → Check for updates**).
2. **Install** (the first install builds the image — a minute or two on a Raspberry Pi).
3. **Configuration** tab:

   | Option | Meaning |
   | --- | --- |
   | `host` | `auto` = search by serial number (ARP, then subnet scan). With a DHCP reservation for the stick, enter its IP — start-up is instant. |
   | `serial` | inverter serial number (S/N from the nameplate or the add-on log); when set, the host found is confirmed by S/N. Empty = the first SunSpec inverter found. |
   | `hosts` | optional stick address priority, e.g. `["192.168.1.50=cable", "192.168.1.51=wifi"]` (the stick has separate IPs on Ethernet and Wi-Fi). The first one that answers wins, then the `auto` search; from a lower address the add-on returns to a higher one within ~5 min. The label in use: entity "Połączenie falownika". |
   | `interval` | read interval in seconds; 10 s is a good compromise (the stick answers ~1 s per 2 transactions) |
   | `device_name` | device name in HA |
   | `base_topic` | state goes to `hoymiles/state`, availability to `hoymiles/availability` |
   | `log_level` | `debug` prints every read; go back to `info` afterwards |
   | `mqtt_override` | leave `enabled: false` — broker credentials come from the Supervisor. Enable only for a broker outside HA. |
   | `ems.write` | `true` = execute commands from `<base>/ems/set` and expose select/number entities; `false` = only read the settings |
   | `ems.read_every` | read the EMS settings every N cycles (default 30 × 10 s = 5 min; 0 = never) |
   | `ems.rated_power_w` | inverter rated power = 100 % of the power registers (HIT-10L: 10000) |
   | `ems.min_soc` | SOC floor for the `normal` and `discharge` presets |
   | `ems.charge_power_w` / `ems.discharge_power_w` | default power of the `charge` / `discharge` presets |
   | `ems.allow_any_register` | allow raw writes outside 306–311 / 4300–4472 |

4. **Info** tab: enable **Start on boot** and **Watchdog**, click **Start**.
5. **Log** tab — you should see (messages are in Polish):

   ```
   INFO Pobieram dane brokera MQTT z Supervisora (dodatek Mosquitto)
   INFO połączono z brokerem core-mosquitto:1883
   INFO falownik pod 192.168.1.50:502
   INFO opublikowano discovery dla 54 encji
   ```

   If instead you see `inverter not at ... -- searching the network`, the script scans the subnet (up to a minute). If the stick doesn't answer at all you'll get the same "no inverter" message, and the add-on keeps retrying every 15 s → 5 min.

### Step 4 — check the entities

**Settings → Devices & services → MQTT → 1 device** → **Hoymiles HIT inverter**. About 55 entities; the most important:

| Entity | What it is |
| --- | --- |
| `sensor.hoymiles_hit_pv_power` | total PV power (0x00BF) plus `pv1/pv2/pv3_power` per MPPT |
| `sensor.hoymiles_hit_battery_soc` | battery SOC (%) |
| `sensor.hoymiles_hit_battery_power` | battery DC power: **positive = discharging, negative = charging** |
| `sensor.hoymiles_hit_battery_charge_power` / `_discharge_power` | the same split into two non-negative signals (handy for cards and automations) |
| `sensor.hoymiles_hit_load_power` | house load, active power (√(S²−Q²), as in S-Miles) |
| `sensor.hoymiles_hit_ac_output_power` | inverter output power (sum of phases) |
| `sensor.hoymiles_hit_grid_power` | grid, **computed** = AC out − load; positive = export. Plus `grid_export_power` / `grid_import_power`. |
| `sensor.hoymiles_hit_efficiency` | PV→AC efficiency (%) |
| `sensor.hoymiles_hit_*_energy` | kWh counters (`total_increasing`) — see step 5 |
| diagnostic | phase and MPPT voltages/currents, reactive power, frequencies, temperatures, inverter state, power limit, IP address, error counter |

When the inverter doesn't answer 3 times in a row the add-on publishes `offline` and the entities become **unavailable** instead of showing stale values. After 6 errors it searches for the inverter again (new DHCP address, stick restart).

Raw data: **Settings → Devices & services → MQTT → Configure → Listen to a topic** `hoymiles/state` (flat JSON, the entities come from it) or `hoymiles/live` (the full dictionary from `read_live()`, as with `--json`).

### Step 5 — Energy dashboard

The inverter has no energy registers (or we haven't found them), so the add-on integrates power into kWh itself (trapezoids per sample, gaps > 2 min are not bridged). The counters are stored in the add-on's `/data` and survive restarts. With `state_class: total_increasing` HA builds hourly statistics from them.

**Settings → Dashboards → Energy** (or *Settings → Energy*):

| Section | Entity |
| --- | --- |
| **Electricity grid → Grid consumption** | `sensor.hoymiles_hit_grid_import_energy` |
| **Electricity grid → Return to grid** | `sensor.hoymiles_hit_grid_export_energy` |
| **Solar panels → Production** | `sensor.hoymiles_hit_pv_energy` |
| **Home battery storage → Energy going in** | `sensor.hoymiles_hit_battery_charge_energy` |
| **Home battery storage → Energy coming out** | `sensor.hoymiles_hit_battery_discharge_energy` |

After adding them wait for the full hour — the Energy dashboard draws bars from hourly statistics, so the first data appears after ~1 h. `load_energy` isn't needed in the dashboard (HA computes consumption from the balance), but it's available for your own charts.

Two accuracy notes from the comments in `hoymiles_hit.py`: the grid is **computed**, not measured, so import/export inherit the error of the load measurement; SOC is marked as tentative in the code.

### Step 6 (optional) — dashboard card

```yaml
type: vertical-stack
cards:
  - type: gauge
    entity: sensor.hoymiles_hit_battery_soc
    name: Battery
    min: 0
    max: 100
    severity: { green: 60, yellow: 30, red: 0 }
  - type: entities
    title: Hoymiles inverter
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

It looks even better in **Power Flow Card Plus** (HACS) — give it `pv_power`, `load_power`, `grid_power` and `battery_power`; the signs match its convention (battery: + discharge, grid: + export → set `invert` in the card accordingly).

### Step 7 — production forecast (optional)

Enable `forecast.enabled` and enter the installation coordinates (`forecast.lat` / `forecast.lon`). The add-on fetches hourly irradiance from Open-Meteo (7 days back + 2 ahead), fits "watts per W/m²" to what the roof actually produced and multiplies it by the forecast. It collects production history itself in `/data/hoymiles2mqtt_hours.json`, so the forecast gets better after a few sunny days. It refreshes every 30 min and publishes to `hoymiles/forecast` and as sensors (PV forecast today, rest of today, tomorrow, surplus today, surplus window; calibration and R² as diagnostics).

### Step 8 — costs (G13) and net-billing income (RCE)

**Import.** The add-on publishes `Cena poboru` (import price, PLN/kWh gross) depending on the G13 zone, and `Strefa taryfy G13` (tariff zone). The rates in the add-on options (`tariff_g13`) are the sum of the variable net components from your bill — the defaults are an example (Tauron G13, 2026):

| Zone | Hours (working days) | net PLN/kWh | gross |
| --- | --- | --- | --- |
| morning peak | 7–13 | 0.7336 | **0.902** |
| afternoon peak | 19–22 (IV–IX) / 16–21 (X–III) | 1.2130 | **1.492** |
| other hours | the rest + Saturdays, Sundays, holidays | 0.5069 | **0.624** |

Fixed charges (trade 25.61 + capacity 10.31 + subscription 4.56 + fixed transmission 10.86 = 51.34 net → **63.15 PLN/month**) don't depend on consumption and aren't in the per-kWh price. Enter the rates from your bill and update them when the price list changes.

**Settings → Dashboards → Energy → Electricity grid → pencil** → "Cost tracking" → **Use an entity with the current price** → `sensor.hoymiles_hit_import_price`.

**Export.** In Polish net-billing the deposit = exported energy × RCE (PSE hourly market price; RCEm on the bill is its monthly average). Install the **RCE PSE** integration from HACS (repository `Lewa-Reka/ha-rce-pse`): HACS → search "RCE PSE" → Download → restart HA → **Add integration → RCE PSE**; set the unit to **PLN/kWh**. Then in the same grid dialog: "Compensation tracking" → **Use an entity with the current price** → `sensor.rce_pse_cena`.

### Alternative: plain Linux / Mac + systemd instead of the add-on

Easiest with Docker: `cp .env.example .env`, set the broker and the stick address, `docker compose up -d --build` (files in the repository root). Without Docker the bridge runs outside HAOS too (any Linux / macOS), the script is standalone:

```
pip3 install paho-mqtt            # the only dependency outside the standard library
python3 hoymiles2mqtt.py --once   # one read, state JSON, no MQTT — a test
python3 hoymiles2mqtt.py --mqtt-host homeassistant.local --mqtt-user mqtt --mqtt-password '***' \
    --state-file ~/.local/share/hoymiles2mqtt_energy.json --interval 10
```

In HA you then need an MQTT user: **Settings → People → Users → Add** (e.g. `mqtt`, not an administrator) — Mosquitto in HA accepts HA accounts. The broker must be reachable from outside, i.e. port 1883 on `homeassistant.local` (the Mosquitto add-on exposes it by default).

Linux, systemd (`hoymiles2mqtt.service` is in this directory):

```
sudo mkdir -p /opt/hoymiles2mqtt && sudo cp hoymiles2mqtt.py hoymiles_hit.py hoymiles_forecast_ha.py tariff_g13.py /opt/hoymiles2mqtt/
sudo cp hoymiles2mqtt.service /etc/systemd/system/
sudo nano /etc/systemd/system/hoymiles2mqtt.service     # set MQTT_HOST / MQTT_USER / MQTT_PASSWORD
sudo systemctl daemon-reload
sudo systemctl enable --now hoymiles2mqtt
journalctl -u hoymiles2mqtt -f
```

Docker (any host):

```
docker build --build-arg BUILD_FROM=ghcr.io/home-assistant/amd64-base:3.20 -t hoymiles2mqtt .
docker run -d --name hoymiles2mqtt --restart unless-stopped --network host \
  -e MQTT_HOST=homeassistant.local -e MQTT_USER=mqtt -e MQTT_PASSWORD='***' \
  -e HOYMILES_HOST=auto -e POLL_INTERVAL=10 -v hoymiles2mqtt-data:/data \
  --entrypoint python3 hoymiles2mqtt /app/hoymiles2mqtt.py
```

(`run.sh` with bashio only works under the HA Supervisor, hence `--entrypoint python3` and the environment variables given directly.)

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| `Brak brokera MQTT` (no MQTT broker) in the log | the Mosquitto add-on isn't running or isn't installed |
| entities `unavailable`, `timeout (fc=4 ...)` in the log | a second Modbus client (logger, S-Miles Toolkit, a terminal monitor) — keep one; or the stick just restarted: wait 2 min |
| `could not find an inverter with serial ...` | the stick is offline or in a different subnet than HA; set `host` explicitly and make a DHCP reservation |
| entities exist but have no values | *Listen to a topic* `hoymiles/state` — if JSON arrives, reload the MQTT integration |
| kWh counters jumped / you want to reset them | stop the add-on, delete `/data/hoymiles2mqtt_energy.json` (over SSH: `ls /mnt/data/supervisor/addons/data/local_hoymiles2mqtt/`), start it; the Energy dashboard ignores a counter drop (`total_increasing`) |
| you want different entity names | rename them in HA (pencil icon) — `unique_id` is stable, so the changes survive restarts |
