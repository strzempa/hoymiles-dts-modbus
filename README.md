🇬🇧 **English** | 🇵🇱 [Polski](README.pl.md)

# Hoymiles HIT + DTS stick — Modbus TCP register map + Home Assistant integration

Register map of the **Hoymiles HIT-10L-G3** three-phase hybrid inverter (with battery), read locally over **Modbus TCP** through the **DTS-WL-G3** stick (port 502), plus a ready-to-install Home Assistant add-on (`hoymiles2mqtt`). Hoymiles publishes no map for the vendor block; everything below was reverse-engineered on one installation and cross-checked against physics (V×I = P per phase, sum of MPPTs = PV total, DC balance with the battery) and against the S-Miles app. The add-on is **read-only**; section 6 documents the **writable EMS settings** (mode, SOC limits, charge/discharge power) verified in 12.2026, with a small tool to change them locally.

> [!IMPORTANT]
> ## 🔎 LOOKING FOR INFORMATION ABOUT THE REMAINING REGISTERS — PLEASE HELP!
>
> This map was built by trial and observation on a single installation. **Many registers are still unknown (❓) or only probable (🟡).** If you know anything more, **get in touch** — every piece of information helps me and other Hoymiles owners.
>
> I'm especially looking for:
>
> - **energy counters** (daily / total: PV, grid, battery) — today energy has to be integrated from power,
> - **grid measurement** (import / export at the connection point) — I found no grid exchange register in the block,
> - battery / heatsink / BMS **temperatures** (candidates 0x0024, 0x0067–0x0069, 0x0071–0x0073),
> - the meaning of **0x0060, 0x00A2, 0x00A4, 0x0079–0x007B, 0x00E8–0x00F0** and status words **0x0005, 0x0019, 0x0025, 0x00F2–0x00F4**,
> - the remaining **holding registers** (section 6): where the Time-of-Use reserved SOC is stored, and the dry-contact registers,
> - official or unofficial Hoymiles **Modbus documentation** for HIT / HYS / HAS and the DTS-WL-G3 / DTS-Ultra sticks.
>
> **How to reach me:** open an [Issue](../../issues) or contact me via my GitHub profile [@strzempa](https://github.com/strzempa). S-Miles screenshots with the exact time, register numbers and values are welcome, even "I think".

**Documents:**

- [`README.md`](README.md) — register map (this file; Polish: [`README.pl.md`](README.pl.md)),
- [`hoymiles-hardware.en.md`](hoymiles-hardware.en.md) — DTS-WL-G3 stick, network, finding the inverter and talking to it,
- [`home-assistant.en.md`](home-assistant.en.md) — getting the inverter into Home Assistant (MQTT, Energy dashboard, cards),
- [`hoymiles2mqtt/`](hoymiles2mqtt) — **Home Assistant add-on** (installation below, read-only),
- [`tools/hoymiles_ems.py`](tools/hoymiles_ems.py) — read and **write** the EMS settings (mode, SOC limits, power) locally, without S-Miles (section 6).

## How it works — diagrams

### What talks to what

The DTS-WL-G3 stick is the only gateway to the inverter. It talks to the Hoymiles cloud (S-Miles) **and** answers Modbus TCP on the local network — both paths see and change the same registers.

```mermaid
flowchart TB
    subgraph CLOUD["☁️ Hoymiles cloud"]
        direction TB
        SMILES["S-Miles Cloud"]
        APP["📱 S-Miles app"]
    end
    subgraph HOME["🏠 Local network"]
        direction TB
        INV["⚡ HIT-10L-G3 inverter<br/>+ battery"]
        STICK["📡 DTS-WL-G3 stick<br/>Modbus TCP :502"]
        ADDON["🧩 hoymiles2mqtt add-on<br/>(reads every 10 s)"]
        TOOL["🛠️ tools/hoymiles_ems.py<br/>or your HA automation"]
        MQTT[("📨 MQTT broker<br/>Mosquitto")]
        HA["🏡 Home Assistant<br/>entities · Energy · automations"]
    end

    APP <--> SMILES
    SMILES <-->|"telemetry ↑ / settings ↓"| STICK
    INV <-->|internal bus| STICK
    STICK <-->|"FC03 / FC04 read → registers"| ADDON
    ADDON -->|"state JSON + discovery"| MQTT
    MQTT --> HA
    HA -->|"runs / triggers"| TOOL
    STICK <-->|"FC16 write (EMS mode, SOC, power)<br/>+ FC03 read-back"| TOOL
```

### Every possible direction of communication

| From → to | Path | What travels | Status |
|---|---|---|---|
| Inverter → Home Assistant | stick → Modbus TCP (FC03 SunSpec, FC04 vendor block) → add-on → MQTT | PV, AC, phases, house load, battery, SOC, temperatures (EMS settings: `tools/hoymiles_ems.py read`) | ✅ every 10 s |
| Home Assistant → inverter | your automation / `tools/hoymiles_ems.py` → Modbus TCP FC16 → stick | EMS mode (self-use / grid charge / grid discharge), target SOC, charge/discharge power | ✅ verified 12.2026 |
| S-Miles app → inverter | app → cloud → stick | mode, Time-of-Use windows, battery parameters | ✅ (vendor path) |
| S-Miles change → Home Assistant | cloud writes the registers → visible locally (e.g. 4300 = 7 for TOU) | the current mode set in the app | ✅ |
| Home Assistant change → S-Miles app | local write → inverter → stick telemetry → cloud | the app shows "forced charging / discharging" | ✅ |
| Inverter → cloud | stick → cloud (unchanged by local access) | telemetry for the S-Miles app | ✅ |

### Reading (every 10 s)

```mermaid
sequenceDiagram
    autonumber
    participant A as hoymiles2mqtt
    participant S as DTS stick :502
    participant I as Inverter
    participant M as MQTT / Home Assistant
    loop every 10 s
        A->>S: connect + FC04 0x0000 ×100
        S->>I: internal read
        I-->>S: values
        S-->>A: 200 bytes, then the stick closes the socket
        A->>S: new connection + FC04 0x0064 ×94
        S-->>A: 188 bytes, socket closed
        Note over A: check transaction id, function code and length<br/>drop the sample on any mismatch
        A->>M: hoymiles/state (flat JSON) → entities
    end
    Note over A,S: EMS settings (FC03 306–311, 4300–4306): read them with tools/hoymiles_ems.py read
```

### Writing (change the battery mode locally)

```mermaid
sequenceDiagram
    autonumber
    participant H as HA automation / hoymiles_ems.py
    participant S as DTS stick :502
    participant I as Inverter + battery
    participant C as S-Miles cloud / app
    H->>S: FC03 read 306–311, 4300–4306 (backup / "before")
    H->>S: FC16 4303 = target SOC
    H->>S: FC16 4304 = charge power (300 = 3 kW)
    H->>S: FC16 4300 = 4 (grid charge) — mode always last
    S->>I: new settings
    I-->>I: charges from the grid within seconds
    H->>S: FC03 read-back — confirm the values
    I-->>S: status
    S-->>C: telemetry
    C-->>C: app shows "forced charging"
    Note over I: stops by itself once SOC > 4303
    H->>S: FC16 4300 = 0 (back to self-use)
```

### EMS modes you can set (register 4300)

```mermaid
stateDiagram-v2
    direction LR
    SelfUse: 0 · Self-use<br/>battery follows the house<br/>never below 4301
    GridCharge: 4 · Grid charge<br/>to 4303 at power 4304
    GridDischarge: 5 · Grid discharge<br/>to 4305 at power 4306
    TOU: 7 · Time-of-Use<br/>windows set in S-Miles
    [*] --> SelfUse
    SelfUse --> GridCharge: cheap tariff / low price
    GridCharge --> SelfUse: target reached / window over
    SelfUse --> GridDischarge: expensive hour / high price
    GridDischarge --> SelfUse: stop SOC / window over
    SelfUse --> TOU: set from the S-Miles app
    TOU --> SelfUse: local write 4300 = 0
```

### What you can build with it

```mermaid
flowchart TB
    R["Local read<br/>(add-on)"] --> E["Energy dashboard<br/>PV · grid · battery · house"]
    R --> F["PV forecast<br/>(Open-Meteo, calibrated)"]
    R --> T["Tariff cost<br/>(e.g. G13 zones, RCE price)"]
    R --> P["Power flow cards<br/>live view"]
    W["Local write<br/>(FC16)"] --> C1["Charge from the grid<br/>in the cheap zone"]
    W --> C2["Sell from the battery<br/>in expensive hours"]
    W --> C3["Hold energy for the evening<br/>(raise 4301)"]
    W --> C4["Limit charge power<br/>when a phase is overloaded"]
    R --> O["Your optimiser<br/>(prices + forecast + SOC)"]
    O --> W
```

---

## Installing the add-on in Home Assistant

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fstrzempa%2Fhoymiles-dts-modbus)

1. **Settings → Add-ons → Add-on store → ⋮ → Repositories** → add `https://github.com/strzempa/hoymiles-dts-modbus`.
2. Install **Hoymiles HIT to MQTT**, leave `host: auto` (or enter the stick's IP) and start it. The **Mosquitto broker** add-on is required.
3. Details: [`hoymiles2mqtt/DOCS.md`](hoymiles2mqtt/DOCS.md#english) (English and Polish).

The code this map comes from (Modbus client, reader, logger, monitor for macOS/Linux): [strzempa/HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor) — file `hoymiles_hit.py`. These are observations from one installation, not manufacturer documentation. Status as of **17.10.2026** (add-on: 1.1.6, 27.11.2026).

Confidence markers:

- ✅ **confirmed**: checked by physics (V×I = P, sums, DC balance) or against the S-Miles app;
- 🟡 **probable**: matches observations, but no hard test;
- ❓ **unknown**: the register changes or holds a constant value, meaning not established.

---

## 1. Connection

- **Interface:** Modbus TCP, port **502** (the stick's only open TCP port), unit id **1**.
- **One client at a time.** A second client (another script, another logger) gets truncated responses or dropped connections.
- The stick **closes the socket after every transaction** — every request is a new TCP connection. For an invalid range it **does not return a Modbus exception, it just goes silent** — use a short timeout (≈ 5 s).
- **Max. ~100 registers per request** — above that the stick truncates or hangs. Read in chunks.
- Response time ~0.5 s per transaction; polling every **10 s** is safe.
- Hardware and network details: [`hoymiles-hardware.en.md`](hoymiles-hardware.en.md).

### Two register spaces

| Space | Function | Addresses | Contents |
|---|---|---|---|
| **SunSpec** | FC 0x03 (holding) | from **40000** (`"SunS"`) | identification, nameplate, status, temperatures, power limit |
| **Vendor block** | FC 0x04 (input) | **0x0000–0x00FF** | all live measurements: PV, AC, house, battery |

Firmware **10502** populates SunSpec models 1 / 702 / 703 / 704, but **AC measurements in model 701 stay at zero** — only states and two temperatures work in 701. Live measurements are only in the vendor block.

### Data types (vendor block)

| Type | Description |
|---|---|
| `u16` | unsigned word |
| `s16` | signed word (two's complement) — **this applies to currents too**: reading currents unsigned gives ~655 A for small negative values |
| `V ×0.1` | voltage in 0.1 V |
| `A ×0.01` | current in 0.01 A, **signed** |
| `W` | power in W, signed |
| `Hz ×0.01` | frequency in 0.01 Hz |
| `s32` | word pair: high (0 or −1 = 0xFFFF) + low; behaves like a sign-extended 32-bit value |

**Value 5** in many unused registers (0x0018, 0x001A, 0x0027–0x002D, …) looks like filler — the register measures nothing.

---

## 2. SunSpec (FC 0x03, from 40000) ✅

The model chain starts with the `SunS` signature at 40000–40001, followed by (model id, length) pairs. This inverter announces 5 models.

| Model | Field | Offset in model | Description | Confidence |
|---|---|---|---|---|
| 1 | Mn / Md / Opt / Vr / SN | 0 / 16 / 32 / 40 / 48 (ASCII) | manufacturer, model, options, firmware, serial number | ✅ |
| 701 | St / InvSt / ConnSt | 1 / 2 / 3 | state (0 OFF, 1 ON), inverter state (1 OFF, 2 SLEEPING, 3 RUNNING, 4 THROTTLED, 5 SHUTTING_DOWN, 6 FAULT, 7 STANDBY), grid connection (1 = yes) | ✅ |
| 701 | TmpAmb / TmpSnk | 33 / 35 (`s16`, °C) | ambient / heatsink temperature | 🟡 (realistic values, but "ambient" is inside the enclosure) |
| 701 | AC measurements | — | **always 0** in firmware 10502 | ✅ (do not use) |
| 702 | WMax / VAMax / VArMaxInj | 0 / 5 / 6 | rated power (W, VA, var) | ✅ |
| 704 | WMaxLimPctEna / WMaxLimPct | 12 / 13 | active power limit (enabled, %) | ✅ |
| 704 | WMaxLimPct_SF | 52 | scale factor for the limit (10^SF) | ✅ |

Offsets are counted from the start of the model data (model address + 2). Model 1, 702 and the model chain don't change — reading them once is enough; the power limit is a setting, once a minute is enough.

---

## 3. Vendor block (FC 0x04, 0x0000–0x00FF)

Map built from reads 14.08–24.09.2026 (≈ 140k dumps of the whole block every ~30 s, from night through full sun to 11.9 kW EV charging). Read in practice: **0x0000–0x00C1** (194 registers = 2 transactions).

### 3.1. PV — three MPPT trackers ✅

| Address | MPPT | Quantity | Type |
|---|---|---|---|
| 0x001B / 0x001C / 0x001D | 1 | voltage / current / power | V ×0.1 / A ×0.01 / W |
| 0x001E / 0x001F / 0x0020 | 2 | voltage / current / power | V ×0.1 / A ×0.01 / W |
| 0x0021 / 0x0022 / 0x0023 | 3 | voltage / current / power | V ×0.1 / A ×0.01 / W |
| **0x00BF** | — | **total PV power** | W (sum of MPPTs ±12 W) |

Check: V×I = P on every tracker; PV→AC efficiency is a steady 94.8–95.0 %. MPPT current can be slightly negative at night (−0.02…−0.31 A) — read as `s16`.

### 3.2. Inverter AC output (3 phases) ✅

| Address | L1 | L2 | L3 | Type |
|---|---|---|---|---|
| voltage | 0x0043 | 0x0044 | 0x0045 | V ×0.1 |
| current | 0x0046 | 0x0047 | 0x0048 | A ×0.01, signed |
| active power | 0x004A | 0x004B | 0x004C | W, signed |
| reactive power | 0x004E | 0x004F | 0x0050 | var, signed 🟡 |
| power (copy, `s32`) | 0x00C2:0x00C3 | 0x00C4:0x00C5 | 0x00C6:0x00C7 | W 🟡 (matches 0x004A–0x004C, r = 1.00) |
| frequency | 0x0041 | | | Hz ×0.01 |

AC power is **negative** when the inverter draws from the grid (e.g. charging the battery from the grid). Sum of phases = inverter output power.

### 3.3. Grid — voltages ✅, power exchange ❌ (not available)

| Address | Quantity | Type | Confidence |
|---|---|---|---|
| 0x003E / 0x003F / 0x0040 | grid voltage L1 / L2 / L3 | V ×0.1 | ✅ |
| 0x0042 | grid frequency | Hz ×0.01 | ✅ |
| 0x0090 / 0x0091 / 0x0092 | third set of phase voltages | V ×0.1 | 🟡 |
| 0x00D7 / 0x00D8 / 0x00D9 | fourth set of phase voltages | V ×0.1 | 🟡 |
| 0x00DA | frequency (copy) | Hz ×0.01 | 🟡 |

**Grid exchange power is not measured in any register found.** Checked at two operating points 2.4 kW of PV apart: no 16- or 32-bit register tracks (PV − house). It has to be **calculated**:

```
grid [W] = inverter AC power (0x004A+0x004B+0x004C) − house consumption (0x00B6)
           positive = export to the grid, negative = import
```

This also works with the battery active: AC power is measured on the AC side, so it includes what the battery delivers (the DC balance confirms it).

### 3.4. House consumption (load) ✅

| Address | L1 | L2 | L3 | Type |
|---|---|---|---|---|
| voltage | 0x0051 | 0x0052 | 0x0053 | V ×0.1 |
| current | 0x0054 | 0x0055 | 0x0056 | A ×0.01 |
| apparent power S | 0x0058 | 0x0059 | 0x005A | VA (S = V×I within 0.2 %) |
| **active power P** | **0x005C** | **0x005D** | **0x005E** | **W** |
| **total active power** | **0x00B6** | | | **W** (= sum of 0x005C–0x005E in every sample) |

> [!WARNING]
> **0x005C–0x005E are ACTIVE power, not reactive.** Easy to get wrong (they sit right after apparent power). Evidence: (a) their sum = 0x00B6 in every sample, (b) P/S grows with load like cos φ: 0.51 at 0.5–1 kVA (night, power supplies), 0.89 at 2–4 kVA, 0.998 at 11.9 kVA (EV charger). 0x00B6 matches "consumption" in S-Miles (11,869 W vs 11.89 kW). Treating them as reactive power and computing √(S²−Q²) yields **reactive instead of active power** — it overstates at night and shows 11.9 kW EV charging as ~750 W.

S-Miles does not add the inverter's own ~65 W consumption to the house — small differences from the app are normal.

### 3.5. Battery ✅ / 🟡

| Address | Quantity | Type | Confidence |
|---|---|---|---|
| **0x00C1** | **battery power (DC side)** | W, `s16` (with 0x00C0 as `s32`) | ✅ **positive = discharging, negative = charging** |
| 0x0033 | battery power (copy, ±12 W) | W, `s16` (with 0x0032 as `s32`) | ✅ |
| **0x009F** | **SOC** | % | ✅ (10–100; matches S-Miles) |
| 0x00B4 | SOC (copy) | % | ✅ |
| 0x003A / 0x003B | battery / DC bus voltage | V ×0.1 (380–452 V) | 🟡 |
| 0x003C | sum of 0x003A + 0x003B (DC bus voltage?) | V ×0.1 | 🟡 |
| 0x00D3 / 0x00D4 / 0x00F1 | more copies of battery voltage | V ×0.1 | 🟡 |
| 0x0031 | ±15,800, `r = 1.00` with battery power (with 0x0030 as `s32`) → **battery current**? | ? | ❓ |
| 0x00A4 | 0–8546, grows with SOC (r = 0.82) → **energy stored in the battery [Wh]**? | ? | ❓ |
| 0x002E | 500–571, correlates with SOC (r = 0.87) | ? | ❓ |
| 0x0024 | 283–389, correlates with SOC (r = 0.76) → **battery temperature ×0.1 °C**? | ? | ❓ |

How battery power was established: a dump of the whole block across sunset. 0x00C1 tracks (AC − PV × 0.95) with r = 0.9999 through the whole evening discharge, stays at 0 when the battery is full and idle, and the ratio to the AC side is constant (≈ 92 % — DC→AC losses). It is negative while charging, and every SOC increase in the data falls on a negative value.

**Battery capacity is not in any known register** (here: 16 kWh from the nameplate).

### 3.6. Temperatures and other candidates ❓

| Address | Range | Observation | Hypothesis |
|---|---|---|---|
| 0x0067 / 0x0068 / 0x0069 | 4–47 | slow-changing, like a temperature | temperatures (°C) — modules / phases? |
| 0x0071 / 0x0072 / 0x0073 | 33–62 | grow with PV (r ≈ 0.5–0.7) | heatsink / IGBT temperatures (°C)? |
| 0x006A / 0x006B / 0x006C | −65…+48 | signed, per phase | ? |
| 0x0060 | 5184–6279 | nearly constant, slightly with PV (r = 0.71); once matched export power — coincidence | ❓ |
| 0x0062 | 6445 / 6451 | two values | ❓ |
| 0x0064 | 9966–10008 | close to 10,000 | power factor ×10⁻⁴? |
| 0x0074 / 0x00FC | 1195–1216 | slow-changing | ❓ |
| 0x0079 / 0x007A / 0x007B | 0–11,741 | stepwise, few values, grow during the day | **daily MPPT 1–3 energy [Wh]**? |
| 0x007D / 0x007E / 0x007F | −378…+354 | signed, per phase | reactive power / imbalance? |
| 0x0080 / 0x0081 / 0x0082 | −35…+39 | signed, per phase | ❓ |
| 0x00A2 | 0–10,000 | ≈ 0.95 × sum of phase powers, 0 at night, ceiling 10,000 | available power / limit? |
| 0x00E8 / 0x00E9 / 0x00EA | 1603–2808 | per phase | ❓ |
| 0x00EB–0x00ED, 0x00EE–0x00F0 | ±160, −523…+556 | per phase, signed | ❓ |

### 3.7. Status words and constants ❓

| Address | Values | Hypothesis |
|---|---|---|
| 0x0005 | 8–13 | state / operating mode |
| 0x000E / 0x000F / 0x0010 | 0 / 1 | flags |
| 0x0019 | 0–7 | inverter state (like InvSt?) |
| 0x0025 | 0–3, r = 0.93 with PV | PV operating stage (night / start / production)? |
| 0x00F2 | 1474–1558 (4 values) | ❓ |
| 0x00F3 / 0x00F4 | 1–4 | battery / inverter operating mode? |
| 0x0030, 0x0032, 0x006D–0x006F, 0x00AE–0x00B3, 0x00C0–0x00C6 (even) | 0 / −1 | high words of `s32` values (sign) |
| 0x0000–0x0007, 0x000D, 0x0066, 0x0097, 0x0098, 0x00C9, 0x00CA | constants (e.g. 10300, 10000, 9009, 8720, 10200, 1011, 10106, 10071) | firmware / hardware versions, model? |
| 0x0076–0x0078 = 0x00F5, 0x00FA, 0x00FB | 508 / 149 / 708 (±1) | ❓ |

**Nothing was ever written.** It is unknown whether the vendor block or SunSpec 704 accepts writes through the stick — **don't test on a live installation without being sure**.

---

## 4. Important pitfalls

- **Don't salvage a truncated response.** A response short by an even number of bytes unpacks "correctly", and stitched pieces shift all following registers — you get a 500 V grid or 24 Hz instead of an error. Check the transaction id, function code, length and byte count; on mismatch **discard the sample**.
- **Currents are signed** (`s16`), including MPPT currents at night.
- **The grid is not in the registers** — only a calculation (section 3.3).
- **Energy (kWh) is not in the registers** (or we haven't found it) — integrate power (trapezoids, don't bridge gaps > 2 min).
- **The inverter's AI mode** (in S-Miles) charges the battery from the grid by itself and sells it back in the evening — AC power and battery power can be large with zero PV. That's normal, not a read error.
- **One Modbus client** — stop other loggers before connecting Home Assistant.

---

## 5. To do

- Find the energy counters (daily / total) — candidates 0x0079–0x007B.
- Confirm battery current (0x0030:0x0031), stored energy (0x00A4) and temperatures (0x0024, 0x0067–0x0069, 0x0071–0x0073) — compare with S-Miles in the same minute.
- Decode status words 0x0005, 0x0019, 0x0025, 0x00F2–0x00F4 (change the mode in S-Miles and watch the block).
- Check whether registers exist beyond 0x00FF and in other spaces (FC 0x03 below 40000).
- ~~Establish whether the working mode and battery parameters are visible locally~~ — yes, and writable (section 6).
- Find the Time-of-Use reserved SOC and the dry-contact registers (section 6.1).

---

## 6. Holding registers (FC 0x03) — EMS / battery settings, read ✅ and WRITE ✅

The settings S-Miles changes (working mode, SOC limits, charge/discharge power) live in holding registers and can be **read and written locally** through the same stick — no cloud. Map from [rutkowskikorneliusz/hoymiles-hit-modbus](https://github.com/rutkowskikorneliusz/hoymiles-hit-modbus) and PyPI `hoymiles-g3-modbus-tcp`; **writes verified on a real HIT-10L-G3 + DTS-WL-G3 in 12.2026** (each change confirmed in the S-Miles app).

| Reg | Meaning | Unit / values | Write tested |
|---|---|---|---|
| 258 | grid code (GCF) enabled | 0/1 | — |
| 259 | export limit | ×0.1 % (1000 = 100 %) | — (reported locked) |
| 306 / 307 | max. battery charge / discharge power | ×0.1 % | — |
| 308 / 309 | SOC max / min | % | — |
| 310 | grid charge power at low SOC | W | — |
| 311 | SOC at which low-SOC grid charging starts | % | — |
| **4300** | **EMS mode**: 0 self-use, 1 economic, 2 backup, 3 off-grid, 4 grid charge, 5 grid discharge, 6 peak shaving, 7 Time-of-Use, 8 AI — details in 6.1 | enum | ✅ all except 3 |
| 4301 | minimum SOC in self-use (the battery stops discharging at this level) | % | ✅ |
| 4302 | backup SOC | % | — |
| **4303** | grid charge: target SOC (charging stops when exceeded) | % | ✅ |
| **4304** | grid charge power | ×0.1 % of 10 kW (300 = 3.0 kW) | ✅ |
| **4305** | grid discharge: stop SOC | % | ✅ |
| **4306** | grid discharge power | ×0.1 % of 10 kW (300 = 3.0 kW) | ✅ |
| 4100–4102 | battery type / BMS / capacity | —, —, ×0.1 kWh | — |

What we observed:

- **Mode changes act within seconds** and S-Miles shows them (4300=4 → "forced charging", 4300=5 → "forced discharging", 0 → "self-consumption"). The cloud writes the same registers — changes made in S-Miles are visible locally.
- **Power scale differs from S-Miles TOU:** `4304=300` gave a steady **3.0 kW** into the battery, while the S-Miles Time-of-Use window set to "30 %" charged at about 1.7 kW.
- Grid charge stops once SOC exceeds 4303; grid discharge stops at 4305.
- **Use FC16** (write multiple, 1 register). The stick *executes* FC06 but closes the connection without replying.
- Write order: thresholds first, mode (4300) last. Read back afterwards.
- Writes may end up in flash — don't write every few seconds. A few changes per day is the same load S-Miles generates.
- At low SOC (20–22 %) the BMS SOC moves in steps (~5 min per 1 % at 3 kW) — don't use 1 % targets near the minimum for tests.

### 6.1. Every setting of the S-Miles web panel, mapped (12.2026)

Each setting below was written locally over Modbus (FC16) and checked in the S-Miles web panel (Settings → Battery settings), then restored. The panel shows whatever the inverter reports, so a local change appears there within seconds.

**4300 — working mode** (S-Miles API code = register + 1):

| 4300 | S-Miles panel | Parameters (registers) | Verified |
|---|---|---|---|
| 0 | Self-consumption | 4301 reserved SOC (min. SOC) | ✅ |
| 1 | Economic | 4307 reserved SOC; 4308 number of rate plans; 4309–4312 date range (month, day → month, day); per plan: weekday mask (bit 0 = Mon … bit 6 = Sun, 31 = Mon–Fri, 96 = Sat–Sun), peak window (h, m → h, m), prices, off-peak window, prices — first plan from 4313 | ✅ mode, 4307 |
| 2 | Backup | 4302 backup SOC | ✅ |
| 3 | Off-grid | — | ⚠️ not tested on purpose |
| 4 | Forced charging | 4303 target SOC, 4304 max. power ×0.1 % | ✅ |
| 5 | Forced discharging | 4305 stop SOC, 4306 max. power ×0.1 % | ✅ |
| 6 | Peak shaving | 4445 base SOC, 4446 reserved SOC, 4447 peak meter power (W) | ✅ 4446, 4447 |
| 7 | Time-of-use | 4448 number of periods; 12 registers per period from 4449: charge from (h, m), charge to (h, m), charge power %, charge stop SOC, discharge from (h, m), discharge to (h, m), discharge power %, discharge stop SOC | ✅ 4454 (charge stop SOC of period 1) |
| 8 | AI (S-Miles cloud plan) | — | ✅ mode |

Other registers:

- **306** max. battery charge power ×0.1 % — written and read back ✅ (not shown in the end-user panel; normally set by Hoymiles service).
- The Time-of-Use "reserved SOC" shown in the panel is **not** in 4445–4472 — not found yet.
- **Dry contacts** (alarm / load control / generator): 323 = 1, 324 = 0 look related, but writing 324 = 1 did not change the panel — not mapped.
- **250–349** hold grid-code / protection parameters (e.g. 259 export limit) — deliberately not touched.
- Panel actions without a local equivalent so far: inverter on / off / restart, firmware update. Not needed for day-to-day control.

**Bottom line:** everything the end-user panel lets you change about the battery can be done locally — the cloud is only needed for firmware and remote access.

Tool: [`tools/hoymiles_ems.py`](tools/hoymiles_ems.py) — `read`, `backup FILE`, `write REG=VAL …`, `restore FILE` (standard library only, whitelist of registers and ranges, read-back check). **Make a backup before the first write and use your own safety limits.**

---

## Changelog

- **11.12.2026:** section 6 — holding registers with EMS settings; local writes (mode 0/4/5, 4303–4306) verified on a real HIT-10L-G3 and confirmed in S-Miles; `tools/hoymiles_ems.py`.
- **27.11.2026:** the repository is now a Home Assistant add-on repository (`hoymiles2mqtt` 1.1.6, read-only); README in English and Polish.
- **17.10.2026:** first version of the repo: map from `hoymiles_hit.py` (HoymilesMonitor) and the `hoymiles2mqtt` add-on 1.1.3; statistics of the whole 0x0000–0x00FF block from ≈ 35k dumps (14.08–24.09.2026) → candidate tables ❓.
- **16.10.2026:** currents read as `s16` (previously ~655 A for small negative currents).
- **24.09.2026:** 0x005C–0x005E identified as the house's active power (previously wrongly as reactive).

---

## Sources and thanks

- **SunSpec** specification (models 1, 701–704) — sunspec.org.
- Holding register map: [rutkowskikorneliusz/hoymiles-hit-modbus](https://github.com/rutkowskikorneliusz/hoymiles-hit-modbus), PyPI `hoymiles-g3-modbus-tcp`.
- **S-Miles** app (Hoymiles) — comparison of values in the same minute.
- Own observations: whole-block dumps every ~30 s since 14.08.2026, tests at known loads (11.9 kW EV charging), battery DC balance across sunset.

Registers come from one installation: **HIT-10L-G3** (firmware 10502), **DTS-WL-G3** stick connected by cable, 3 MPPT trackers, 16 kWh battery. Other models and firmware versions may differ. Use at your own risk; the add-on only reads, and `tools/hoymiles_ems.py` writes only when you tell it to. License: MIT ([LICENSE](LICENSE)).

## Support

Hoymiles DTS Modbus is free and has no ads. If it helped you read your Hoymiles inverter locally in Home Assistant, you can buy me a coffee:

[![Buy me a coffee on Ko-fi](https://img.shields.io/badge/Ko--fi-Buy%20me%20a%20coffee-FF5E5B?logo=ko-fi&logoColor=white)](https://ko-fi.com/strzempa)
[![Sponsor on GitHub](https://img.shields.io/badge/GitHub%20Sponsors-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/strzempa)
