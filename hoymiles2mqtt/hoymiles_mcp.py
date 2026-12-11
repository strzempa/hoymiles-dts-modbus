#!/usr/bin/env python3
"""MCP server for MQTT: lets an AI assistant (Claude Desktop, Claude Code, any MCP client) read your
MQTT topics and send whitelisted commands -- without going through Home Assistant.

Works with hoymiles2mqtt (battery status and control) and with any other bridge that publishes to
the same broker. One dependency: paho-mqtt. The MCP protocol (JSON-RPC over stdio) is implemented
here directly, so no MCP SDK version can break it.

Tools:
  mqtt_topics(filter, seconds)         list topics (retained + live) under an MQTT filter
  mqtt_read(topic, wait_s)             last payload of one topic (or all matching a wildcard)
  mqtt_publish(topic, payload, retain) publish -- only to topics allowed by MQTT_MCP_PUBLISH_ALLOW
  hoymiles_status()                    live values + EMS settings of the inverter (hoymiles2mqtt)
  hoymiles_set(preset|mode|..., wait_s) battery command through <base>/ems/set, waits for the result

Configuration (environment variables, e.g. in claude_desktop_config.json):
  MQTT_HOST, MQTT_PORT (1883), MQTT_USER, MQTT_PASSWORD, MQTT_TLS (false)
  MQTT_MCP_SUBSCRIBE        filters cached in the background, comma separated (default "#")
  MQTT_MCP_PUBLISH_ALLOW    filters you may publish to, comma separated (default "hoymiles/ems/set";
                            empty = read-only)
  HOYMILES_BASE_TOPIC       hoymiles2mqtt base topic (default "hoymiles")

PL: Serwer MCP dla MQTT — asystent AI czyta tematy MQTT i wysyła dozwolone komendy bez Home
Assistanta. Narzędzia jak wyżej; publikacja tylko na tematy z MQTT_MCP_PUBLISH_ALLOW (domyślnie
hoymiles/ems/set, pusto = tylko odczyt). Konfiguracja przez zmienne środowiskowe.
"""
import json
import os
import sys
import threading
import time

try:
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover
    sys.exit("hoymiles-mcp needs paho-mqtt: pip install paho-mqtt")

try:
    from paho.mqtt.client import topic_matches_sub
except ImportError:  # pragma: no cover
    def topic_matches_sub(sub, topic):
        s, t = sub.split("/"), topic.split("/")
        for i, part in enumerate(s):
            if part == "#":
                return True
            if i >= len(t) or (part != "+" and part != t[i]):
                return False
        return len(s) == len(t)

__version__ = "1.2.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_TEXT = 60000


def _env_list(name, default):
    raw = os.environ.get(name, default)
    return [x.strip() for x in raw.split(",") if x.strip()]


def log(*a):
    print("hoymiles-mcp:", *a, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- MQTT side
class Broker:
    def __init__(self):
        self.host = os.environ.get("MQTT_HOST", "localhost")
        self.port = int(os.environ.get("MQTT_PORT", "1883"))
        self.subscribe = _env_list("MQTT_MCP_SUBSCRIBE", "#")
        self.allow = _env_list("MQTT_MCP_PUBLISH_ALLOW", "hoymiles/ems/set")
        self.cache = {}            # topic -> (payload str, retained, time)
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.connected = threading.Event()
        if hasattr(mqtt, "CallbackAPIVersion"):
            self.c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="hoymiles-mcp-%d" % os.getpid())
        else:
            self.c = mqtt.Client(client_id="hoymiles-mcp-%d" % os.getpid())
        if os.environ.get("MQTT_USER"):
            self.c.username_pw_set(os.environ["MQTT_USER"], os.environ.get("MQTT_PASSWORD") or None)
        if os.environ.get("MQTT_TLS", "").lower() in ("1", "true", "yes"):
            self.c.tls_set()
        self.c.on_connect = self._on_connect
        self.c.on_disconnect = lambda *a: self.connected.clear()
        self.c.on_message = self._on_message
        self.c.reconnect_delay_set(1, 30)
        try:
            self.c.connect_async(self.host, self.port, keepalive=60)
        except Exception as e:  # noqa: BLE001
            log("connect:", e)
        self.c.loop_start()

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        ok = (rc == 0) if isinstance(rc, int) else not rc.is_failure
        if not ok:
            log("broker refused:", rc)
            return
        for f in self.subscribe:
            client.subscribe(f)
        self.connected.set()
        log("connected to %s:%d" % (self.host, self.port))

    def _on_message(self, client, userdata, msg):
        try:
            text = msg.payload.decode("utf-8")
        except UnicodeDecodeError:
            text = "<%d bytes binary>" % len(msg.payload)
        with self.cond:
            self.cache[msg.topic] = (text, bool(msg.retain), time.time())
            self.cond.notify_all()

    def ready(self, timeout=5.0):
        if not self.connected.wait(timeout):
            raise RuntimeError("not connected to MQTT broker %s:%d (check MQTT_HOST / credentials)"
                               % (self.host, self.port))
        time.sleep(0.05)

    def topics(self, flt, seconds):
        self.ready()
        if "#" not in self.subscribe:
            self.c.subscribe(flt)
        time.sleep(max(0.0, min(seconds, 15.0)))
        with self.lock:
            return sorted(t for t in self.cache if topic_matches_sub(flt, t))

    def read(self, topic, wait_s=3.0, newer_than=None):
        """Last payload(s); for a wildcard all matching topics. Waits up to wait_s for a first value."""
        self.ready()
        if "#" not in self.subscribe:
            self.c.subscribe(topic)
        deadline = time.time() + max(0.0, min(wait_s, 60.0))
        with self.cond:
            while True:
                hits = {t: v for t, v in self.cache.items() if topic_matches_sub(topic, t)
                        and (newer_than is None or v[2] > newer_than)}
                if hits or time.time() >= deadline:
                    return hits
                self.cond.wait(timeout=max(0.05, deadline - time.time()))

    def allowed(self, topic):
        return any(topic_matches_sub(f, topic) for f in self.allow)

    def publish(self, topic, payload, retain=False):
        self.ready()
        if "+" in topic or "#" in topic:
            raise ValueError("wildcards are not allowed when publishing")
        if not self.allowed(topic):
            raise PermissionError("publishing to %r is not allowed (MQTT_MCP_PUBLISH_ALLOW = %s)"
                                  % (topic, ", ".join(self.allow) or "nothing"))
        info = self.c.publish(topic, payload, qos=1, retain=bool(retain))
        info.wait_for_publish(5)
        return info.is_published()


def _parse(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


# --------------------------------------------------------------------------- tools
B = None
BASE = os.environ.get("HOYMILES_BASE_TOPIC", "hoymiles")


def tool_mqtt_topics(filter="#", seconds=2):  # noqa: A002
    t = B.topics(filter, float(seconds))
    return {"filter": filter, "count": len(t), "topics": t[:2000], "truncated": len(t) > 2000}


def tool_mqtt_read(topic, wait_s=3):
    hits = B.read(topic, float(wait_s))
    now = time.time()
    out = {t: {"payload": _parse(p), "retained": r, "age_s": round(now - ts, 1)}
           for t, (p, r, ts) in sorted(hits.items())[:200]}
    if not out:
        return {"topic": topic, "error": "no message within %ss (topic empty or not published yet)" % wait_s}
    return out if len(out) > 1 or "+" in topic or "#" in topic else dict(next(iter(out.values())), topic=topic)


def tool_mqtt_publish(topic, payload, retain=False):
    if not isinstance(payload, str):
        payload = json.dumps(payload)
    return {"topic": topic, "published": B.publish(topic, payload, retain), "retain": bool(retain)}


def tool_hoymiles_status():
    hits = B.read(BASE + "/#", 4.0)
    g = lambda k: _parse(hits[BASE + "/" + k][0]) if BASE + "/" + k in hits else None  # noqa: E731
    st, ems, res = g("state"), g("ems/state"), g("ems/result")
    keys = ("pv_power", "load_power", "grid_power", "grid_import_power", "grid_export_power", "battery_power",
            "battery_soc", "battery_voltage", "ac_output_power", "temp_heatsink", "inverter_state", "timestamp")
    out = {"availability": g("availability")}
    if isinstance(st, dict):
        out["live"] = {k: st.get(k) for k in keys if k in st}
        out["live"]["signs"] = "grid_power + = export; battery_power + = discharge"
    if isinstance(ems, dict):
        out["ems"] = {k: v for k, v in ems.items() if k != "registers"}
    if isinstance(res, dict):
        out["last_command"] = {k: res.get(k) for k in ("request", "ok", "written", "error", "timestamp")}
    if len(out) == 1:
        out["error"] = "nothing under %s/ -- is hoymiles2mqtt running on this broker?" % BASE
    return out


def tool_hoymiles_set(preset=None, mode=None, soc=None, power_w=None, self_use_min_soc=None,
                      charge_soc=None, charge_power_w=None, discharge_soc=None, discharge_power_w=None,
                      backup_soc=None, wait_s=40):
    cmd = {k: v for k, v in dict(preset=preset, mode=mode, soc=soc, power_w=power_w,
                                 self_use_min_soc=self_use_min_soc, charge_soc=charge_soc,
                                 charge_power_w=charge_power_w, discharge_soc=discharge_soc,
                                 discharge_power_w=discharge_power_w, backup_soc=backup_soc).items()
           if v is not None}
    if not cmd:
        raise ValueError("give preset, mode or a parameter")
    sent = time.time()
    B.publish(BASE + "/ems/set", json.dumps(dict(cmd, source="mcp")))
    hits = B.read(BASE + "/ems/result", float(wait_s), newer_than=sent)
    if not hits:
        return {"sent": cmd, "ok": None, "error": "no result on %s/ems/result within %ss" % (BASE, wait_s)}
    res = _parse(next(iter(hits.values()))[0])
    if isinstance(res, dict):
        state = res.get("state") or {}
        return {"sent": cmd, "ok": res.get("ok"), "written": res.get("written"), "error": res.get("error"),
                "mode": state.get("mode"), "preset": state.get("preset")}
    return {"sent": cmd, "result": res}


S = {"type": "string"}
I = {"type": "integer"}
TOOLS = {
    "mqtt_topics": (tool_mqtt_topics, "List MQTT topics seen under a filter (retained messages appear at once).",
                    {"filter": dict(S, description="MQTT filter, e.g. 'hoymiles/#' or '+/state'", default="#"),
                     "seconds": dict(I, description="how long to listen (0-15)", default=2)}, []),
    "mqtt_read": (tool_mqtt_read, "Read the last payload of a topic (JSON is decoded). Wildcards return every match.",
                  {"topic": dict(S, description="topic or filter"),
                   "wait_s": dict(I, description="wait for a first message up to N s", default=3)}, ["topic"]),
    "mqtt_publish": (tool_mqtt_publish, "Publish to an MQTT topic. Only topics allowed by MQTT_MCP_PUBLISH_ALLOW.",
                     {"topic": S, "payload": {"description": "string or JSON object"},
                      "retain": {"type": "boolean", "default": False}}, ["topic", "payload"]),
    "hoymiles_status": (tool_hoymiles_status, "Hoymiles HIT inverter (hoymiles2mqtt): live power, SOC and the "
                        "current EMS mode / thresholds / last command.", {}, []),
    "hoymiles_set": (tool_hoymiles_set, "Change the Hoymiles battery mode through hoymiles2mqtt and wait for the "
                     "read-back. preset: normal (self-use) | hold (no discharge) | charge (from grid) | discharge "
                     "(to grid), with soc and power_w; or mode: self_use, economic, backup, charge, discharge, "
                     "peak_shaving, tou, ai; or single parameters.",
                     {"preset": dict(S, enum=["normal", "hold", "charge", "discharge"]), "mode": S,
                      "soc": I, "power_w": I, "self_use_min_soc": I, "charge_soc": I, "charge_power_w": I,
                      "discharge_soc": I, "discharge_power_w": I, "backup_soc": I,
                      "wait_s": dict(I, default=40)}, []),
}


# --------------------------------------------------------------------------- MCP / JSON-RPC over stdio
def _reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(req):
    method, rid, params = req.get("method"), req.get("id"), req.get("params") or {}
    if method == "initialize":
        want = params.get("protocolVersion")
        return {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "hoymiles-mqtt", "version": __version__},
                "instructions": "MQTT broker access (hoymiles2mqtt and other bridges). Read with mqtt_read / "
                                "hoymiles_status; change the battery only with hoymiles_set when the user asks."}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d,
                           "inputSchema": {"type": "object", "properties": p, "required": r}}
                          for n, (_f, d, p, r) in TOOLS.items()]}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS:
            raise KeyError("unknown tool %s" % name)
        try:
            data = TOOLS[name][0](**args)
            text, err = json.dumps(data, ensure_ascii=False, indent=1), False
        except Exception as e:  # noqa: BLE001 -- returned to the model as a tool error
            text, err = "%s: %s" % (type(e).__name__, e), True
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + "\n... (truncated)"
        return {"content": [{"type": "text", "text": text}], "isError": err}
    if rid is None:
        return None  # notification (notifications/initialized, cancelled ...)
    raise LookupError(method)


def main():
    global B
    if "--version" in sys.argv:
        print(__version__)
        return
    B = Broker()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            _reply(None, error={"code": -32700, "message": "parse error"})
            continue
        rid = req.get("id")
        try:
            res = handle(req)
            if rid is not None:
                _reply(rid, res)
        except LookupError as e:
            if rid is not None:
                _reply(rid, error={"code": -32601, "message": "method not found: %s" % e})
        except Exception as e:  # noqa: BLE001
            if rid is not None:
                _reply(rid, error={"code": -32603, "message": str(e)})


if __name__ == "__main__":
    main()
