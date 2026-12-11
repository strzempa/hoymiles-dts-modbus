#!/usr/bin/env python3
"""Read / WRITE the EMS (battery) settings of a Hoymiles HIT-G3 inverter locally over Modbus TCP
through the DTS-WL-G3 stick -- no S-Miles cloud needed. Standard library only.

Tested on one HIT-10L-G3 + DTS-WL-G3 (12.2026). Writing changes how your battery behaves:
make a backup first, stay within your own limits, write rarely (it may go to flash).

  hoymiles_ems.py --host 192.0.2.10 read
  hoymiles_ems.py --host 192.0.2.10 backup ems-backup.json
  hoymiles_ems.py --host 192.0.2.10 write 4303=60 4304=300 4300=4     # grid charge to 60 % at 3 kW
  hoymiles_ems.py --host 192.0.2.10 write 4300=0                      # back to self-use
  hoymiles_ems.py --host 192.0.2.10 restore ems-backup.json

Register map: see section 6 of the README. Writes use FC16 (the stick executes FC06 too, but drops
the connection without a reply).

PL: Odczyt i ZAPIS ustawień EMS (baterii) falownika Hoymiles HIT-G3 lokalnie przez Modbus TCP i stick
DTS-WL-G3 — bez chmury S-Miles. Polecenia jak wyżej: read (odczyt), backup PLIK (kopia), write REJ=WART
(zapis, tryb 4300 zawsze na końcu, potem odczyt kontrolny), restore PLIK (przywrócenie). Zapis zmienia
pracę baterii: najpierw kopia, trzymaj się własnych granic, zapisuj rzadko (może trafiać do flash).
Mapa rejestrów: sekcja 6 README.pl.md.
"""
import argparse
import json
import socket
import struct
import sys
import time

PORT, UNIT = 502, 1
BLOCKS = [(306, 6), (4300, 7)]
NAMES = {306: "max_charge_power_x0.1pct", 307: "max_discharge_power_x0.1pct", 308: "soc_max", 309: "soc_min",
         310: "low_soc_grid_charge_W", 311: "low_soc_grid_charge_start_soc", 4300: "ems_mode",
         4301: "self_use_min_soc", 4302: "backup_soc", 4303: "grid_charge_target_soc",
         4304: "grid_charge_power_x0.1pct", 4305: "grid_discharge_stop_soc", 4306: "grid_discharge_power_x0.1pct"}
MODES = {0: "self-use", 3: "off-grid", 4: "grid charge", 5: "grid discharge"}
# conservative write whitelist -- adjust to your installation
ALLOWED = {4300: {0, 4, 5}, 4301: range(10, 101), 4303: range(10, 101), 4304: range(0, 1001),
           4305: range(10, 101), 4306: range(0, 1001), 306: range(0, 1001), 307: range(0, 1001)}


class ModbusError(Exception):
    pass


class Stick:
    """The DTS stick serves one client and closes the socket after every transaction -- reconnect each time,
    check the transaction id (another client's reply can arrive) and retry when busy."""

    def __init__(self, host, port=PORT, unit=UNIT):
        self.host, self.port, self.unit, self.tid = host, port, unit, 0

    def transact(self, pdu, tries=6):
        last = None
        for i in range(tries):
            self.tid = (self.tid + 1) & 0xFFFF
            adu = struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, self.unit) + pdu
            try:
                s = socket.create_connection((self.host, self.port), timeout=5)
                try:
                    s.sendall(adu)
                    head = b""
                    while len(head) < 6:
                        c = s.recv(6 - len(head))
                        if not c:
                            raise ModbusError("connection closed")
                        head += c
                    tid, _proto, length = struct.unpack(">HHH", head)
                    body = b""
                    while len(body) < length:
                        c = s.recv(length - len(body))
                        if not c:
                            break
                        body += c
                finally:
                    s.close()
                if tid != self.tid:
                    raise ModbusError("reply for another transaction")
                if len(body) < 2:
                    raise ModbusError("short reply")
                if body[1] & 0x80:
                    raise ModbusError("modbus exception %d" % body[2])  # not retried
                return body
            except ModbusError as e:
                if "exception" in str(e):
                    raise
                last = e
            except OSError as e:
                last = e
            time.sleep(1.5 + i)
        raise ModbusError("no answer from the stick: %s" % last)

    def read(self, start, n):
        for _ in range(4):
            body = self.transact(struct.pack(">BHH", 3, start, n))
            if body[1] == 3 and body[2] == 2 * n and len(body) >= 3 + 2 * n:
                return list(struct.unpack(">%dH" % n, body[3:3 + 2 * n]))
            time.sleep(1.5)
        raise ModbusError("bad length reading %d" % start)

    def write(self, reg, value):
        body = self.transact(struct.pack(">BHHBH", 16, reg, 1, 2, value), tries=3)
        if body[1] != 16 or struct.unpack(">HH", body[2:6]) != (reg, 1):
            raise ModbusError("write %d=%d not acknowledged" % (reg, value))


def read_all(st):
    out = {}
    for start, n in BLOCKS:
        out.update({start + i: v for i, v in enumerate(st.read(start, n))})
        time.sleep(0.5)
    return out


def pretty(regs):
    d = {"%d %s" % (r, NAMES.get(r, "")): v for r, v in sorted(regs.items())}
    d["mode"] = MODES.get(regs.get(4300), "other (%s)" % regs.get(4300))
    return d


def apply(st, changes):
    for r, v in changes.items():
        if r not in ALLOWED or v not in ALLOWED[r]:
            raise ModbusError("%d=%d outside the whitelist" % (r, v))
    before = read_all(st)
    for r in sorted(changes, key=lambda x: (x == 4300, x)):  # thresholds first, mode last
        if before.get(r) != changes[r]:
            st.write(r, changes[r])
            time.sleep(1.0)
    time.sleep(2.0)
    after = read_all(st)
    return {"before": pretty(before), "after": pretty(after),
            "ok": all(after.get(r) == v for r, v in changes.items())}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", required=True, help="IP of the DTS stick")
    ap.add_argument("cmd", choices=["read", "backup", "write", "restore"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    st = Stick(a.host)
    try:
        if a.cmd == "read":
            res = pretty(read_all(st))
        elif a.cmd == "backup":
            regs = read_all(st)
            json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "registers": {str(k): v for k, v in regs.items()}},
                      open(a.args[0], "w"), indent=1)
            res = pretty(regs)
        elif a.cmd == "write":
            res = apply(st, {int(x.split("=")[0]): int(x.split("=")[1]) for x in a.args})
        else:
            saved = json.load(open(a.args[0]))["registers"]
            res = apply(st, {int(r): int(v) for r, v in saved.items() if int(r) in ALLOWED})
        print(json.dumps(res, indent=1))
    except (ModbusError, OSError, ValueError, IndexError) as e:
        print("error:", e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
