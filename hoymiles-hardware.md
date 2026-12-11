🇬🇧 [English](hoymiles-hardware.en.md) | 🇵🇱 **Polski**

# Hoymiles HIT + stick DTS-WL-G3 — część sprzętowa i sieciowa

Jak dostać się lokalnie do falownika **Hoymiles HIT-10L-G3** (hybryda 3-fazowa z baterią) bez chmury Hoymiles. Nic nie trzeba lutować ani dokładać — wystarczy stick, który i tak jest w zestawie, i sieć domowa.

## Co jest potrzebne

- Falownik Hoymiles HIT (tu: HIT-10L-G3, firmware 10502).
- Stick **DTS-WL-G3** (komunikacja Hoymiles) podłączony do sieci domowej — **kablem LAN** (zalecane; Wi-Fi też działa, ale jest mniej stabilne).
- Komputer albo Home Assistant w tej samej sieci (ta sama podsieć albo routing do sticka).
- Aplikacja **S-Miles** — tylko do porównania wartości i jako zapas do konfiguracji; lokalny dostęp jej nie potrzebuje.

## Co wystawia stick

- **Jedyny otwarty port TCP: 502 (Modbus TCP).** Nie ma lokalnego API HTTP ani MQTT.
- Unit id **1**.
- Dwie przestrzenie rejestrów: **SunSpec** (FC 0x03 od 40000) i **blok producenta** (FC 0x04 od 0x0000), do tego **rejestry holding z ustawieniami EMS** (FC 0x03, 306–311 i 4300–4306) — mapa w [`README.pl.md`](README.pl.md).
- Stick dalej wysyła dane do chmury Hoymiles; lokalny odczyt tego nie zmienia.

## Zachowanie sticka (ważne dla programisty)

| Cecha | Co z tym zrobić |
|---|---|
| **Jeden klient Modbus naraz** | Uruchamiaj jeden program czytający. Dwa naraz = ucięte odpowiedzi i zerwane połączenia u obu. Jeśli musisz — sprawdzaj id transakcji i ponawiaj. |
| **Zamyka gniazdo po każdej transakcji** | Każde zapytanie: nowe połączenie TCP → zapytanie → odpowiedź → zamknięcie. |
| **Milknie przy złym zakresie** (zamiast wyjątku Modbus) | Timeout ~5 s na transakcję; nie pytaj o zakresy spoza mapy. |
| **Maks. ~100 rejestrów na zapytanie** | Dziel odczyt na kawałki ≤ 100 (blok 0x0000–0x00C1 = 2 zapytania). |
| ~0,5 s na transakcję | Odczyt co 10 s jest bezpieczny; SunSpec model 1 / 702 czytaj raz, limit mocy co minutę. |
| **FC06 (zapis jednego rejestru) jest wykonywany, ale stick zamyka połączenie bez odpowiedzi** | Zapisuj przez **FC16** (write multiple, 1 rejestr) — dostaje potwierdzenie. Zawsze odczyt kontrolny. |
| Zerwanie połączenia wygląda różnie (macOS: czyste FIN, Linux: ECONNRESET) | Obsłuż oba jako „utracona próbka”, nie jako awarię programu. |

## Jak znaleźć falownik w sieci

Stick dostaje adres z DHCP, więc adres potrafi się zmienić.

1. **Najlepiej: rezerwacja DHCP** dla sticka na routerze — wtedy wpisujesz stały adres i start jest natychmiastowy.
2. **Po MAC:** prefiks (OUI) Hoymiles to **`48:4D:25`** — szukaj go w tablicy ARP / liście klientów DHCP routera.
3. **Po numerze seryjnym:** zapytaj kandydata o SunSpec model 1 (FC 0x03, od 40000) i porównaj numer seryjny z tabliczką falownika. To jedyna pewna weryfikacja — inne urządzenie z portem 502 (np. inny falownik, konwerter Modbus) też odpowie.
4. Gdy nic nie pomaga: skan podsieci na porcie 502 i sprawdzenie numeru seryjnego u każdego, kto odpowie.

Program w [strzempa/HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor) (`hoymiles_hit.py`) robi kroki 2–4 automatycznie i zapamiętuje ostatni adres.

## Weryfikacja, że działa

1. `nc -vz <adres-sticka> 502` — port otwarty.
2. Odczyt SunSpec: rejestry 40000–40001 muszą dać ASCII `SunS`.
3. Odczyt bloku FC 0x04 od 0x0000 (100 rejestrów) — w dzień 0x001D / 0x0020 / 0x0023 (moc MPPT) powinny być > 0.
4. Porównaj z S-Miles **w tej samej minucie**, najlepiej przy dużym, znanym obciążeniu (np. czajnik, ładowanie auta) — przy 500–900 W różnice łatwo zbyć jako szum.

## Bezpieczeństwo

- Zapis ustawień EMS (tryb, docelowy SOC, moc ładowania/rozładowania) przez stick działa (sprawdzone 12.2026, sekcja 6 README). Gdy działa dodatek, wysyłaj komendy przez MQTT (`hoymiles/ems/set`, README „Sterowanie baterią przez MQTT”) — stick obsługuje jednego klienta; bez dodatku użyj [`hoymiles-ems`](hoymiles2mqtt/hoymiles_ems.py): najpierw kopia, trzymaj się własnych granic (minimalny SOC, maks. moc ładowania z sieci, zabezpieczenie przyłącza) i nie zapisuj co kilka sekund — ustawienia mogą trafiać do pamięci flash.
- Port 502 nie ma żadnej autoryzacji — **nie wystawiaj go do internetu**. Dostęp zdalny tylko przez VPN (np. Tailscale / WireGuard). Każdy w Twojej sieci LAN może zmienić tryb baterii.
- Zostaw S-Miles jako zapas: gdy padnie stick albo Twój sterownik, tryb da się przełączyć z aplikacji.

## Co dalej (software)

- Mapa rejestrów: [`README.pl.md`](README.pl.md).
- Home Assistant: [`home-assistant.md`](home-assistant.md).
