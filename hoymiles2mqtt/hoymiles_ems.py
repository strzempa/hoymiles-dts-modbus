#!/usr/bin/env python3
"""Read / WRITE the EMS (battery) settings of a Hoymiles HIT-G3 inverter locally over Modbus TCP
through the DTS-WL-G3 stick -- no S-Miles cloud needed. Standard library only.

Used three ways:
  * as a command line tool:   hoymiles-ems --host 192.0.2.10 read
  * as a Python library:      import hoymiles_ems
  * inside the hoymiles2mqtt add-on / container, which owns the stick and takes
    commands over MQTT (<base>/ems/set) -- see the README, "MQTT control API".

  hoymiles-ems --host 192.0.2.10 read
  hoymiles-ems --host 192.0.2.10 backup ems-backup.json
  hoymiles-ems --host 192.0.2.10 set charge --soc 60 --power 3000   # grid charge to 60 % at 3 kW
  hoymiles-ems --host 192.0.2.10 set hold                           # keep the battery (no discharge)
  hoymiles-ems --host 192.0.2.10 set discharge --soc 30 --power 5000 # sell to the grid down to 30 %
  hoymiles-ems --host 192.0.2.10 set normal                         # back to self-use
  hoymiles-ems --host 192.0.2.10 mode peak_shaving
  hoymiles-ems --host 192.0.2.10 write 4303=60 4304=300 4300=4
  hoymiles-ems --host 192.0.2.10 restore ems-backup.json

Only ONE Modbus client can talk to the stick at a time. If the hoymiles2mqtt add-on/container
is running, do not run this tool against the stick -- publish to <base>/ems/set instead
(or use --mqtt, which does exactly that).

Register map: section 6 of the README. Writes use FC16 (the stick executes FC06 too, but drops
the connection without a reply). Parameters are written first, the mode (4300) last, then
everything is read back.

PL: Odczyt i ZAPIS ustawień EMS (baterii) falownika Hoymiles HIT-G3 lokalnie przez Modbus TCP
i stick DTS-WL-G3 — bez chmury S-Miles. Narzędzie CLI, biblioteka Pythona i silnik zapisu
dodatku hoymiles2mqtt (komendy MQTT <base>/ems/set). Presety: normal (zużycie własne),
hold (bateria stoi), charge (ładowanie z sieci), discharge (rozładowanie do sieci).
Stick obsługuje jednego klienta: gdy działa dodatek/kontener, używaj MQTT (--mqtt).
"""
import argparse
import json
import os
import socket
import struct
import sys
import time

__version__ = "1.2.0"

PORT, UNIT = 502, 1
RATED_W = int(os.environ.get("HOYMILES_RATED_W", "10000"))  # 100 % for the x0.1 % power registers
MIN_SOC = int(os.environ.get("HOYMILES_MIN_SOC", "20"))     # floor used by the "normal" / "discharge" presets

# -- register map (HIT-10L-G3, firmware 10502, verified 12.2026) -------------------------------
REG_MAX_CHARGE = 306        # x0.1 % of rated power
REG_MAX_DISCHARGE = 307     # x0.1 %
REG_SOC_MAX = 308
REG_SOC_MIN = 309
REG_MODE = 4300
REG_SELF_USE_MIN_SOC = 4301  # mode 0: battery does not discharge below this
REG_BACKUP_SOC = 4302        # mode 2
REG_CHARGE_SOC = 4303        # mode 4: grid charge up to this SOC
REG_CHARGE_POWER = 4304      # mode 4: x0.1 % of rated power
REG_DISCHARGE_SOC = 4305     # mode 5: discharge to the grid down to this SOC
REG_DISCHARGE_POWER = 4306   # mode 5: x0.1 %
REG_ECO_RESERVE = 4307       # mode 1

BLOCKS = [(306, 6), (4300, 8)]
NAMES = {306: "max_charge_power_x0.1pct", 307: "max_discharge_power_x0.1pct", 308: "soc_max", 309: "soc_min",
         310: "low_soc_grid_charge_W", 311: "low_soc_grid_charge_start_soc", 4300: "ems_mode",
         4301: "self_use_min_soc", 4302: "backup_soc", 4303: "grid_charge_target_soc",
         4304: "grid_charge_power_x0.1pct", 4305: "grid_discharge_stop_soc", 4306: "grid_discharge_power_x0.1pct",
         4307: "economic_reserve_soc"}

# 4300 value -> name. The S-Miles API shows the same modes as code = value + 1.
MODES = {0: "self_use", 1: "economic", 2: "backup", 3: "off_grid", 4: "charge", 5: "discharge",
         6: "peak_shaving", 7: "tou", 8: "ai"}
MODE_BY_NAME = {v: k for k, v in MODES.items()}
MODE_BY_NAME.update({"self-use": 0, "selfuse": 0, "self_consumption": 0, "economy": 1, "time_of_use": 7,
                     "grid_charge": 4, "force_charge": 4, "grid_discharge": 5, "force_discharge": 5})

# presets = what evcc and most energy managers need (evcc batterymode 1/2/3/5)
PRESETS = ("normal", "hold", "charge", "discharge")
EVCC_MODES = {1: "normal", 2: "hold", 3: "charge", 5: "discharge"}

SOC_REGS = {308, 309, 311, 4301, 4302, 4303, 4305, 4307, 4445, 4446}
POWER_REGS = {306, 307, 4304, 4306}
# EMS range: limits 306-311, modes and their parameters 4300-4472 (economic plans, peak shaving, TOU)
EMS_RANGES = [(306, 311), (4300, 4472)]


class ModbusError(Exception):
    pass


class Stick:
    """The DTS stick serves one client and closes the socket after every transaction -- reconnect each time,
    check the transaction id (another client's reply can arrive) and retry when busy."""

    def __init__(self, host, port=PORT, unit=UNIT, timeout=5.0):
        self.host, self.port, self.unit, self.timeout, self.tid = host, port, unit, timeout, 0

    def transact(self, pdu, tries=6):
        last = None
        for i in range(tries):
            self.tid = (self.tid + 1) & 0xFFFF
            adu = struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, self.unit) + pdu
            try:
                s = socket.create_connection((self.host, self.port), timeout=self.timeout)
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


class SharedStick:
    """1.2.6: EMS reads and writes through the bridge's own Modbus client (one transaction counter, one pace)
    instead of a second set of connections. `client` needs read(fc, start, count) and write_register(reg, value);
    its errors come back as this module's ModbusError, retried like Stick does when the stick is busy."""

    def __init__(self, client, tries=3):
        self.client, self.tries = client, tries

    @property
    def host(self):
        return self.client.host

    def _call(self, fn, *args):
        last = None
        for i in range(self.tries):
            try:
                return fn(*args)
            except Exception as e:  # noqa: BLE001 -- the client's own ModbusError class
                if "exception" in str(e):
                    raise ModbusError(str(e)) from None  # a real Modbus exception: not retried
                last = e
            time.sleep(1.5 + i)
        raise ModbusError("no answer from the stick: %s" % last)

    def read(self, start, n):
        return list(self._call(self.client.read, 3, start, n))

    def write(self, reg, value):
        self._call(self.client.write_register, reg, value)


# -- conversions ---------------------------------------------------------------------------------
def watts_to_reg(watts, rated_w=None):
    rated_w = rated_w or RATED_W
    return max(0, min(1000, int(round(float(watts) * 1000.0 / rated_w))))


def reg_to_watts(value, rated_w=None):
    rated_w = rated_w or RATED_W
    return int(round(value * rated_w / 1000.0))


def mode_value(mode):
    if isinstance(mode, int) or (isinstance(mode, str) and mode.strip().isdigit()):
        v = int(mode)
    else:
        v = MODE_BY_NAME.get(str(mode).strip().lower().replace(" ", "_"))
    if v not in MODES:
        raise ValueError("unknown EMS mode %r (use one of: %s)" % (mode, ", ".join(MODES.values())))
    return v


# -- validation ------------------------------------------------------------------------------------
def in_ems_range(reg):
    return any(a <= reg <= b for a, b in EMS_RANGES)


def validate(changes, allow_any=False):
    """Plausibility only: SOC 0-100, power 0-100 %, mode 0-8, registers of the EMS area.
    allow_any=True lets you write any holding register -- you are on your own then."""
    for r, v in changes.items():
        if not isinstance(v, int) or not 0 <= v <= 0xFFFF:
            raise ValueError("%s=%r is not a 16-bit value" % (r, v))
        if not allow_any and not in_ems_range(r):
            raise ValueError("register %d is outside the EMS area (306-311, 4300-4472); use allow_any" % r)
        if r == REG_MODE and v not in MODES:
            raise ValueError("4300=%d is not a known mode" % v)
        if r in SOC_REGS and v > 100:
            raise ValueError("%d=%d: SOC above 100 %%" % (r, v))
        if r in POWER_REGS and v > 1000:
            raise ValueError("%d=%d: power above 100 %% (1000)" % (r, v))


# -- reading ---------------------------------------------------------------------------------------
def read_all(st, blocks=BLOCKS, pause=0.5):
    out = {}
    for start, n in blocks:
        out.update({start + i: v for i, v in enumerate(st.read(start, n))})
        time.sleep(pause)
    return out


def preset_of(regs, min_soc=None):
    """Which preset the current registers correspond to (None when it is something else)."""
    min_soc = MIN_SOC if min_soc is None else min_soc
    mode = regs.get(REG_MODE)
    if mode == 0:
        return "hold" if regs.get(REG_SELF_USE_MIN_SOC, 0) > min_soc else "normal"
    return {4: "charge", 5: "discharge"}.get(mode)


def describe(regs, rated_w=None, min_soc=None):
    """Registers -> friendly JSON (what the add-on publishes on <base>/ems/state)."""
    g = regs.get
    d = {
        "mode": MODES.get(g(REG_MODE), "unknown_%s" % g(REG_MODE)),
        "mode_value": g(REG_MODE),
        "preset": preset_of(regs, min_soc),
        "self_use_min_soc": g(REG_SELF_USE_MIN_SOC),
        "backup_soc": g(REG_BACKUP_SOC),
        "charge_soc": g(REG_CHARGE_SOC),
        "discharge_soc": g(REG_DISCHARGE_SOC),
        "economic_reserve_soc": g(REG_ECO_RESERVE),
        "soc_max": g(REG_SOC_MAX),
        "soc_min": g(REG_SOC_MIN),
    }
    for key, reg in (("charge_power_w", REG_CHARGE_POWER), ("discharge_power_w", REG_DISCHARGE_POWER),
                     ("max_charge_power_w", REG_MAX_CHARGE), ("max_discharge_power_w", REG_MAX_DISCHARGE)):
        d[key] = reg_to_watts(g(reg), rated_w) if g(reg) is not None else None
    d["registers"] = {str(r): v for r, v in sorted(regs.items())}
    return d


# -- commands -> registers -------------------------------------------------------------------------
def parse_command(payload):
    """MQTT payload -> dict. Accepts JSON or a bare word: 'normal', 'hold', 'charge', 'discharge',
    a mode name ('peak_shaving'), or an evcc batterymode number (1/2/3/5)."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", "replace")
    if isinstance(payload, dict):
        return payload
    text = str(payload).strip()
    if text.startswith("{"):
        return json.loads(text)
    if text.isdigit() and int(text) in EVCC_MODES:
        return {"preset": EVCC_MODES[int(text)]}
    if text.lower() in PRESETS:
        return {"preset": text.lower()}
    return {"mode": text}


def build_changes(cmd, current=None, rated_w=None, min_soc=None, charge_power_w=3000, discharge_power_w=5000):
    """Command dict -> {register: value}. Keys (all optional, combine freely):
      preset: normal | hold | charge | discharge   (with optional soc, power_w)
      mode:   self_use | economic | backup | off_grid | charge | discharge | peak_shaving | tou | ai | 0-8
      self_use_min_soc, backup_soc, charge_soc, charge_power_w, discharge_soc, discharge_power_w,
      max_charge_power_w, max_discharge_power_w
      registers: {"4301": 30, ...}   raw writes
    """
    current = current or {}
    min_soc = MIN_SOC if min_soc is None else int(min_soc)
    ch = {}

    def soc(v):
        return max(0, min(100, int(round(float(v)))))

    preset = cmd.get("preset")
    if preset is not None:
        preset = str(preset).lower()
        if preset.isdigit() and int(preset) in EVCC_MODES:
            preset = EVCC_MODES[int(preset)]
        if preset == "normal":
            ch[REG_SELF_USE_MIN_SOC] = soc(cmd.get("soc", min_soc))
            ch[REG_MODE] = 0
        elif preset == "hold":
            # self-use with the floor at the current SOC: no discharge, PV surplus still charges
            now = cmd.get("soc", cmd.get("current_soc"))
            if now is None:
                raise ValueError("preset hold needs the current SOC (soc)")
            ch[REG_SELF_USE_MIN_SOC] = max(min_soc, soc(now))
            ch[REG_MODE] = 0
        elif preset == "charge":
            ch[REG_CHARGE_SOC] = soc(cmd.get("soc", 100))
            ch[REG_CHARGE_POWER] = watts_to_reg(cmd.get("power_w", charge_power_w), rated_w)
            ch[REG_MODE] = 4
        elif preset == "discharge":
            ch[REG_DISCHARGE_SOC] = max(min_soc, soc(cmd.get("soc", min_soc)))
            ch[REG_DISCHARGE_POWER] = watts_to_reg(cmd.get("power_w", discharge_power_w), rated_w)
            ch[REG_MODE] = 5
        else:
            raise ValueError("unknown preset %r (normal, hold, charge, discharge)" % preset)

    if cmd.get("mode") is not None:
        ch[REG_MODE] = mode_value(cmd["mode"])

    for key, reg in (("self_use_min_soc", REG_SELF_USE_MIN_SOC), ("backup_soc", REG_BACKUP_SOC),
                     ("charge_soc", REG_CHARGE_SOC), ("discharge_soc", REG_DISCHARGE_SOC),
                     ("economic_reserve_soc", REG_ECO_RESERVE)):
        if cmd.get(key) is not None:
            ch[reg] = soc(cmd[key])
    for key, reg in (("charge_power_w", REG_CHARGE_POWER), ("discharge_power_w", REG_DISCHARGE_POWER),
                     ("max_charge_power_w", REG_MAX_CHARGE), ("max_discharge_power_w", REG_MAX_DISCHARGE)):
        if cmd.get(key) is not None:
            ch[reg] = watts_to_reg(cmd[key], rated_w)

    for r, v in (cmd.get("registers") or {}).items():
        ch[int(r)] = int(v)
    if not ch:
        raise ValueError("empty command")
    return ch


# -- writing ---------------------------------------------------------------------------------------
def apply(st, changes, allow_any=False, before=None, settle=2.0):
    """Write only what differs, parameters first and the mode last, then read back."""
    validate(changes, allow_any)
    blocks = list(BLOCKS)
    extra = sorted(r for r in changes if not any(a <= r < a + n for a, n in blocks))
    while extra:  # read back every written register, in contiguous chunks of <= 100
        start = extra[0]
        run = [r for r in extra if r < start + 100]
        blocks.append((start, run[-1] - start + 1))
        extra = extra[len(run):]
    if before is None or any(r not in before for r in changes):
        before = read_all(st, blocks)
    written = {}
    for r in sorted(changes, key=lambda x: (x == REG_MODE, x)):
        if before.get(r) != changes[r]:
            st.write(r, changes[r])
            written[r] = changes[r]
            time.sleep(1.0)
    if written:
        time.sleep(settle)
        after = read_all(st, blocks)
    else:
        after = before  # 1.2.6: nothing written, nothing to read back -- saves a round of transactions
    bad = {r: after.get(r) for r, v in changes.items() if after.get(r) != v}
    return {"ok": not bad, "written": {str(r): v for r, v in written.items()},
            "mismatch": {str(r): v for r, v in bad.items()}, "before": before, "after": after}


# -- CLI -------------------------------------------------------------------------------------------
def _pretty(regs, rated_w):
    d = describe(regs, rated_w)
    d["registers"] = {("%s %s" % (r, NAMES.get(int(r), ""))).strip(): v for r, v in d["registers"].items()}
    return d


def _mqtt_send(args, cmd):
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        sys.exit("--mqtt needs paho-mqtt: pip install 'hoymiles-ems[mqtt]'")
    base = args.base_topic
    result = {}
    if hasattr(mqtt, "CallbackAPIVersion"):
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    else:
        c = mqtt.Client()
    if args.mqtt_user:
        c.username_pw_set(args.mqtt_user, args.mqtt_password)

    def on_message(_c, _u, msg):
        if not msg.retain:  # the retained message is the previous command's result
            result.update(json.loads(msg.payload))

    c.on_message = on_message
    c.connect(args.mqtt, args.mqtt_port)
    c.subscribe(base + "/ems/result")
    c.loop_start()
    time.sleep(0.5)
    c.publish(base + "/ems/set", json.dumps(cmd))
    for _ in range(int(args.wait * 10)):
        if result:
            break
        time.sleep(0.1)
    c.loop_stop()
    c.disconnect()
    return result or {"ok": None, "error": "no answer on %s/ems/result within %ss" % (base, args.wait)}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hoymiles-ems", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", help="IP of the DTS stick (direct Modbus)")
    ap.add_argument("--port", type=int, default=PORT, help="Modbus TCP port of the stick")
    ap.add_argument("--mqtt", metavar="BROKER", help="send the command through the running hoymiles2mqtt instead")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--mqtt-user", default=os.environ.get("MQTT_USER"))
    ap.add_argument("--mqtt-password", default=os.environ.get("MQTT_PASSWORD"))
    ap.add_argument("--base-topic", default="hoymiles")
    ap.add_argument("--wait", type=float, default=30.0, help="seconds to wait for the MQTT result")
    ap.add_argument("--rated-w", type=int, default=RATED_W, help="inverter rated power (100 %% of x0.1 %% registers)")
    ap.add_argument("--min-soc", type=int, default=MIN_SOC, help="floor for the normal/discharge presets")
    ap.add_argument("--allow-any", action="store_true", help="allow registers outside the EMS area")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("read", help="print the EMS settings")
    p = sub.add_parser("backup", help="save the EMS settings to a JSON file")
    p.add_argument("file")
    p = sub.add_parser("restore", help="write back a backup file")
    p.add_argument("file")
    p = sub.add_parser("write", help="raw writes REG=VALUE ... (mode 4300 always last)")
    p.add_argument("pairs", nargs="+")
    p = sub.add_parser("set", help="preset: normal | hold | charge | discharge")
    p.add_argument("preset", choices=PRESETS)
    p.add_argument("--soc", type=int, help="target / stop / floor SOC (hold: defaults to the current SOC)")
    p.add_argument("--power", type=int, help="watts for charge / discharge")
    p = sub.add_parser("mode", help="only switch 4300: " + ", ".join(MODES.values()))
    p.add_argument("mode")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "set":
            cmd = {"preset": a.preset}
            if a.soc is not None:
                cmd["soc"] = a.soc
            if a.power is not None:
                cmd["power_w"] = a.power
        elif a.cmd == "mode":
            cmd = {"mode": a.mode}
        elif a.cmd == "write":
            cmd = {"registers": {x.split("=")[0]: int(x.split("=")[1]) for x in a.pairs}}
        elif a.cmd == "restore":
            saved = json.load(open(a.file))["registers"]
            cmd = {"registers": {r: int(v) for r, v in saved.items()
                                 if a.allow_any or in_ems_range(int(r))}}
        else:
            cmd = None

        if a.mqtt:
            if cmd is None:
                sys.exit("read/backup over MQTT: subscribe to <base>/ems/state (retained) instead")
            if a.allow_any:
                cmd["allow_any"] = True
            print(json.dumps(_mqtt_send(a, cmd), indent=1))
            return
        if not a.host:
            ap.error("give --host (direct Modbus) or --mqtt (through hoymiles2mqtt)")
        st = Stick(a.host, a.port)
        if a.cmd == "read":
            res = _pretty(read_all(st), a.rated_w)
        elif a.cmd == "backup":
            regs = read_all(st, BLOCKS + [(4308, 100), (4408, 65)])
            with open(a.file, "w") as f:
                json.dump({"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "registers": {str(k): v for k, v in regs.items()}}, f, indent=1)
            res = _pretty(regs, a.rated_w)
        else:
            if cmd.get("preset") == "hold" and "soc" not in cmd:
                raise ValueError("hold over direct Modbus: give --soc (the current battery SOC)")
            before = read_all(st)
            changes = build_changes(cmd, before, a.rated_w, a.min_soc)
            r = apply(st, changes, a.allow_any)
            res = {"ok": r["ok"], "written": r["written"], "mismatch": r["mismatch"],
                   "before": _pretty(r["before"], a.rated_w), "after": _pretty(r["after"], a.rated_w)}
        print(json.dumps(res, indent=1))
        if isinstance(res, dict) and res.get("ok") is False:
            sys.exit(2)
    except (ModbusError, OSError, ValueError, IndexError, KeyError) as e:
        print("error:", e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
