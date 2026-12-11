# Hoymiles HIT to MQTT

🇬🇧 Home Assistant add-on for the **Hoymiles HIT** hybrid inverter (with battery) through the **DTS-WL-G3** stick (Modbus TCP, port 502) → MQTT with discovery. PV per MPPT, phases, house load, battery (SOC, power), computed grid exchange, kWh counters for the Energy dashboard, optional PV forecast (Open-Meteo) and G13 tariff prices. **Read-only** — to change the battery mode locally see `tools/hoymiles_ems.py` in the repository.

🇵🇱 Dodatek Home Assistant: falownik hybrydowy **Hoymiles HIT** (z magazynem) przez stick **DTS-WL-G3** (Modbus TCP, port 502) → MQTT z discovery. PV per MPPT, fazy, zużycie domu, bateria (SOC, moc), wyliczona wymiana z siecią, liczniki kWh do panelu Energia, opcjonalnie prognoza PV (Open-Meteo) i ceny G13. **Tylko odczyt** — lokalna zmiana trybu baterii: `tools/hoymiles_ems.py` w repozytorium.

Documentation / dokumentacja: [DOCS.md](DOCS.md) (EN + PL) · register map / mapa rejestrów: [EN](../README.md) · [PL](../README.pl.md) · MIT license / licencja MIT.
