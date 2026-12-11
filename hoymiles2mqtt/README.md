# Hoymiles HIT to MQTT

🇬🇧 Home Assistant add-on for the **Hoymiles HIT** hybrid inverter (with battery) through the **DTS-WL-G3** stick (Modbus TCP, port 502) → MQTT with discovery. PV per MPPT, phases, house load, battery (SOC, power), computed grid exchange, kWh counters for the Energy dashboard, optional PV forecast (Open-Meteo) and G13 tariff prices. Since 1.2.0 it also **controls the battery** over MQTT (`hoymiles/ems/set`: mode, SOC, power) — HA select/number entities included.

🇵🇱 Dodatek Home Assistant: falownik hybrydowy **Hoymiles HIT** (z magazynem) przez stick **DTS-WL-G3** (Modbus TCP, port 502) → MQTT z discovery. PV per MPPT, fazy, zużycie domu, bateria (SOC, moc), wyliczona wymiana z siecią, liczniki kWh do panelu Energia, opcjonalnie prognoza PV (Open-Meteo) i ceny G13. Od 1.2.0 także **sterowanie baterią** przez MQTT (`hoymiles/ems/set`: tryb, SOC, moc) — z encjami select/number w HA.

Documentation / dokumentacja: [DOCS.md](DOCS.md) (EN + PL) · register map / mapa rejestrów: [EN](../README.md) · [PL](../README.pl.md) · MIT license / licencja MIT.
