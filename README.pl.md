🇬🇧 [English](README.md) | 🇵🇱 **Polski**

# Hoymiles HIT + stick DTS — mapa rejestrów Modbus TCP + integracja z Home Assistant

Mapa rejestrów hybrydy **Hoymiles HIT-10L-G3** czytanej lokalnie po **Modbus TCP** przez stick **DTS-WL-G3**, dodatek Home Assistant `hoymiles2mqtt` i — od **1.2.0** — **sterowanie baterią przez MQTT** (`hoymiles/ems/set`): HA, evcc, Node-RED albo skrypt zmieniają tryb bez własnego połączenia Modbus. Działa też **bez Home Assistant** (Docker / systemd), a logika zapisu to mały **CLI z pip** (`hoymiles-ems`).

> [!IMPORTANT]
> ## 🔎 SZUKAM INFORMACJI O POZOSTAŁYCH REJESTRACH — POMÓŻ!
>
> Ta mapa powstała metodą prób i obserwacji na jednej instalacji. **Wiele rejestrów jest wciąż nieznanych (❓) albo tylko prawdopodobnych (🟡).** Jeśli wiesz coś więcej, **odezwij się** — każda informacja pomoże mnie i innym użytkownikom falowników Hoymiles.
>
> Szczególnie szukam:
>
> - **liczników energii** (dziennej / całkowitej: PV, sieć, bateria) — dziś energię trzeba całkować z mocy,
> - **pomiaru sieci** (import / eksport na przyłączu) — w bloku nie znalazłem rejestru wymiany z siecią,
> - **temperatur** baterii / radiatora / BMS (kandydaci 0x0024, 0x0067–0x0069, 0x0071–0x0073),
> - znaczenia **0x0060, 0x00A2, 0x00A4, 0x0079–0x007B, 0x00E8–0x00F0** i słów stanu **0x0005, 0x0019, 0x0025, 0x00F2–0x00F4**,
> - pozostałych **rejestrów holding** (sekcja 6): gdzie zapisany jest zarezerwowany SOC trybu TOU oraz rejestrów styków bezpotencjałowych,
> - oficjalnej albo nieoficjalnej **dokumentacji Modbus** Hoymiles dla HIT / HYS / HAS i sticka DTS-WL-G3 / DTS-Ultra.
>
> **Jak się odezwać:** załóż [Issue](../../issues) albo napisz na moim profilu GitHub [@strzempa](https://github.com/strzempa). Mile widziane zrzuty z S-Miles z dokładnym czasem, numery rejestrów i wartości, nawet „chyba”.

**Dokumenty:**

- [`README.pl.md`](README.pl.md) — mapa rejestrów (ten plik; po angielsku: [`README.md`](README.md)),
- [`hoymiles-hardware.md`](hoymiles-hardware.md) — stick DTS-WL-G3, sieć, jak znaleźć falownik i jak z nim rozmawiać,
- [`home-assistant.md`](home-assistant.md) — co zrobić, żeby falownik działał w Home Assistant (MQTT, panel Energia, karty),
- [`hoymiles2mqtt/`](hoymiles2mqtt) — **dodatek Home Assistant**: odczyt + sterowanie baterią przez MQTT (instalacja niżej),
- [`docker-compose.yml`](docker-compose.yml) + [`.env.example`](.env.example) — ten sam most **bez Home Assistant**,
- [`hoymiles2mqtt/hoymiles_ems.py`](hoymiles2mqtt/hoymiles_ems.py) — odczyt / **zapis** ustawień EMS: CLI `hoymiles-ems` (pip) i biblioteka Pythona (sekcja 6),
- [`hoymiles2mqtt/hoymiles_mcp.py`](hoymiles2mqtt/hoymiles_mcp.py) — serwer MCP dla MQTT: asystenci AI czytają broker i sterują baterią (`hoymiles-mcp`),
- [`examples/evcc/evcc.yaml`](examples/evcc/evcc.yaml) — evcc: sieć, PV, bateria i sterowanie baterią przez MQTT,
- [`examples/home-assistant/hoymiles_ems_schedule.yaml`](examples/home-assistant/hoymiles_ems_schedule.yaml) — paczka HA: okna ładowania / trzymania / sprzedaży robione przez HA, ze strażnikiem.

## Jak to działa — diagramy

### Co z czym rozmawia

Stick DTS-WL-G3 to jedyna brama do falownika. Rozmawia z chmurą Hoymiles (S-Miles) **i** odpowiada na Modbus TCP w sieci lokalnej — obie drogi widzą i zmieniają te same rejestry. Lokalnie stick obsługuje **jednego klienta Modbus**, więc tym klientem jest hoymiles2mqtt, a cała reszta (Home Assistant, evcc, Node-RED, skrypty) idzie przez MQTT.

```mermaid
flowchart TB
    subgraph CLOUD["☁️ Chmura Hoymiles"]
        direction TB
        SMILES["S-Miles Cloud"]
        APP["📱 Aplikacja S-Miles"]
    end
    subgraph HOME["🏠 Sieć lokalna"]
        direction TB
        INV["⚡ Falownik HIT-10L-G3<br/>+ bateria"]
        STICK["📡 Stick DTS-WL-G3<br/>Modbus TCP :502"]
        ADDON["🧩 hoymiles2mqtt<br/>dodatek HA albo Docker<br/>jedyny klient Modbus"]
        MQTT[("📨 Broker MQTT<br/>Mosquitto")]
        HA["🏡 Home Assistant<br/>encje · Energia · automatyzacje"]
        OTHER["🔌 evcc · Node-RED · openHAB<br/>ioBroker · hoymiles-ems --mqtt"]
    end

    APP <--> SMILES
    SMILES <-->|"telemetria ↑ / ustawienia ↓"| STICK
    INV <-->|szyna wewnętrzna| STICK
    STICK <-->|"odczyt FC03 / FC04 co 10 s<br/>zapis FC16 + odczyt kontrolny"| ADDON
    ADDON <-->|"state ↑ · ems/state ↑<br/>ems/set ↓ · ems/result ↑"| MQTT
    MQTT <--> HA
    MQTT <--> OTHER
```

### Wszystkie możliwe kierunki komunikacji

| Skąd → dokąd | Droga | Co płynie | Stan |
|---|---|---|---|
| Falownik → Home Assistant / dowolny klient MQTT | stick → Modbus TCP (FC03 SunSpec, FC04 blok producenta) → hoymiles2mqtt → MQTT `hoymiles/state` | PV, AC, fazy, zużycie domu, bateria, SOC, temperatury | ✅ co 10 s |
| Ustawienia EMS falownika → MQTT | stick → FC03 306–311, 4300–4307 → hoymiles2mqtt → `hoymiles/ems/state` (retained) | tryb, progi SOC, moce ładowania / rozładowania | ✅ co minutę + po każdej komendzie |
| Home Assistant → falownik | encje select / number albo `mqtt.publish` → `hoymiles/ems/set` → hoymiles2mqtt → FC16 → stick | tryb EMS, docelowy SOC, moc ładowania / rozładowania | ✅ sprawdzone 12.2026 |
| evcc / Node-RED / skrypt → falownik | `hoymiles/ems/set` (np. `charge`, `hold`, JSON) → hoymiles2mqtt → FC16 | presety normal / hold / charge / discharge, dowolny rejestr EMS | ✅ |
| hoymiles2mqtt → Ty | `hoymiles/ems/result` | ok / błąd, co zapisano, odczyt kontrolny | ✅ |
| Aplikacja S-Miles → falownik | aplikacja → chmura → stick | tryb, okna TOU, parametry baterii | ✅ (droga producenta) |
| Zmiana w S-Miles → Home Assistant | chmura zapisuje rejestry → widać lokalnie (np. 4300 = 7 dla TOU) | aktualny tryb ustawiony w aplikacji | ✅ |
| Zmiana z Home Assistant → aplikacja S-Miles | zapis lokalny → falownik → telemetria sticka → chmura | aplikacja pokazuje „wymuszenie ładowania / rozładowania” | ✅ |
| Falownik → chmura | stick → chmura (lokalny dostęp tego nie zmienia) | telemetria dla aplikacji S-Miles | ✅ |

### Odczyt (co 10 s)

```mermaid
sequenceDiagram
    autonumber
    participant A as hoymiles2mqtt
    participant S as Stick DTS :502
    participant I as Falownik
    participant M as MQTT / Home Assistant
    loop co 10 s
        A->>S: połączenie + FC04 0x0000 ×100
        S->>I: odczyt wewnętrzny
        I-->>S: wartości
        S-->>A: 200 bajtów, potem stick zamyka gniazdo
        A->>S: nowe połączenie + FC04 0x0064 ×94
        S-->>A: 188 bajtów, gniazdo zamknięte
        Note over A: sprawdź id transakcji, kod funkcji i długość<br/>przy niezgodności odrzuć próbkę
        A->>M: hoymiles/state (płaski JSON) → encje
    end
    Note over A,S: co 6. cykl także FC03 306–311 + 4300–4307 → hoymiles/ems/state (retained)
```

### Zapis (zmiana trybu baterii lokalnie)

```mermaid
sequenceDiagram
    autonumber
    participant H as HA / evcc / Node-RED
    participant M as Broker MQTT
    participant A as hoymiles2mqtt
    participant S as Stick DTS :502
    participant I as Falownik + bateria
    H->>M: hoymiles/ems/set {"preset":"charge","soc":80,"power_w":3000}
    M->>A: komenda (kolejka, wykonanie między dwoma odczytami)
    A->>S: odczyt FC03 306–311, 4300–4307 („przed”)
    A->>S: FC16 4303 = 80 · 4304 = 300 — tylko to, co się różni
    A->>S: FC16 4300 = 4 (ładowanie z sieci) — tryb zawsze na końcu
    S->>I: nowe ustawienia
    I-->>I: w kilka sekund ładuje z sieci
    A->>S: odczyt kontrolny FC03
    A->>M: hoymiles/ems/result {"ok":true,"written":{…}} + hoymiles/ems/state
    M->>H: wynik, encje się aktualizują
    Note over I: zatrzymuje się sam, gdy SOC > 4303
    H->>M: hoymiles/ems/set "normal" (powrót do zużycia własnego)
```

### Tryby EMS, które można ustawić (rejestr 4300)

```mermaid
stateDiagram-v2
    direction LR
    SelfUse: 0 · Zużycie własne<br/>bateria idzie za domem<br/>nie schodzi poniżej 4301
    GridCharge: 4 · Ładowanie z sieci<br/>do 4303 z mocą 4304
    GridDischarge: 5 · Rozładowanie do sieci<br/>do 4305 z mocą 4306
    TOU: 7 · TOU<br/>okna ustawione w S-Miles
    [*] --> SelfUse
    SelfUse --> GridCharge: tania strefa / niska cena
    GridCharge --> SelfUse: cel osiągnięty / koniec okna
    SelfUse --> GridDischarge: droga godzina / wysoka cena
    GridDischarge --> SelfUse: SOC końca / koniec okna
    SelfUse --> TOU: ustawione w aplikacji S-Miles
    TOU --> SelfUse: zapis lokalny 4300 = 0
```

### Co można z tym zbudować

```mermaid
flowchart TB
    R["Odczyt lokalny<br/>(dodatek)"] --> E["Panel Energia<br/>PV · sieć · bateria · dom"]
    R --> F["Prognoza PV<br/>(Open-Meteo, kalibrowana)"]
    R --> T["Koszt wg taryfy<br/>(np. strefy G13, cena RCE)"]
    R --> P["Karty przepływu mocy<br/>na żywo"]
    W["Zapis lokalny<br/>(FC16)"] --> C1["Ładowanie z sieci<br/>w taniej strefie"]
    W --> C2["Sprzedaż z baterii<br/>w drogich godzinach"]
    W --> C3["Trzymanie energii na wieczór<br/>(podnieś 4301)"]
    W --> C4["Ograniczenie mocy ładowania<br/>przy przeciążonej fazie"]
    R --> O["Własny optymalizator<br/>(ceny + prognoza + SOC)"]
    O --> W
```

---

## Sterowanie baterią przez MQTT (hoymiles2mqtt ≥ 1.2.0)

hoymiles2mqtt to **jedyny** program rozmawiający ze stickiem: czyta co 10 s, a między odczytami wykonuje komendy z MQTT. Każdy zapis: najpierw parametry, tryb (4300) na końcu, tylko rejestry, które się różnią, potem odczyt kontrolny. Tematy (domyślna baza `hoymiles`):

| Temat | Kierunek | Treść |
|---|---|---|
| `hoymiles/state` | ← | bieżące wartości (PV, sieć, bateria, SOC, fazy …) |
| `hoymiles/ems/state` | ← retained | `mode`, `preset`, `self_use_min_soc`, `backup_soc`, `charge_soc`, `charge_power_w`, `discharge_soc`, `discharge_power_w`, `max_charge_power_w`, surowe `registers` |
| `hoymiles/ems/set` | → | komenda (niżej); **nie** publikuj jej z retain |
| `hoymiles/ems/result` | ← retained | `ok`, `written`, `before` (poprzednie wartości), `mismatch`, `error`, `request`, `source`, `state` |

Komendy — samo słowo albo JSON; klucze można łączyć:

| Treść | Zapisywane rejestry |
|---|---|
| `normal` (albo evcc `1`) | 4301 = `min_soc` (opcja, domyślnie 20), 4300 = 0 — zużycie własne |
| `hold` (albo `2`) | 4301 = bieżący SOC, 4300 = 0 — bez rozładowania, nadwyżka PV dalej ładuje |
| `charge` (albo `3`) / `{"preset":"charge","soc":80,"power_w":3000}` | 4303, 4304, 4300 = 4 — ładowanie z sieci |
| `discharge` (albo `5`) / `{"preset":"discharge","soc":30,"power_w":5000}` | 4305, 4306, 4300 = 5 — sprzedaż do sieci |
| `{"mode":"peak_shaving"}` albo `{"mode":6}` | tylko 4300: `self_use`, `economic`, `backup`, `off_grid`, `charge`, `discharge`, `peak_shaving`, `tou`, `ai` |
| `{"self_use_min_soc":40}`, `{"charge_soc":90}`, `{"charge_power_w":2500}`, `{"discharge_soc":50}`, `{"discharge_power_w":4000}`, `{"backup_soc":80}` | pojedynczy parametr |
| opcjonalne `"source":"moja-aplikacja"` w dowolnej komendzie JSON | nie zapisuje — wraca w `ems/result` do historii zmian |
| `{"registers":{"4447":3000}}` | surowy zapis w obszarze EMS 306–311 / 4300–4472 (inne z opcją `allow_any_register`) |

Moc w W przeliczana jest przez `rated_power_w` (domyślnie 10000 = HIT-10L): 3000 W → 300 (×0,1 %). W Home Assistant dodatek tworzy też **select „Tryb EMS”** i encje **number** dla progów i mocy — bez YAML.

```bash
mosquitto_pub -h BROKER -t hoymiles/ems/set -m charge
mosquitto_pub -h BROKER -t hoymiles/ems/set -m '{"preset":"discharge","soc":40,"power_w":5000}'
mosquitto_sub -h BROKER -t hoymiles/ems/result -C 1
```

### Jeden stick = jeden klient Modbus

DTS-WL-G3 odpowiada jednemu połączeniu naraz i zamyka gniazdo po każdej transakcji. Dwa programy odpytujące go jednocześnie (np. dodatek i evcc albo logger na laptopie) dostają cudze odpowiedzi, ucięte ramki i timeouty. Uruchom **jeden** hoymiles2mqtt, a resztę podłącz przez MQTT. `hoymiles-ems --host …` (bezpośredni Modbus) jest dla instalacji bez hoymiles2mqtt albo do szybkiego testu, gdy jest zatrzymany; przy działającym hoymiles2mqtt używaj `hoymiles-ems --mqtt BROKER …`.

## Bez Home Assistant

**Docker** (amd64 / arm64, także Raspberry Pi):

```bash
git clone https://github.com/strzempa/hoymiles-dts-modbus && cd hoymiles-dts-modbus
cp .env.example .env        # broker, adres sticka, moc znamionowa
docker compose up -d --build
```

Kontener używa sieci hosta (po zmianie adresu z DHCP znajduje stick przez ARP / skan podsieci) i trzyma liczniki kWh w `./data`. Działa z każdym klientem MQTT: openHAB (binding MQTT, JSONPATH), ioBroker (adapter mqtt), Node-RED, Domoticz, Grafana przez Telegraf. Bez Dockera: [`hoymiles2mqtt/hoymiles2mqtt.service`](hoymiles2mqtt/hoymiles2mqtt.service) (systemd, Python 3 + `paho-mqtt`).

**CLI / biblioteka Pythona:**

```bash
pip install "hoymiles-ems[mqtt] @ git+https://github.com/strzempa/hoymiles-dts-modbus"
hoymiles-ems --host 192.0.2.10 read                     # bezpośredni Modbus (nic innego nie odpytuje sticka)
hoymiles-ems --host 192.0.2.10 backup ems.json
hoymiles-ems --host 192.0.2.10 set charge --soc 80 --power 3000
hoymiles-ems --mqtt 192.0.2.5 set hold                  # przez działający hoymiles2mqtt
hoymiles-ems --host 192.0.2.10 restore ems.json
```

```python
import hoymiles_ems as ems
st = ems.Stick("192.0.2.10")
print(ems.describe(ems.read_all(st)))
ems.apply(st, ems.build_changes({"preset": "discharge", "soc": 40, "power_w": 4000}))
```

**evcc:** [`examples/evcc/evcc.yaml`](examples/evcc/evcc.yaml) — liczniki sieci, PV i baterii z `hoymiles/state` oraz `batterymode` (normal / hold / charge, opcjonalnie discharge) przez `hoymiles/ems/set`. evcc nie otwiera własnego połączenia Modbus.

**Asystenci AI (MCP):** `hoymiles-mcp` to mały serwer [MCP](https://modelcontextprotocol.io) dla brokera MQTT — Claude Desktop, Claude Code albo dowolny klient MCP czyta falownik (i każdy inny most na brokerze) i zmienia tryb baterii, bez Home Assistant po drodze. Narzędzia: `mqtt_topics`, `mqtt_read`, `mqtt_publish` (tylko na tematy z `MQTT_MCP_PUBLISH_ALLOW`, domyślnie `hoymiles/ems/set`), `hoymiles_status`, `hoymiles_set`. Jedyna zależność: `paho-mqtt`.

```bash
pip install "hoymiles-ems[mcp] @ git+https://github.com/strzempa/hoymiles-dts-modbus"
which hoymiles-mcp        # pełna ścieżka do konfiguracji niżej
```

```json
{
  "mcpServers": {
    "hoymiles-mqtt": {
      "command": "/pelna/sciezka/do/hoymiles-mcp",
      "env": {
        "MQTT_HOST": "192.168.1.10",
        "MQTT_USER": "mcp",
        "MQTT_PASSWORD": "twoje-haslo-mqtt",
        "MQTT_MCP_PUBLISH_ALLOW": "hoymiles/ems/set"
      }
    }
  }
}
```

Dodaj to do `claude_desktop_config.json` (Claude Desktop → Ustawienia → Developer → Edit config) albo przez `claude mcp add`. Pusty `MQTT_MCP_PUBLISH_ALLOW` = asystent tylko czyta; kolejne filtry (po przecinku) pozwolą mu sterować innymi mostami.

**Harmonogram w Home Assistant bez własnego kodu:** [`examples/home-assistant/hoymiles_ems_schedule.yaml`](examples/home-assistant/hoymiles_ems_schedule.yaml) — podejście, którego sami używamy: HA przełącza o ustawionych godzinach między zużyciem własnym, ładowaniem z sieci, trzymaniem i sprzedażą (falownik nie potrzebuje własnego programu TOU), a strażnik ponawia komendę i powiadamia, gdy falownik pokazuje co innego.

---

## Instalacja dodatku w Home Assistant

[![Dodaj repozytorium do Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fstrzempa%2Fhoymiles-dts-modbus)

1. **Ustawienia → Dodatki → Sklep → ⋮ → Repozytoria** → dodaj `https://github.com/strzempa/hoymiles-dts-modbus`.
2. Zainstaluj **Hoymiles HIT to MQTT**, zostaw `host: auto` (albo wpisz IP sticka) i uruchom. Potrzebny dodatek **Mosquitto broker**.
3. Sterowanie baterią jest domyślnie włączone (`ems.write`); ustaw `ems.rated_power_w`, jeśli Twój falownik nie ma 10 kW.
4. Szczegóły: [`hoymiles2mqtt/DOCS.md`](hoymiles2mqtt/DOCS.md#polski).

Kod, z którego pochodzi ta mapa (klient Modbus, odczyt, logger, monitor na macOS/Linux): [strzempa/HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor) — plik `hoymiles_hit.py`. To obserwacje z jednej instalacji, a nie dokumentacja producenta. Stan na **17.10.2026** (dodatek: 1.2.0, 11.12.2026).

Oznaczenia pewności:

- ✅ **potwierdzone**: sprawdzone fizyką (V×I = P, sumy, bilans DC) albo z aplikacją S-Miles;
- 🟡 **prawdopodobne**: zgadza się z obserwacją, ale nie ma twardego testu;
- ❓ **nieznane**: rejestr się zmienia albo ma stałą wartość, znaczenie nieustalone.

---

## 1. Połączenie

- **Interfejs:** Modbus TCP, port **502** (jedyny otwarty port TCP sticka), unit id **1**.
- **Jeden klient naraz.** Drugi klient (np. drugi skrypt, inny logger) dostaje ucięte odpowiedzi albo zerwane połączenie.
- Stick **zamyka gniazdo po każdej transakcji** — każde zapytanie to nowe połączenie TCP. Na zapytanie o zły zakres **nie odsyła wyjątku Modbus, tylko milknie** — potrzebny krótki timeout (≈ 5 s).
- **Maks. ~100 rejestrów w jednym zapytaniu** — powyżej stick ucina albo się wiesza. Czytać kawałkami.
- Odpowiedź ~0,5 s na transakcję; odczyt co **10 s** jest bezpieczny.
- Szczegóły sprzętu i sieci: [`hoymiles-hardware.md`](hoymiles-hardware.md).

### Dwie przestrzenie rejestrów

| Przestrzeń | Funkcja | Adresy | Co zawiera |
|---|---|---|---|
| **SunSpec** | FC 0x03 (holding) | od **40000** (`"SunS"`) | identyfikacja, tabliczka, status, temperatury, limit mocy |
| **Blok producenta** | FC 0x04 (input) | **0x0000–0x00FF** | wszystkie pomiary na żywo: PV, AC, dom, bateria |

Firmware **10502** wypełnia modele SunSpec 1 / 702 / 703 / 704, ale **pomiary AC w modelu 701 stoją na zerze** — z 701 działają tylko stany i dwie temperatury. Pomiary na żywo są wyłącznie w bloku producenta.

### Typy danych (blok producenta)

| Typ | Opis |
|---|---|
| `u16` | słowo bez znaku |
| `s16` | słowo ze znakiem (U2) — **dotyczy też prądów**: prądy bez znaku dają ~655 A przy małych ujemnych wartościach |
| `V ×0.1` | napięcie w 0,1 V |
| `A ×0.01` | prąd w 0,01 A, **ze znakiem** |
| `W` | moc w W, ze znakiem |
| `Hz ×0.01` | częstotliwość w 0,01 Hz |
| `s32` | para słów: starsze (0 albo −1 = 0xFFFF) + młodsze; zachowuje się jak znak rozszerzony na 32 bity |

**Wartość 5** w wielu nieużywanych rejestrach (0x0018, 0x001A, 0x0027–0x002D, …) wygląda na wypełniacz — rejestr nic nie mierzy.

---

## 2. SunSpec (FC 0x03, od 40000) ✅

Łańcuch modeli zaczyna się od sygnatury `SunS` w 40000–40001; potem pary (id modelu, długość). Ten falownik ogłasza 5 modeli.

| Model | Pole | Offset w modelu | Opis | Pewność |
|---|---|---|---|---|
| 1 | Mn / Md / Opt / Vr / SN | 0 / 16 / 32 / 40 / 48 (ASCII) | producent, model, opcje, firmware, numer seryjny | ✅ |
| 701 | St / InvSt / ConnSt | 1 / 2 / 3 | stan (0 OFF, 1 ON), stan falownika (1 OFF, 2 SLEEPING, 3 RUNNING, 4 THROTTLED, 5 SHUTTING_DOWN, 6 FAULT, 7 STANDBY), połączenie z siecią (1 = tak) | ✅ |
| 701 | TmpAmb / TmpSnk | 33 / 35 (`s16`, °C) | temperatura otoczenia / radiatora | 🟡 (wartości realne, ale „otoczenie” to wnętrze obudowy) |
| 701 | pomiary AC | — | **zawsze 0** w firmware 10502 | ✅ (nie używać) |
| 702 | WMax / VAMax / VArMaxInj | 0 / 5 / 6 | moc znamionowa (W, VA, var) | ✅ |
| 704 | WMaxLimPctEna / WMaxLimPct | 12 / 13 | limit mocy czynnej (włączony, %) | ✅ |
| 704 | WMaxLimPct_SF | 52 | mnożnik skali dla limitu (10^SF) | ✅ |

Offsety liczone od początku danych modelu (adres modelu + 2). Model 1, 702 i łańcuch modeli się nie zmieniają — wystarczy przeczytać raz; limit mocy to ustawienie, wystarczy co minutę.

---

## 3. Blok producenta (FC 0x04, 0x0000–0x00FF)

Mapa z odczytów 14.08–24.09.2026 (≈ 140 tys. zrzutów całego bloku co ~30 s, od nocy przez pełne słońce po ładowanie auta 11,9 kW). Czytane w praktyce: **0x0000–0x00C1** (194 rejestry = 2 transakcje).

### 3.1. PV — trzy trackery MPPT ✅

| Adres | MPPT | Wielkość | Typ |
|---|---|---|---|
| 0x001B / 0x001C / 0x001D | 1 | napięcie / prąd / moc | V ×0.1 / A ×0.01 / W |
| 0x001E / 0x001F / 0x0020 | 2 | napięcie / prąd / moc | V ×0.1 / A ×0.01 / W |
| 0x0021 / 0x0022 / 0x0023 | 3 | napięcie / prąd / moc | V ×0.1 / A ×0.01 / W |
| **0x00BF** | — | **moc PV łącznie** | W (suma MPPT ±12 W) |

Kontrola: V×I = P na każdym trackerze; PV→AC sprawność stabilnie 94,8–95,0 %. Prąd MPPT potrafi być lekko ujemny w nocy (−0,02…−0,31 A) — czytać jako `s16`.

### 3.2. Wyjście AC falownika (3 fazy) ✅

| Adres | L1 | L2 | L3 | Typ |
|---|---|---|---|---|
| napięcie | 0x0043 | 0x0044 | 0x0045 | V ×0.1 |
| prąd | 0x0046 | 0x0047 | 0x0048 | A ×0.01, ze znakiem |
| moc czynna | 0x004A | 0x004B | 0x004C | W, ze znakiem |
| moc bierna | 0x004E | 0x004F | 0x0050 | var, ze znakiem 🟡 |
| moc (kopia, `s32`) | 0x00C2:0x00C3 | 0x00C4:0x00C5 | 0x00C6:0x00C7 | W 🟡 (zgadza się z 0x004A–0x004C, r = 1,00) |
| częstotliwość | 0x0041 | | | Hz ×0.01 |

Moc AC jest **ujemna**, gdy falownik pobiera z sieci (np. ładowanie baterii z sieci). Suma faz = moc wyjściowa falownika.

### 3.3. Sieć — napięcia ✅, wymiana mocy ❌ (nie ma)

| Adres | Wielkość | Typ | Pewność |
|---|---|---|---|
| 0x003E / 0x003F / 0x0040 | napięcie sieci L1 / L2 / L3 | V ×0.1 | ✅ |
| 0x0042 | częstotliwość sieci | Hz ×0.01 | ✅ |
| 0x0090 / 0x0091 / 0x0092 | trzeci zestaw napięć faz | V ×0.1 | 🟡 |
| 0x00D7 / 0x00D8 / 0x00D9 | czwarty zestaw napięć faz | V ×0.1 | 🟡 |
| 0x00DA | częstotliwość (kopia) | Hz ×0.01 | 🟡 |

**Moc wymiany z siecią nie jest mierzona w żadnym znalezionym rejestrze.** Sprawdzone na dwóch punktach pracy różniących się o 2,4 kW PV: żaden rejestr 16- ani 32-bitowy nie śledzi (PV − dom). Trzeba ją **wyliczyć**:

```
sieć [W] = moc AC falownika (0x004A+0x004B+0x004C) − zużycie domu (0x00B6)
          dodatnia = oddawanie do sieci, ujemna = pobór
```

To działa także przy pracy baterii: moc AC jest mierzona po stronie AC, więc zawiera to, co oddaje bateria (bilans DC to potwierdza).

### 3.4. Zużycie domu (obciążenie) ✅

| Adres | L1 | L2 | L3 | Typ |
|---|---|---|---|---|
| napięcie | 0x0051 | 0x0052 | 0x0053 | V ×0.1 |
| prąd | 0x0054 | 0x0055 | 0x0056 | A ×0.01 |
| moc pozorna S | 0x0058 | 0x0059 | 0x005A | VA (S = V×I z dokładnością 0,2 %) |
| **moc czynna P** | **0x005C** | **0x005D** | **0x005E** | **W** |
| **moc czynna łącznie** | **0x00B6** | | | **W** (= suma 0x005C–0x005E w każdej próbce) |

> [!WARNING]
> **0x005C–0x005E to moc CZYNNA, nie bierna.** Łatwo się pomylić (bo leżą po mocy pozornej). Dowody: (a) ich suma = 0x00B6 w każdej próbce, (b) P/S rośnie z obciążeniem jak cos φ: 0,51 przy 0,5–1 kVA (noc, zasilacze), 0,89 przy 2–4 kVA, 0,998 przy 11,9 kVA (ładowarka auta). 0x00B6 zgadza się z „zużyciem” w S-Miles (11 869 W vs 11,89 kW). Traktowanie ich jako mocy biernej i liczenie √(S²−Q²) daje **moc bierną zamiast czynnej** — w nocy zawyża, a ładowanie auta 11,9 kW pokazuje jako ~750 W.

S-Miles nie dolicza do domu ~65 W poboru własnego falownika — drobne różnice z aplikacją są normalne.

### 3.5. Bateria ✅ / 🟡

| Adres | Wielkość | Typ | Pewność |
|---|---|---|---|
| **0x00C1** | **moc baterii (strona DC)** | W, `s16` (z 0x00C0 jako `s32`) | ✅ **dodatnia = rozładowanie, ujemna = ładowanie** |
| 0x0033 | moc baterii (kopia, ±12 W) | W, `s16` (z 0x0032 jako `s32`) | ✅ |
| **0x009F** | **SOC** | % | ✅ (10–100; zgadza się z S-Miles) |
| 0x00B4 | SOC (kopia) | % | ✅ |
| **0x002E** | **napięcie baterii** (50,0–57,1 V) | V ×0.1 | ✅ rośnie przy ładowaniu, siada przy rozładowaniu |
| **0x0031** | **prąd baterii** (±158 A) | A ×0.01, `s32` z 0x0030 | ✅ dodatni = rozładowanie; 0x002E × 0x0031 = 0x0033 (mediana stosunku 1,0004 na 139 840 próbkach) |
| 0x003A / 0x003B | napięcie szyny DC; nie baterii: razy prąd baterii daje 7,7 × moc baterii | V ×0.1 (380–452 V) | 🟡 |
| 0x003C | suma 0x003A + 0x003B | V ×0.1 | 🟡 |
| 0x00D3 / 0x00D4 / 0x00F1 | podążają za 0x003A, wyższe o 1,6–3,1 V | V ×0.1 | 🟡 |
| 0x00A4 | 0–8546, rośnie z SOC (r = 0,82) → **energia w baterii [Wh]**? | ? | ❓ |
| 0x0024 | 283–389, koreluje z SOC (r = 0,76) → **temperatura baterii ×0,1 °C**? | ? | ❓ |

Jak ustalono moc baterii: zrzut całego bloku przez zachód słońca. 0x00C1 śledzi (AC − PV × 0,95) z r = 0,9999 przez cały wieczorny rozładunek, stoi na 0 przy pełnej i bezczynnej baterii, a stosunek do strony AC jest stały (≈ 92 % — straty DC→AC). Przy ładowaniu jest ujemna, a każdy wzrost SOC w danych przypada na wartość ujemną.

**Pojemności baterii nie ma w żadnym znanym rejestrze** (tu: 16 kWh z tabliczki).

### 3.6. Temperatury i inne kandydaty ❓

| Adres | Zakres | Obserwacja | Hipoteza |
|---|---|---|---|
| 0x0067 / 0x0068 / 0x0069 | 4–47 | wolnozmienne, jak temperatura | temperatury (°C) — moduły / fazy? |
| 0x0071 / 0x0072 / 0x0073 | 33–62 | rosną z PV (r ≈ 0,5–0,7) | temperatury radiatora / IGBT (°C)? |
| 0x006A / 0x006B / 0x006C | −65…+48 | ze znakiem, per faza | ? |
| 0x0060 | 5184–6279 | prawie stałe, lekko z PV (r = 0,71); raz trafiło w moc eksportu — przypadek | ❓ |
| 0x0062 | 6445 / 6451 | dwie wartości | ❓ |
| 0x0064 | 9966–10008 | blisko 10 000 | współczynnik mocy ×10⁻⁴? |
| 0x0074 / 0x00FC | 1195–1216 | wolnozmienne | ❓ |
| 0x0079 / 0x007A / 0x007B | 0–11 741 | schodkowe, mało wartości, rosną w ciągu dnia | **energia dzienna MPPT 1–3 [Wh]**? |
| 0x007D / 0x007E / 0x007F | −378…+354 | ze znakiem, per faza | moc bierna / niezrównoważenie? |
| 0x0080 / 0x0081 / 0x0082 | −35…+39 | ze znakiem, per faza | ❓ |
| 0x00A2 | 0–10 000 | ≈ 0,95 × suma mocy faz, 0 w nocy, sufit 10 000 | moc dostępna / limit? |
| 0x00E8 / 0x00E9 / 0x00EA | 1603–2808 | per faza | ❓ |
| 0x00EB–0x00ED, 0x00EE–0x00F0 | ±160, −523…+556 | per faza, ze znakiem | ❓ |

### 3.7. Słowa stanu i stałe ❓

| Adres | Wartości | Hipoteza |
|---|---|---|
| 0x0005 | 8–13 | stan / tryb pracy |
| 0x000E / 0x000F / 0x0010 | 0 / 1 | flagi |
| 0x0019 | 0–7 | stan falownika (jak InvSt?) |
| 0x0025 | 0–3, r = 0,93 z PV | etap pracy PV (noc / start / produkcja)? |
| 0x00F2 | 1474–1558 (4 wartości) | ❓ |
| 0x00F3 / 0x00F4 | 1–4 | tryb pracy baterii / falownika? |
| 0x0030, 0x0032, 0x006D–0x006F, 0x00AE–0x00B3, 0x00C0–0x00C6 (parzyste) | 0 / −1 | starsze słowa wartości `s32` (znak) |
| 0x0000–0x0007, 0x000D, 0x0066, 0x0097, 0x0098, 0x00C9, 0x00CA | stałe (np. 10300, 10000, 9009, 8720, 10200, 1011, 10106, 10071) | wersje firmware / sprzętu, model? |
| 0x0076–0x0078 = 0x00F5, 0x00FA, 0x00FB | 508 / 149 / 708 (±1) | ❓ |

**Nic nie było zapisywane.** Nie wiadomo, czy blok producenta albo SunSpec 704 przyjmuje zapis przez stick — **nie testować na działającej instalacji bez pewności**.

---

## 4. Ważne pułapki

- **Nie ratuj uciętej odpowiedzi.** Odpowiedź krótsza o parzystą liczbę bajtów rozpakuje się „poprawnie”, a sklejone kawałki przesuną wszystkie dalsze rejestry — wychodzi sieć 500 V albo 24 Hz zamiast błędu. Sprawdzać transaction id, kod funkcji, długość i liczbę bajtów; przy niezgodności **odrzucić próbkę**.
- **Prądy są ze znakiem** (`s16`), także prądy MPPT w nocy.
- **Sieci nie ma w rejestrach** — tylko wyliczenie (sekcja 3.3).
- **Energii (kWh) nie ma w rejestrach** (albo jej nie znaleźliśmy) — liczyć całką z mocy (trapezy, bez łatania przerw > 2 min).
- **Tryb AI falownika** (w S-Miles) sam ładuje baterię z sieci i wieczorem sprzedaje ją do sieci — moc AC i moc baterii mogą być duże przy zerowym PV. To normalne, nie błąd odczytu.
- **Jeden klient Modbus** — wyłącz inne loggery, zanim podłączysz Home Assistant; inne programy niech korzystają z MQTT (patrz „Jeden stick = jeden klient Modbus”).

---

## 5. Do zrobienia

- Znaleźć liczniki energii (dziennej / całkowitej) — kandydaci 0x0079–0x007B.
- Potwierdzić energię w baterii (0x00A4) i temperatury (0x0024, 0x0067–0x0069, 0x0071–0x0073) — porównać z S-Miles w tej samej minucie.
- Rozszyfrować słowa stanu 0x0005, 0x0019, 0x0025, 0x00F2–0x00F4 (zmiana trybu w S-Miles i obserwacja bloku).
- Sprawdzić, czy istnieją rejestry poza 0x00FF i inne przestrzenie (FC 0x03 poniżej 40000).
- ~~Ustalić, czy tryb pracy i parametry baterii są widoczne lokalnie~~ — tak, i da się je zapisać (sekcja 6).
- Znaleźć zarezerwowany SOC trybu TOU i rejestry styków bezpotencjałowych (sekcja 6.1).

---

## 6. Rejestry holding (FC 0x03) — ustawienia EMS / baterii, odczyt ✅ i ZAPIS ✅

Ustawienia zmieniane przez S-Miles (tryb pracy, progi SOC, moc ładowania/rozładowania) są w rejestrach holding i da się je **czytać i zapisywać lokalnie** przez ten sam stick — bez chmury. Mapa z [rutkowskikorneliusz/hoymiles-hit-modbus](https://github.com/rutkowskikorneliusz/hoymiles-hit-modbus) i PyPI `hoymiles-g3-modbus-tcp`; **zapis sprawdzony na prawdziwym HIT-10L-G3 + DTS-WL-G3 w 12.2026** (każda zmiana potwierdzona w aplikacji S-Miles).

| Rejestr | Znaczenie | Jednostka / wartości | Zapis sprawdzony |
|---|---|---|---|
| 258 | kod sieci (GCF) włączony | 0/1 | — |
| 259 | limit eksportu | ×0,1 % (1000 = 100 %) | — (podobno zablokowany) |
| 306 / 307 | maks. moc ładowania / rozładowania baterii | ×0,1 % | — |
| 308 / 309 | SOC maks. / min. | % | — |
| 310 | moc ładowania z sieci przy niskim SOC | W | — |
| 311 | SOC, od którego startuje ładowanie z sieci przy niskim SOC | % | — |
| **4300** | **tryb EMS**: 0 zużycie własne, 1 ekonomiczny, 2 awaryjny, 3 wyspowy, 4 ładowanie z sieci, 5 rozładowanie do sieci, 6 peak shaving, 7 TOU, 8 AI — szczegóły w 6.1 | enum | ✅ wszystkie poza 3 |
| 4301 | minimalny SOC w zużyciu własnym (bateria przestaje się rozładowywać na tym poziomie) | % | ✅ |
| 4302 | SOC zapasu (backup) | % | — |
| **4303** | ładowanie z sieci: docelowy SOC (stop po przekroczeniu) | % | ✅ |
| **4304** | moc ładowania z sieci | ×0,1 % z 10 kW (300 = 3,0 kW) | ✅ |
| **4305** | rozładowanie do sieci: SOC końca | % | ✅ |
| **4306** | moc rozładowania do sieci | ×0,1 % z 10 kW (300 = 3,0 kW) | ✅ |
| 4100–4102 | typ baterii / BMS / pojemność | —, —, ×0,1 kWh | — |

Obserwacje:

- **Zmiana trybu działa w kilka sekund** i S-Miles ją pokazuje (4300=4 → „wymuszenie ładowania”, 4300=5 → „wymuszenie rozładowania”, 0 → „zużycie własne”). Chmura pisze do tych samych rejestrów — zmiany z S-Miles widać lokalnie.
- **Skala mocy inna niż w TOU S-Miles:** `4304=300` dało stałe **3,0 kW** do baterii, a okno TOU w S-Miles ustawione na „30 %” ładowało ok. 1,7 kW.
- Ładowanie z sieci kończy się po przekroczeniu 4303; rozładowanie do sieci na 4305.
- **Zapis przez FC16** (write multiple, 1 rejestr). Stick *wykonuje* FC06, ale zamyka połączenie bez odpowiedzi.
- Kolejność: najpierw progi, tryb (4300) na końcu. Po zapisie odczyt kontrolny.
- Zapis może trafiać do pamięci flash — nie zapisywać co kilka sekund. Kilka zmian dziennie to tyle, ile robi S-Miles.
- Przy niskim SOC (20–22 %) SOC z BMS zmienia się skokami (~5 min na 1 % przy 3 kW) — do testów nie używać celów 1 % przy minimum.

### 6.1. Wszystkie ustawienia z panelu web S-Miles — zmapowane (12.2026)

Każde ustawienie niżej zostało zapisane lokalnie przez Modbus (FC16) i sprawdzone w panelu web S-Miles (Ustawienia → Ustawienia akumulatora), a potem przywrócone. Panel pokazuje to, co raportuje falownik, więc zmiana lokalna pojawia się tam w kilka sekund.

**4300 — tryb pracy** (kod w API S-Miles = rejestr + 1):

| 4300 | Panel S-Miles | Parametry (rejestry) | Sprawdzone |
|---|---|---|---|
| 0 | Tryb zużycia własnego | 4301 zarezerwowany SOC (min. SOC) | ✅ |
| 1 | Tryb ekonomiczny | 4307 zarezerwowany SOC; 4308 liczba planów stawek; 4309–4312 zakres dat (miesiąc, dzień → miesiąc, dzień); w planie: maska dni (bit 0 = pon … bit 6 = nd, 31 = pon–pt, 96 = sob–nd), okno szczytu (h, m → h, m), ceny, okno doliny, ceny — pierwszy plan od 4313 | ✅ tryb, 4307 |
| 2 | Tryb awaryjny | 4302 SOC zapasu | ✅ |
| 3 | Tryb wyspowy | — | ⚠️ celowo nie testowany |
| 4 | Tryb wymuszenia ładowania | 4303 docelowy SOC, 4304 maks. moc ×0,1 % | ✅ |
| 5 | Tryb wymuszenia rozładowania | 4305 SOC końca, 4306 maks. moc ×0,1 % | ✅ |
| 6 | Tryb peak shaving | 4445 podstawowy SOC, 4446 zarezerwowany SOC, 4447 szczytowa moc licznika (W) | ✅ 4446, 4447 |
| 7 | Tryb czasu użycia (TOU) | 4448 liczba okresów; 12 rejestrów na okres od 4449: ładowanie od (h, m), do (h, m), moc ładowania %, SOC zatrzymania ładowania, rozładowanie od (h, m), do (h, m), moc rozładowania %, SOC zatrzymania rozładowania | ✅ 4454 (SOC zatrzymania ładowania okresu 1) |
| 8 | Tryb AI (plan z chmury S-Miles) | — | ✅ tryb |

Pozostałe rejestry:

- **306** maks. moc ładowania baterii ×0,1 % — zapis i odczyt ✅ (niewidoczne w panelu użytkownika; zwykle ustawia serwis Hoymiles).
- „Zarezerwowany SOC” trybu TOU z panelu **nie** jest w 4445–4472 — jeszcze nieznaleziony.
- **Styki bezpotencjałowe** (alarm / sterowanie obciążeniem / generator): 323 = 1, 324 = 0 wyglądają na powiązane, ale zapis 324 = 1 nie zmienił panelu — niezmapowane.
- **250–349** to parametry kodu sieci i zabezpieczeń (np. 259 limit eksportu) — celowo nieruszane.
- Akcje panelu bez lokalnego odpowiednika: włącz / wyłącz / restart falownika, aktualizacja firmware. Na co dzień niepotrzebne.

**Wniosek:** wszystko, co panel użytkownika pozwala zmienić w baterii, da się zrobić lokalnie — chmura jest potrzebna tylko do firmware i dostępu zdalnego.

Narzędzie: [`hoymiles_ems.py`](hoymiles2mqtt/hoymiles_ems.py) — CLI `hoymiles-ems` (`read`, `backup PLIK`, `set normal|hold|charge|discharge`, `mode NAZWA`, `write REJ=WART …`, `restore PLIK`; tylko biblioteka standardowa, kontrola zakresów, odczyt kontrolny) i silnik komend MQTT. Stara ścieżka `tools/hoymiles_ems.py` dalej działa. Przed pierwszym zapisem zrób kopię.

---

## Historia zmian

- **11.12.2026 (1.2.0):** sterowanie baterią przez MQTT w hoymiles2mqtt (`hoymiles/ems/set|state|result`, encje select/number w HA), samodzielny obraz Docker i compose, CLI z pip `hoymiles-ems`, serwer MCP `hoymiles-mcp` dla asystentów AI, przykład evcc, paczka harmonogramu HA; diagramy pokazują architekturę z jednym klientem.
- **11.12.2026:** sekcja 6 — rejestry holding z ustawieniami EMS; zapis lokalny (tryb 0/4/5, 4303–4306) sprawdzony na prawdziwym HIT-10L-G3 i potwierdzony w S-Miles; `tools/hoymiles_ems.py`.
- **27.11.2026:** repozytorium jest repozytorium dodatków Home Assistant (`hoymiles2mqtt` 1.1.6, tylko odczyt); README po angielsku i po polsku.
- **17.10.2026:** pierwsza wersja repo: mapa z `hoymiles_hit.py` (HoymilesMonitor) i dodatku `hoymiles2mqtt` 1.1.3; statystyki całego bloku 0x0000–0x00FF z ≈ 35 tys. zrzutów (14.08–24.09.2026) → tabele kandydatów ❓.
- **16.10.2026:** prądy czytane jako `s16` (wcześniej ~655 A przy małych ujemnych prądach).
- **24.09.2026:** 0x005C–0x005E rozpoznane jako moc czynna domu (wcześniej błędnie jako bierna).

---

## Źródła i podziękowania

- Specyfikacja **SunSpec** (modele 1, 701–704) — sunspec.org.
- Mapa rejestrów holding: [rutkowskikorneliusz/hoymiles-hit-modbus](https://github.com/rutkowskikorneliusz/hoymiles-hit-modbus), PyPI `hoymiles-g3-modbus-tcp`.
- Aplikacja **S-Miles** (Hoymiles) — porównanie wartości w tej samej minucie.
- Własne obserwacje: zrzuty całego bloku co ~30 s od 14.08.2026, testy przy znanych obciążeniach (ładowanie auta 11,9 kW), bilans DC baterii przez zachód słońca.

Rejestry pochodzą z jednej instalacji: **HIT-10L-G3** (firmware 10502), stick **DTS-WL-G3** podłączony kablem, 3 trackery MPPT, bateria 16 kWh. Inne modele i wersje firmware mogą się różnić. Korzystasz na własne ryzyko; nic nie jest zapisywane bez Twojej komendy (MQTT albo CLI), a `ems.write: false` robi z dodatku czysty odczyt.

## Support

Hoymiles DTS Modbus jest darmowy i bez reklam. Jeśli pomógł Ci odczytać falownik Hoymiles lokalnie w Home Assistant, możesz postawić mi kawę:

[![Buy me a coffee on Ko-fi](https://img.shields.io/badge/Ko--fi-Buy%20me%20a%20coffee-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/strzempa)
[![Sponsor on GitHub](https://img.shields.io/badge/GitHub%20Sponsors-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/strzempa)
