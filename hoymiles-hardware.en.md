🇬🇧 **English** | 🇵🇱 [Polski](hoymiles-hardware.md)

# Hoymiles HIT + DTS-WL-G3 stick — hardware and network

How to reach a **Hoymiles HIT-10L-G3** inverter (three-phase hybrid with battery) locally, without the Hoymiles cloud. No soldering, no extra hardware — the stick that ships with the inverter and your home network are enough.

## What you need

- A Hoymiles HIT inverter (here: HIT-10L-G3, firmware 10502).
- The **DTS-WL-G3** stick (Hoymiles communication) connected to your home network — **by LAN cable** (recommended; Wi-Fi works too, but is less stable).
- A computer or Home Assistant on the same network (same subnet or routed to the stick).
- The **S-Miles** app — only to compare values and as a fallback for configuration; local access doesn't need it.

## What the stick exposes

- **The only open TCP port: 502 (Modbus TCP).** No local HTTP or MQTT API.
- Unit id **1**.
- Two register spaces: **SunSpec** (FC 0x03 from 40000) and the **vendor block** (FC 0x04 from 0x0000), plus **holding registers with the EMS settings** (FC 0x03, 306–311 and 4300–4306) — map in [`README.md`](README.md).
- The stick keeps sending data to the Hoymiles cloud; local access doesn't change that.

## Stick behaviour (important for developers)

| Trait | What to do about it |
|---|---|
| **One Modbus client at a time** | Run one reader. Two at once = truncated replies and dropped connections for both. If you must, check the transaction id and retry. |
| **Closes the socket after every transaction** | Every request: new TCP connection → request → reply → close. |
| **Goes silent on a bad range** (instead of a Modbus exception) | ~5 s timeout per transaction; don't ask for ranges outside the map. |
| **Max. ~100 registers per request** | Split reads into chunks ≤ 100 (block 0x0000–0x00C1 = 2 requests). |
| ~0.5 s per transaction | Reading every 10 s is safe; read SunSpec model 1 / 702 once, the power limit once a minute. |
| **FC06 (write single) is executed, but the stick closes the connection without replying** | Write with **FC16** (write multiple, 1 register) — it is acknowledged. Always read back. |
| A dropped connection looks different (macOS: clean FIN, Linux: ECONNRESET) | Treat both as a "lost sample", not as a program failure. |

## Finding the inverter on the network

The stick gets its address from DHCP, so it can change.

1. **Best: a DHCP reservation** for the stick on your router — enter a fixed address and start-up is instant.
2. **By MAC:** the Hoymiles OUI prefix is **`48:4D:25`** — look for it in the ARP table / the router's DHCP client list.
3. **By serial number:** ask a candidate for SunSpec model 1 (FC 0x03, from 40000) and compare the serial with the inverter's nameplate. This is the only reliable check — any other device with port 502 (another inverter, a Modbus gateway) will answer too.
4. If nothing helps: scan the subnet on port 502 and check the serial of everyone who answers.

The program in [strzempa/HoymilesMonitor](https://github.com/strzempa/HoymilesMonitor) (`hoymiles_hit.py`) does steps 2–4 automatically and remembers the last address.

## Checking that it works

1. `nc -vz <stick-address> 502` — port open.
2. SunSpec read: registers 40000–40001 must give ASCII `SunS`.
3. Read the FC 0x04 block from 0x0000 (100 registers) — in daylight 0x001D / 0x0020 / 0x0023 (MPPT power) should be > 0.
4. Compare with S-Miles **in the same minute**, ideally with a large known load (kettle, EV charging) — at 500–900 W differences are easy to dismiss as noise.

## Safety

- Writing the EMS settings (mode, target SOC, charge/discharge power) works through the stick (verified 12.2026, section 6 of the README). With the add-on running, send commands over MQTT (`hoymiles/ems/set`, README "Battery control over MQTT") — the stick serves one client; without it use [`hoymiles-ems`](hoymiles2mqtt/hoymiles_ems.py): back up first, stay within your own limits (minimum SOC, max. grid charge power, fuse rating), and don't write every few seconds — the settings may be stored in flash.
- Port 502 has no authentication at all — **never expose it to the internet**. Remote access only via VPN (e.g. Tailscale / WireGuard). Anyone on your LAN can change the battery mode.
- Keep S-Miles as a fallback: if the stick or your controller fails, you can still switch modes from the app.

## Next (software)

- Register map: [`README.md`](README.md).
- Home Assistant: [`home-assistant.en.md`](home-assistant.en.md).
