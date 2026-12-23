# Changelog

## 1.2.7 — 23.12.2026
- 🇬🇧 **Battery voltage fixed.** `battery_voltage` was read from 0x003A (380–452 V), which is most likely the inverter's high-voltage DC bus. It now comes from 0x002E (50–57 V): multiplied by the battery current (0x0030:0x0031) it gives the battery power, with a median ratio of 1.0004 over 139,840 samples. The entity and the MQTT key keep their names, so the Home Assistant history shows a step from about 400 V to about 53 V.
- 🇵🇱 **Poprawione napięcie baterii.** `battery_voltage` pochodziło z rejestru 0x003A (380–452 V), a to najpewniej wysokonapięciowa szyna DC falownika. Teraz pochodzi z 0x002E (50–57 V): pomnożone przez prąd baterii (0x0030:0x0031) daje moc baterii, mediana stosunku 1,0004 na 139 840 próbkach. Encja i klucz MQTT mają te same nazwy, więc w historii Home Assistant widać skok z około 400 V na około 53 V.

## 1.2.6 — 14.12.2026
- 🇬🇧 **One Modbus client for reading and EMS writes.** EMS commands used to open their own connections with their own transaction counter. The stick passes a late serial reply to whichever socket comes next, so the live reads got errors like "reply out of step" and "wrong function". Writes now go through the same client as the reads (new `ModbusTCP.write_register`, FC16), with a 0.25 s gap between connections. A reply that belongs to an earlier transaction is dropped and the request is sent once more, instead of losing the sample. A command that changes nothing no longer reads the registers back twice: 2 connections instead of 6.
- 🇵🇱 **Jeden klient Modbus do odczytu i zapisu EMS.** Komendy EMS otwierały własne połączenia z własnym licznikiem transakcji. Stick oddaje spóźnioną odpowiedź z magistrali następnemu połączeniu, więc odczyty na żywo dostawały błędy „reply out of step” i „wrong function”. Zapis idzie teraz tym samym klientem co odczyt (nowe `ModbusTCP.write_register`, FC16), z odstępem 0,25 s między połączeniami. Odpowiedź z wcześniejszej transakcji jest odrzucana i pytanie idzie jeszcze raz, zamiast tracić próbkę. Komenda bez zmian nie czyta już rejestrów dwa razy: 2 połączenia zamiast 6.

## 1.2.5 — 13.12.2026
- 🇬🇧 **Stick address priority (`hosts`).** The DTS-WL-G3 has two interfaces (Ethernet and Wi-Fi), each with its own IP. List them in order, e.g. `["192.168.1.50=cable", "192.168.1.51=wifi"]`: the first one that answers with the inverter's serial number wins, then the usual `auto` search. While running on a lower-priority address the add-on checks the higher ones every ~5 min and switches back by itself. New diagnostic entity "Połączenie falownika" (connection) shows the label of the address in use. Empty list = previous behaviour.
- 🇵🇱 **Kolejność adresów sticka (`hosts`).** DTS-WL-G3 ma dwa interfejsy (kabel i Wi-Fi), każdy z własnym IP. Wpisz je w kolejności, np. `["192.168.1.50=kabel", "192.168.1.51=wifi"]`: wygrywa pierwszy, który odpowie numerem seryjnym falownika, potem zwykłe szukanie jak przy `auto`. Na adresie niższym w kolejności dodatek co ~5 min sprawdza wyższe i sam na nie wraca. Nowa encja diagnostyczna „Połączenie falownika” pokazuje etykietę używanego adresu. Pusta lista = jak dotąd.

## 1.2.3 — 12.12.2026
- 🇬🇧 Less load on the stick: EMS settings are read every 30 cycles by default (`ems.read_every: 30`, 5 min at 10 s), was 6 (1 min). The stick serves one Modbus client and drops off the network more easily under frequent transactions. Commands still read back their result immediately.
- 🇵🇱 Mniejsze obciążenie sticka: ustawienia EMS domyślnie co 30 cykli (`ems.read_every: 30`, 5 min przy 10 s), było 6 (1 min). Stick obsługuje jednego klienta Modbus i przy częstych transakcjach łatwiej wypada z sieci. Komendy nadal od razu odczytują wynik.

## 1.2.2 — 12.12.2026
- 🇬🇧 Availability now follows the inverter: after an add-on restart without a reachable stick the entities stay `unavailable` instead of showing the last values as current.
- 🇵🇱 Dostępność odpowiada faktycznemu stanowi falownika: po restarcie dodatku bez działającego sticka encje są `unavailable`, a nie pokazują ostatnich wartości jako aktualnych.

## 1.2.1 — 11.12.2026
- 🇬🇧 `<base>/ems/result` now carries `before` (old values of the written registers) and `source` (optional `"source"` field of the command, e.g. `mcp`) — enough to keep a human-readable change history in Home Assistant. `hoymiles-mcp` tags its commands with `source: mcp`.
- 🇵🇱 `<baza>/ems/result` zawiera teraz `before` (poprzednie wartości zapisanych rejestrów) i `source` (opcjonalne pole `"source"` komendy, np. `mcp`) — wystarczy do czytelnej historii zmian w Home Assistant. `hoymiles-mcp` oznacza swoje komendy `source: mcp`.

## 1.2.0 — 11.12.2026
- 🇬🇧 **Battery control over MQTT.** The add-on reads the EMS settings every minute (`<base>/ems/state`, retained) and executes commands from `<base>/ems/set`: presets `normal` / `hold` / `charge` / `discharge` (also evcc batterymode 1/2/3/5), any mode (`{"mode":"peak_shaving"}`), single parameters or raw EMS registers. Parameters first, mode last, only what differs, then a read-back; result on `<base>/ems/result`. New HA entities: select "Tryb EMS", numbers for SOC thresholds and powers, diagnostic "Ostatnia komenda EMS". New options `ems.*` (write on by default). The add-on stays the stick's only Modbus client — other programs use MQTT.
- 🇬🇧 `hoymiles_mcp.py` (`hoymiles-mcp`): MCP server for MQTT — AI assistants read the broker and send whitelisted commands (`hoymiles_status`, `hoymiles_set`, `mqtt_read`, `mqtt_publish`), no Home Assistant needed.
- 🇵🇱 `hoymiles_mcp.py` (`hoymiles-mcp`): serwer MCP dla MQTT — asystenci AI czytają broker i wysyłają dozwolone komendy (`hoymiles_status`, `hoymiles_set`, `mqtt_read`, `mqtt_publish`), bez Home Assistant.
- 🇬🇧 `hoymiles_ems.py` (CLI `hoymiles-ems`, pip-installable) replaces `tools/hoymiles_ems.py` (kept as a shim); `Dockerfile.standalone` + `docker-compose.yml` for running without Home Assistant.
- 🇵🇱 **Sterowanie baterią przez MQTT.** Dodatek co minutę czyta ustawienia EMS (`<baza>/ems/state`, retained) i wykonuje komendy z `<baza>/ems/set`: presety `normal` / `hold` / `charge` / `discharge` (także batterymode evcc 1/2/3/5), dowolny tryb (`{"mode":"peak_shaving"}`), pojedyncze parametry albo surowe rejestry EMS. Najpierw parametry, tryb na końcu, tylko to, co się różni, potem odczyt kontrolny; wynik na `<baza>/ems/result`. Nowe encje HA: select „Tryb EMS”, number dla progów SOC i mocy, diagnostyczna „Ostatnia komenda EMS”. Nowe opcje `ems.*` (zapis domyślnie włączony). Dodatek pozostaje jedynym klientem Modbus sticka — inne programy używają MQTT.
- 🇵🇱 `hoymiles_ems.py` (CLI `hoymiles-ems`, instalacja z pip) zastępuje `tools/hoymiles_ems.py` (zostaje jako nakładka); `Dockerfile.standalone` + `docker-compose.yml` do uruchomienia bez Home Assistant.

## 1.1.6 — 27.11.2026
- 🇬🇧 First public version in the add-on repository (`repository.yaml`). No installation-specific data: `serial` empty (any SunSpec inverter), MAC = Hoymiles prefix, forecast disabled by default, no `history_seed.json`. Environment variables `HOYMILES_SERIAL`, `HOYMILES_MAC`, `HOYMILES_LAST_IP`, `BATTERY_CAPACITY_WH` for running outside HA.
- 🇵🇱 Pierwsza publiczna wersja w repozytorium dodatków (`repository.yaml`). Bez danych konkretnej instalacji: `serial` puste (dowolny falownik SunSpec), MAC = prefiks Hoymiles, prognoza domyślnie wyłączona, brak `history_seed.json`. Zmienne środowiskowe `HOYMILES_SERIAL`, `HOYMILES_MAC`, `HOYMILES_LAST_IP`, `BATTERY_CAPACITY_WH` dla uruchomienia poza HA.

## 1.1.x — 10–11.2026
- 🇬🇧 PV forecast (Open-Meteo + calibration), G13 zones and prices, energy counters, automatic stick discovery by S/N / MAC.
- 🇵🇱 Prognoza PV (Open-Meteo + kalibracja), strefy i ceny G13, liczniki energii, auto-wyszukiwanie sticka po S/N / MAC.
