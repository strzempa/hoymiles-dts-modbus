🇬🇧 **English** | 🇵🇱 [Polski](home-assistant.md)

# Hoymiles HIT in Home Assistant — step by step

How to connect a **Hoymiles HIT** inverter (through the DTS-WL-G3 stick, Modbus TCP) to Home Assistant so that the **Energy** dashboard, power flow cards and automations work — without the Hoymiles cloud.

The architecture used here:

```mermaid
flowchart LR
    INV["HIT inverter"] --- STICK["DTS-WL-G3 stick"]
    STICK -->|"Modbus TCP :502 (read)"| ADDON["hoymiles2mqtt add-on (Python)"]
    ADDON -->|"MQTT (Mosquitto)"| HA["Home Assistant (MQTT Discovery)"]
    HA -.->|"optional: FC16 write (tools/hoymiles_ems.py)"| STICK
```

The add-on is a local HAOS add-on: every 10 s it reads the vendor block (map in [`README.md`](README.md)), flattens the result to JSON, publishes it to MQTT and announces the entities via **MQTT Discovery** — nothing goes into `configuration.yaml`. The reading logic lives in `hoymiles_hit.py` from [strzempa/HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor).

You can also use HA's built-in **Modbus** integration and define the registers from the map by hand — but then you have to respect the 100-register limit, the signs (`s16`) and compute the grid power yourself (template).

---

## 1. Stick: network

1. Connect the stick **by LAN cable** and make a **DHCP reservation** on your router (fixed address).
2. Check the port: `nc -vz <stick-address> 502`.
3. **Stop every other Modbus reader** (a logger on your computer etc.) — the stick serves one client.

Details: [`hoymiles-hardware.en.md`](hoymiles-hardware.en.md).

## 2. Home Assistant: MQTT broker

1. **Settings → Add-ons (Apps) → Store** → **Mosquitto broker** → Install, enable *Start on boot* and *Watchdog*.
2. **Settings → Devices & services**: HA discovers **MQTT** → Configure → confirm.

## 3. The `hoymiles2mqtt` reader add-on

The code is in [`hoymiles2mqtt/`](hoymiles2mqtt), and this repository is a **Home Assistant add-on repository**.

1. **Settings → Add-ons → Store → ⋮ → Repositories** → add `https://github.com/strzempa/hoymiles-dts-modbus`.
2. Install **Hoymiles HIT to MQTT** → Configuration → Start.
3. Options worth setting:

   | Option | Meaning |
   |---|---|
   | `host` | stick address or `auto` (search by MAC / serial number) |
   | `serial` | inverter serial to confirm it's the right host (empty = any) |
   | `interval` | read interval in seconds (10 s) |
   | `base_topic` | e.g. `hoymiles` → `hoymiles/state`, `hoymiles/availability` |
   | `forecast` | PV forecast from Open-Meteo (installation coordinates) |
   | `tariff_g13` | G13 net rates from your bill → import price sensor |

4. Good read-loop behaviour (proven in practice):
   - read error → **don't overwrite** the MQTT state (HA keeps the last good value),
   - after 3 errors in a row → `availability = offline` (entities "unavailable"),
   - after 6 errors → search for the stick again (address change, stick restart).

Full add-on documentation: [`hoymiles2mqtt/DOCS.md`](hoymiles2mqtt/DOCS.md#english).

## 4. Entities worth having

| Entity (example) | Source | Notes |
|---|---|---|
| PV power | 0x00BF | + per MPPT 0x001D / 0x0020 / 0x0023 |
| house load | **0x00B6** (active power) | do **not** compute it from 0x005C–0x005E as reactive power — see the warning in the README |
| inverter AC power | sum of 0x004A–0x004C | signed |
| **grid** | **computed**: AC − house | positive = export; split into `import` and `export` (two non-negative entities) |
| battery power | 0x00C1 | **+ = discharging, − = charging**; split into `charging` and `discharging` |
| SOC | 0x009F | % |
| phase voltages / currents, temperatures | README sections 3.2–3.4, SunSpec 701 | as diagnostic entities |
| EMS mode and settings | FC03 306–311, 4300–4306 | read with `tools/hoymiles_ems.py read` (README section 6) |

**Read currents as `s16`** — otherwise small negative currents show up as ~655 A.

## 5. Energy dashboard

The inverter doesn't expose kWh counters (or we haven't found them), so energy has to be **integrated from power**:

- trapezoidal rule per sample, **don't bridge gaps > 2 min** (missing data is better than invented kWh),
- persist the counters (e.g. in the add-on's `/data`) so they survive restarts,
- entities with `device_class: energy`, `state_class: total_increasing`, unit kWh.

| Energy dashboard | Entity |
|---|---|
| Grid → Grid consumption | import energy (computed grid power < 0) |
| Grid → Return to grid | export energy (grid power > 0) |
| Solar panels → Production | PV energy |
| Battery → Energy into / out of the battery | charge / discharge energy |

The first bars appear after a full hour. History from an earlier logger can be imported into HA statistics via the `recorder/import_statistics` websocket.

## 6. Power flow card (Power Flow Card Plus, HACS)

The built-in `energy-distribution` card shows **totals since midnight**, not live power. For "live" use **Power Flow Card Plus** (HACS → Frontend):

```yaml
type: custom:power-flow-card-plus
entities:
  grid:
    entity:
      consumption: sensor.hoymiles_hit_grid_import_power    # import power (W, ≥ 0)
      production: sensor.hoymiles_hit_grid_export_power     # export power (W, ≥ 0)
  solar:
    entity: sensor.hoymiles_hit_pv_power
  battery:
    entity:
      # NOTE: in PFC+ for the BATTERY consumption = power FROM the battery (discharging),
      # production = power INTO the battery (charging) — the opposite of intuition.
      consumption: sensor.hoymiles_hit_battery_discharge_power
      production: sensor.hoymiles_hit_battery_charge_power
    state_of_charge: sensor.hoymiles_hit_battery_soc
  home:
    entity: sensor.hoymiles_hit_load_power
    override_state: true   # show measured load, not the card's own calculation
```

These are the `hoymiles2mqtt` entity ids — if you renamed entities, use yours.

## 7. Controlling the battery locally (optional)

Since 12.2026 the EMS settings can be **written** locally (README section 6). A typical setup in Home Assistant:

```mermaid
flowchart LR
    PRICE["tariff zone / market price"] --> DEC{"what now?"}
    SOC["battery SOC"] --> DEC
    FC["PV forecast"] --> DEC
    DEC -->|cheap| CH["4303 = target, 4304 = power, 4300 = 4"]
    DEC -->|expensive| DIS["4305 = stop SOC, 4306 = power, 4300 = 5"]
    DEC -->|normal| SU["4301 = min SOC, 4300 = 0"]
    CH & DIS & SU --> WR["shell_command → tools/hoymiles_ems.py write …"]
    WR --> RB["read-back + notification on error"]
```

- Call `tools/hoymiles_ems.py` from a `shell_command`, write only on changes (a few times a day), always read back.
- Keep S-Miles as a fallback: if the stick stops answering, switch modes from the app.

## 8. Good practice

- **One Modbus client.** The add-on in HA = the only reader (a writer must retry if it collides).
- **Drop suspicious samples** (500 V grid, 24 Hz, 655 A current) instead of publishing them.
- Compare with S-Miles **in the same minute** and with a large known load.
- Exclude "noisy" entities (e.g. instantaneous PV→AC efficiency) from the recorder — many writes, little value.
- The **AI mode** in S-Miles charges the battery from the grid by itself (e.g. in cheap hours) and sells it to the grid in the evening. Large grid import with zero PV can be the AI plan, not an error — for "PV surplus" automations compute the surplus as export minus battery discharge, and only with PV > ~300 W.
- If grid charging loads the phases too much (fuse), lower the charge power: locally with register 4304 (grid charge) / 306 (battery max.), or via Hoymiles service.

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| truncated replies, random errors | a second Modbus client — stop it |
| no reply after changing the range | the stick goes silent on a bad range — go back to the map, max 100 registers |
| entities "unavailable" after a router restart | the stick got a new address — DHCP reservation or `host: auto` |
| house load too high at night, EV charging too low | you compute √(S²−Q²) from 0x005C–0x005E — that's active power, use 0x00B6 |
| current ~655 A | current read unsigned — use `s16` |
| grid doesn't match the meter | grid is computed (AC − house); a ~65 W difference is the inverter's own consumption |
| a write "fails" but the value changed | you used FC06 — the stick executes it without replying; use FC16 |
