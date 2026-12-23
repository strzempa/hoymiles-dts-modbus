#!/usr/bin/env python3
"""
Local readout for a Hoymiles HIT-10L-G3 three-phase inverter behind a DTS-WL-G3
stick, over Modbus TCP (the only local API the stick exposes -- port 502 is the
only open TCP port on the device).

Two register spaces are used:

  * SunSpec (function code 0x03, base 40000) -- standard, self-describing.
    Hoymiles firmware 10502 populates models 1 / 702 / 703 / 704 correctly, but
    leaves the live AC measurements in model 701 stuck at zero, so 701 is only
    used for the two temperatures, which do work.

  * A vendor block (function code 0x04, base 0x0000) that carries the live data.
    Hoymiles publishes no register map for it; the offsets below were derived
    empirically and cross-checked against physics (V*I == P per phase to ~1%,
    sum of MPPT power == 0x00BF to within 12 W, PV->AC efficiency a steady
    94.8-95.0%). Registers marked TENTATIVE passed weaker checks.

No register is ever written. See --help.

Usage:
    python3 hoymiles_hit.py                 # human-readable snapshot
    python3 hoymiles_hit.py --json          # one JSON object
    python3 hoymiles_hit.py --watch 5       # refresh every 5 s
"""

import argparse
import concurrent.futures
import errno
import ipaddress
import json
import math
import os
import re
import resource
import socket
import struct
import subprocess
import sys
import time

DEFAULT_HOST = "auto"
DEFAULT_PORT = 502
DEFAULT_UNIT = 1
SUNSPEC_BASE = 40000

# Identity of the inverter, used to recognise it again after a DHCP lease change.
# The serial is the authoritative check: it comes from SunSpec model 1, so a
# candidate that answers on port 502 but is some other device gets rejected.
KNOWN_SERIAL = os.environ.get("HOYMILES_SERIAL") or None  # None = accept any SunSpec device
# OUI 48:4D:25 belongs to Hoymiles. An earlier value here had the second octet
# as 53 instead of 4d, which made both the exact-MAC and the vendor-prefix path
# miss the stick entirely; the fuzzy matching below papered over it.
KNOWN_MAC = os.environ.get("HOYMILES_MAC") or "48:4d:25:00:00:00"  # Hoymiles OUI; set HOYMILES_MAC for an exact match
# Where the stick was last seen. Only a shortcut: the address is confirmed by
# serial before it is used, so a stale value costs one failed probe, nothing more.
LAST_KNOWN_IP = os.environ.get("HOYMILES_LAST_IP") or None
HOST_CACHE = os.path.expanduser("~/.cache/hoymiles-host")

BATTERY_CAPACITY_WH = int(os.environ.get("BATTERY_CAPACITY_WH", "16000"))  # nameplate capacity; not exposed by any known register


# --------------------------------------------------------------------------- #
# Modbus TCP
# --------------------------------------------------------------------------- #
class ModbusError(Exception):
    pass


class _StaleReply(ModbusError):
    """A reply that belongs to an earlier transaction (late answer from the serial side)."""


class ModbusTCP:
    """Minimal Modbus TCP client.

    The DTS-WL-G3 closes the socket after each transaction and stops responding
    entirely (rather than returning an exception PDU) when asked for an invalid
    range, so every request gets a fresh connection and a bounded timeout.
    """

    MAX_REGS = 100  # the stick truncates or stalls above ~100 registers

    # 1.2.6: the stick bridges TCP to the inverter's serial bus and hands a late serial reply to whichever
    # socket comes next, so back-to-back connections see each other's answers ("reply out of step",
    # "wrong function"). Keep a short gap between connections and, when the reply belongs to an earlier
    # transaction, drop it and ask once more instead of losing the whole sample.
    MIN_GAP = 0.25   # seconds between closing one connection and opening the next
    STALE_RETRIES = 1

    def __init__(self, host, port=DEFAULT_PORT, unit=DEFAULT_UNIT, timeout=5.0):
        self.host, self.port, self.unit, self.timeout = host, port, unit, timeout
        self._tid = 0
        self._last = 0.0

    def _transact(self, fc, start, count):
        for attempt in range(self.STALE_RETRIES + 1):
            try:
                return self._transact_once(fc, start, count)
            except _StaleReply as exc:
                if attempt >= self.STALE_RETRIES:
                    raise ModbusError(str(exc)) from None
                time.sleep(1.0)

    def write_register(self, reg, value):
        """FC16 for one holding register (what the HIT accepts for EMS settings), checked against the echo."""
        body = self._exchange(struct.pack(">BHHBH", 16, reg, 1, 2, value), 16, f"reg={reg}")
        if len(body) < 5 or struct.unpack(">HH", body[1:5]) != (reg, 1):
            raise ModbusError(f"write {reg}={value} not acknowledged")

    def _exchange(self, pdu, fc, what):
        """Single request on its own connection, for writes: same pacing, tid check and one stale retry."""
        for attempt in range(self.STALE_RETRIES + 1):
            self._tid = (self._tid + 1) & 0xFFFF
            adu = struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, self.unit) + pdu
            sock = self._open()
            try:
                sock.sendall(adu)
                header = self._recv(sock, 6, "header")
                tid, _proto, length = struct.unpack(">HHH", header)
                body = self._recv(sock, length, "body")
            except socket.timeout as exc:
                raise ModbusError(f"timeout (fc={fc} {what})") from exc
            except OSError as exc:
                raise ModbusError(f"{exc.strerror or exc} (fc={fc} {what})") from exc
            finally:
                self._close(sock)
            if body[1] & 0x80:
                raise ModbusError(f"modbus exception {body[2]} (fc={fc} {what})")
            if tid != self._tid or body[1] != fc:
                if attempt >= self.STALE_RETRIES:
                    raise ModbusError(f"reply out of step (want tid {self._tid}/fc {fc}, got {tid}/fc {body[1]})")
                time.sleep(1.0)
                continue
            return body[1:]
        raise ModbusError("unreachable")

    def _open(self):
        wait = self._last + self.MIN_GAP - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return socket.create_connection((self.host, self.port), timeout=self.timeout)
        except OSError as exc:
            self._last = time.monotonic()
            raise ModbusError(f"cannot reach {self.host}:{self.port} ({exc})") from exc

    def _close(self, sock):
        try:
            sock.close()
        finally:
            self._last = time.monotonic()

    @staticmethod
    def _recv(sock, n, part):
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                if part == "header":
                    raise ModbusError("connection closed mid-header")
                break
            data += chunk
        if len(data) < 2:
            raise ModbusError("short reply")
        return data

    def _transact_once(self, fc, start, count):
        self._tid = (self._tid + 1) & 0xFFFF
        pdu = struct.pack(">BHH", fc, start, count)
        adu = struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, self.unit) + pdu
        sock = self._open()
        try:
            sock.sendall(adu)
            header = b""
            while len(header) < 6:
                chunk = sock.recv(6 - len(header))
                if not chunk:
                    raise ModbusError("connection closed mid-header")
                header += chunk
            tid, _proto, length = struct.unpack(">HHH", header)
            body = b""
            while len(body) < length:
                chunk = sock.recv(length - len(body))
                if not chunk:
                    break
                body += chunk
            if len(body) < 2:
                raise ModbusError("short reply")
            if body[1] & 0x80:
                raise ModbusError(f"modbus exception {body[2]} (fc={fc} start={start})")

            # Every check below must reject rather than salvage. A reply that is
            # short by an even number of bytes still unpacks cleanly, and read()
            # concatenates chunks, so accepting one silently shifts every later
            # register by the missing amount -- which shows up as physically
            # impossible readings (mains at 500 V, grid at 24 Hz) rather than as
            # an error. Losing the sample is always better than logging a lie.
            if tid != self._tid:
                raise _StaleReply(
                    f"reply out of step (want tid {self._tid}, got {tid})")
            if body[1] != fc:
                raise _StaleReply(
                    f"reply for the wrong function (want {fc}, got {body[1]})")
            if len(body) != length:
                raise ModbusError(
                    f"truncated reply ({len(body)} of {length} B, "
                    f"fc={fc} start={start} count={count})")
            if body[2] != 2 * count or len(body) - 3 != 2 * count:
                raise ModbusError(
                    f"reply carries {body[2]} B for {count} registers "
                    f"(fc={fc} start={start})")
            return body[3:]
        except socket.timeout as exc:
            raise ModbusError(f"timeout (fc={fc} start={start} count={count})") from exc
        except OSError as exc:
            # A reset, a broken pipe, an interface disappearing mid-read. The
            # stick drops the socket the moment it is busy with another client,
            # and how that arrives depends on the kernel: macOS usually sees a
            # clean FIN, which recv() reports as no data and the loop above
            # turns into "connection closed mid-header", while Linux gets
            # ECONNRESET, which recv() *raises*. Unwrapped it escaped every
            # `except ModbusError` in the project and took the process down --
            # a lost sample dressed up as a crash.
            raise ModbusError(f"{exc.strerror or exc} "
                              f"(fc={fc} start={start} count={count})") from exc
        finally:
            self._close(sock)

    def read(self, fc, start, count):
        """Read `count` registers, chunking to stay inside the device limit."""
        raw = b""
        addr, left = start, count
        while left > 0:
            n = min(left, self.MAX_REGS)
            raw += self._transact(fc, addr, n)
            addr += n
            left -= n
        regs = [struct.unpack(">H", raw[i:i + 2])[0] for i in range(0, len(raw), 2)]
        if len(regs) != count:  # belt and braces: callers index by fixed offset
            raise ModbusError(f"got {len(regs)} registers, expected {count}")
        return regs

    def read_bytes(self, fc, start, count):
        raw = b""
        addr, left = start, count
        while left > 0:
            n = min(left, self.MAX_REGS)
            raw += self._transact(fc, addr, n)
            addr += n
            left -= n
        return raw


# --------------------------------------------------------------------------- #
# finding the inverter again after its address changes
# --------------------------------------------------------------------------- #
def probe_serial(host, port=DEFAULT_PORT, unit=DEFAULT_UNIT, timeout=4.0, attempts=3):
    """Return the SunSpec serial of whatever is at `host`, or None.

    Deliberately a single Modbus transaction covering the signature, the first
    model header and the whole common model. The stick tears the socket down
    after every transaction, so splitting this into three reads made the probe
    flaky -- any one of the three reconnects could miss its timeout and the
    device would be wrongly reported as "not the inverter".
    """
    mb = ModbusTCP(host, port, unit, timeout=timeout)
    for attempt in range(attempts):
        try:
            raw = mb.read_bytes(3, SUNSPEC_BASE, 70)  # 4 header + 66 common model
            if raw[:4] != b"SunS":
                return None
            model_id = struct.unpack(">H", raw[4:6])[0]
            if model_id != 1:
                return None
            return ascii_field(raw[8:], 48, 16)
        except (ModbusError, OSError, struct.error, IndexError):
            if attempt == attempts - 1:
                return None
            time.sleep(0.5)
    return None


def default_gateway():
    """This host's default IPv4 gateway, or None."""
    for cmd, pattern in ((["route", "-n", "get", "default"], r"gateway:\s*(\d+\.\d+\.\d+\.\d+)"),
                         (["ip", "route", "show", "default"], r"via (\d+\.\d+\.\d+\.\d+)")):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        m = re.search(pattern, out)
        if m:
            return m.group(1)
    return None


def _norm_mac(mac):
    """arp prints 48:4d:25:1:2:3, ifconfig 48:4d:25:01:02:03 -- compare unpadded."""
    return ":".join(p.lstrip("0") or "0"
                    for p in mac.lower().replace("-", ":").split(":"))


# `arp` is BSD-standard on macOS but lives in net-tools on Linux, where plenty
# of installations do not have it; `ip neigh` is the modern equivalent and is
# always there. Whichever answers first wins -- the neighbour table is the same
# table either way, only the formatting differs.
_ARP_SOURCES = (
    (["arp", "-an"], r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-fA-F:]+)"),
    (["ip", "neigh", "show"],
     r"^(\d+\.\d+\.\d+\.\d+)\b.*\blladdr ([0-9a-fA-F:]+)"),
)


def arp_table():
    """{ip: normalised mac} from the host's ARP/neighbour cache."""
    table = {}
    for cmd, pattern in _ARP_SOURCES:
        try:
            out = subprocess.run(cmd, capture_output=True, text=True,
                                 timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.splitlines():
            m = re.search(pattern, line)
            # An entry with no usable address is worse than no entry: it would
            # be probed, fail, and be blamed on the inverter.
            if m and not re.search(r"incomplete|FAILED", line, re.I):
                table[m.group(1)] = _norm_mac(m.group(2))
        if table:
            return table
    return table


def arp_lookup(mac):
    """Find an IP for `mac` in the host's ARP cache, if it happens to be there."""
    want = _norm_mac(mac)
    for ip, got in arp_table().items():
        if got == want:
            return ip
    return None


# How closely an ARP entry has to resemble KNOWN_MAC to be worth a Modbus probe.
MAC_MATCH_REASONS = {
    0: "exact match",
    1: "same device half, one vendor octet differs",
    2: "same device half, different vendor prefix",
    3: "same vendor prefix",
}


def _mac_similarity(got, want):
    """0 = identical, larger = looser match, None = unrelated.

    The last three octets are the per-device half of a MAC and the part that is
    least likely to have been recorded wrong, so an entry that matches there is
    treated as a near-certain hit even when the vendor prefix disagrees.
    """
    g, w = got.split(":"), want.split(":")
    if len(g) != 6 or len(w) != 6:
        return None
    if g == w:
        return 0
    head_diff = sum(a != b for a, b in zip(g[:3], w[:3]))
    tail_diff = sum(a != b for a, b in zip(g[3:], w[3:]))
    if tail_diff == 0:
        return 1 if head_diff <= 1 else 2
    if head_diff == 0:
        return 3
    return None


def stick_candidates(mac=KNOWN_MAC, table=None):
    """ARP entries that could be the stick, as (ip, mac, score), best score first."""
    want = _norm_mac(mac)
    rows = []
    for ip, got in (arp_table() if table is None else table).items():
        if ipaddress.ip_address(ip).is_multicast or ip.endswith(".255"):
            continue
        score = _mac_similarity(got, want)
        if score is not None:
            rows.append((score, ipaddress.ip_address(ip), ip, got))
    rows.sort()
    return [(ip, got, score) for score, _, ip, got in rows]


def ping_sweep(prefix, workers=64):
    """Ping every host in prefix.0/24; return the addresses that replied.

    The point is the side effect -- a reply (or even an unanswered ARP request on
    the local link) populates the ARP cache -- but the reply list doubles as a
    "is anything at all reachable here" check.
    """
    wait = ["-W", "400"] if sys.platform == "darwin" else ["-W", "1"]  # ms vs s

    def ping(last):
        addr = f"{prefix}.{last}"
        try:
            done = subprocess.run(["ping", "-c", "1", *wait, addr],
                                  capture_output=True, timeout=3)
        except (OSError, subprocess.SubprocessError):
            return None
        return addr if done.returncode == 0 else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        return [a for a in pool.map(ping, range(1, 255)) if a]


def on_local_link(prefix):
    """True if prefix.0/24 is on one of this host's own links.

    ARP only ever learns MACs from the local link, so ping-sweeping a routed
    subnet in the hope of an ARP hit is wasted time.
    """
    for iface in local_interfaces():
        try:
            if ipaddress.ip_network(f"{prefix}.0/24").subnet_of(iface.network):
                return True
        except (ValueError, TypeError):
            continue
    return False


def find_by_mac(prefixes, mac=KNOWN_MAC, verbose=True):
    """Look for the stick on the local link, by MAC, best candidate first.

    Returns a list of (ip, mac, score). This is the fallback for a stick that is
    on the network but did not answer the port sweep -- a slow WiFi link that
    misses the sweep's short connect timeout, Modbus TCP switched off, or wedged
    firmware. Each /24 is ping-swept first so the ARP cache is current.
    """
    found = stick_candidates(mac)
    if found:
        return found
    for prefix in prefixes:
        if not on_local_link(prefix):
            if verbose:
                print(f"skipping {prefix}.0/24 for the MAC search -- routed, not on "
                      f"this host's link, so ARP can never see it", file=sys.stderr)
            continue
        if verbose:
            print(f"ping-sweeping {prefix}.0/24 for MAC {mac} ...", file=sys.stderr)
        replied = ping_sweep(prefix)
        if verbose:
            print(f"  {len(replied)} host(s) replied to ping in {prefix}.0/24",
                  file=sys.stderr)
        found = stick_candidates(mac)
        if found:
            return found
    return []


# A sweep is one parallel batch of 254 connects per /24, so each /24 costs about
# a second. Cap the number of /24s so a /16 interface does not turn into a
# 65000-host scan.
MAX_SCAN_PREFIXES = 32

# Matches both macOS ifconfig ("inet 192.168.1.42 netmask 0xffffff00") and
# Linux ifconfig / ip -4 addr ("inet 192.168.1.42/24", "netmask 255.255.255.0").
_INET_RE = re.compile(
    r"inet (?:addr:)?(\d+\.\d+\.\d+\.\d+)"
    r"(?:/(\d{1,2})|[ \t]+netmask[ :]+(0x[0-9a-fA-F]{8}|\d+\.\d+\.\d+\.\d+))?")


def _netmask_to_prefixlen(text):
    """ifconfig prints the mask as 0xffffff00 (macOS) or 255.255.255.0 (Linux)."""
    dotted = (socket.inet_ntoa(struct.pack(">I", int(text, 16)))
              if text.lower().startswith("0x") else text)
    return ipaddress.IPv4Network(f"0.0.0.0/{dotted}").prefixlen


def local_interfaces():
    """This host's usable IPv4 interfaces, as ipaddress.IPv4Interface objects.

    The real netmask is honoured, so a host on 192.168.1.42/16 reports the whole
    192.168.0.0/16 network rather than just its own /24.
    """
    ifaces = []
    for cmd in (["ifconfig"], ["ip", "-4", "addr"]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True,
                                 timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for m in _INET_RE.finditer(out):
            addr, prefixlen, mask = m.group(1), m.group(2), m.group(3)
            if addr.startswith(("127.", "169.254.")):
                continue
            try:
                if mask:
                    prefixlen = _netmask_to_prefixlen(mask)
                iface = ipaddress.ip_interface(f"{addr}/{prefixlen or 24}")
            except (ValueError, OSError, struct.error):
                continue
            if iface not in ifaces:
                ifaces.append(iface)
        if ifaces:
            break
    return ifaces


def local_subnets():
    """/24 prefixes of this host's own addresses, most likely first."""
    return [str(iface.ip).rsplit(".", 1)[0] for iface in local_interfaces()]


def scan_prefixes(known_hosts=(), max_prefixes=MAX_SCAN_PREFIXES):
    """/24 prefixes worth sweeping, most likely first.

    Order: the /24s this host sits in, then the /24s where the inverter was seen
    before (a neighbouring subnet is often still routable through the gateway),
    then the rest of each local network -- nearest /24 first, so a /16 interface
    fans out from the host's own address instead of starting at x.x.0.0.
    """
    prefixes = []

    def add(prefix):
        if prefix not in prefixes and len(prefixes) < max_prefixes:
            prefixes.append(prefix)

    ifaces = local_interfaces()
    for iface in ifaces:
        add(str(iface.ip).rsplit(".", 1)[0])
    for host in known_hosts:
        if host and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):
            add(host.rsplit(".", 1)[0])
    for iface in ifaces:
        if iface.network.prefixlen >= 24:
            continue
        near = sorted(iface.network.subnets(new_prefix=24),
                      key=lambda net: abs(int(net.network_address) - int(iface.ip)))
        for net in near:
            add(str(net.network_address).rsplit(".", 1)[0])
    return prefixes


def socket_workers(desired=256, reserve=64):
    """How many sockets a sweep may hold open at once.

    macOS ships a soft RLIMIT_NOFILE of 256, so a 256-way sweep hits EMFILE and
    -- before the retry above -- silently reported half the subnet as closed.
    Raise the soft limit towards the hard one when allowed, then stay under it.
    """
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < desired + reserve:
            try:
                want = hard if hard == resource.RLIM_INFINITY else min(hard, desired + 512)
                resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
                soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
            except (ValueError, OSError):
                pass
        if soft == resource.RLIM_INFINITY:
            return desired
        return max(16, min(desired, soft - reserve))
    except (OSError, AttributeError, ValueError):
        return 64


def scan_for_inverter(serial=KNOWN_SERIAL, port=DEFAULT_PORT, unit=DEFAULT_UNIT,
                      subnets=None, verbose=True):
    """Sweep the local /24s for a device on `port` whose SunSpec serial matches."""
    for prefix in (subnets or scan_prefixes()):
        if verbose:
            print(f"scanning {prefix}.0/24 for port {port} ...", file=sys.stderr)

        def open_port(last, attempts=3):
            addr = f"{prefix}.{last}"
            for attempt in range(attempts):
                sock = socket.socket()
                # The stick sits on WiFi and is slow to complete a handshake; 0.6 s
                # was tight enough to miss it, which made the sweep look empty.
                sock.settimeout(1.5)
                try:
                    return addr if sock.connect_ex((addr, port)) == 0 else None
                except OSError as exc:
                    # Running out of file descriptors must not be mistaken for a
                    # closed port: back off and retry instead of reporting "no".
                    if exc.errno not in (errno.EMFILE, errno.ENFILE) \
                            or attempt == attempts - 1:
                        return None
                    time.sleep(0.2 * (attempt + 1))
                finally:
                    sock.close()
            return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=socket_workers()) as pool:
            candidates = [a for a in pool.map(open_port, range(1, 255)) if a]
        if verbose and candidates:
            shown = ", ".join(candidates[:12])
            if len(candidates) > 12:
                shown += f", ... ({len(candidates)} hosts)"
            print(f"  port {port} open on: {shown}", file=sys.stderr)

        # Probing is a full Modbus transaction, so a subnet where many hosts
        # answer on 502 (or a proxy that accepts every connect) would stall a
        # serial loop for minutes -- fan the probes out, single attempt each.
        def probe(addr):
            found = probe_serial(addr, port, unit, timeout=2.0, attempts=1)
            return addr if found and (serial is None or found == serial) else None

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=16)
        try:
            futures = [pool.submit(probe, addr) for addr in candidates]
            for fut in concurrent.futures.as_completed(futures):
                hit = fut.result()
                if hit:
                    return hit
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
    return None


# Ports worth trying on a device that refuses 502: web config UIs, and the
# alternative Modbus/gateway ports Hoymiles sticks and generic RS485-to-WiFi
# bridges have been seen on.
COMMON_PORTS = (
    22, 23, 53, 80, 81, 88, 443, 502, 503, 1024, 1883, 2000, 4000, 4196, 5000,
    5555, 6607, 7000, 8000, 8080, 8081, 8088, 8443, 8888, 8899, 9000, 9999,
    10000, 20108, 23000, 26000, 30000,
)


def scan_ports(host, ports=COMMON_PORTS, timeout=1.5, workers=128):
    """Return the subset of `ports` that accept a TCP connection on `host`."""
    def open_port(port):
        sock = socket.socket()
        sock.settimeout(timeout)
        try:
            return port if sock.connect_ex((host, port)) == 0 else None
        except OSError:
            return None
        finally:
            sock.close()

    with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(workers, socket_workers())) as pool:
        return sorted(p for p in pool.map(open_port, ports) if p)


def identify_host(host, ports=COMMON_PORTS, unit=DEFAULT_UNIT, verbose=True,
                  timeout=1.5):
    """Probe every open port on `host` for a SunSpec identity.

    Answers the question a refused port 502 leaves open: is this the stick with
    Modbus switched off, or some unrelated device that happens to have a similar
    MAC? A SunSpec serial on any port settles it -- and finds Modbus if the
    firmware moved it off 502.
    """
    try:
        name = socket.gethostbyaddr(host)[0]
    except (OSError, socket.herror):
        name = None
    if verbose:
        print(f"{host} reverse DNS: {name or 'none'}", file=sys.stderr)
    open_ports = scan_ports(host, ports, timeout=timeout)
    if verbose:
        print(f"{host} open ports: "
              + (", ".join(str(p) for p in open_ports) or "none of the ones tried"),
              file=sys.stderr)
    serials = {}
    for port in open_ports:
        found = probe_serial(host, port, unit, timeout=3.0, attempts=1)
        if found:
            serials[port] = found
            if verbose:
                print(f"  port {port} speaks SunSpec, serial {found}", file=sys.stderr)
    return {"host": host, "reverse_dns": name, "open_ports": open_ports,
            "serials": serials}


def resolve_host(hint=None, serial=KNOWN_SERIAL, port=DEFAULT_PORT, unit=DEFAULT_UNIT,
                 cache=HOST_CACHE, verbose=True):
    """Resolve the inverter's current address, cheapest method first.

    Order: explicit hint, cached address, last address seen while writing this
    script, ARP entries whose MAC resembles the stick's, then a subnet sweep.
    Every candidate is confirmed by serial number, so a wrong hit is never
    returned -- which is what makes the fuzzy MAC matching safe.
    """
    tried = []
    cached = None
    try:
        with open(cache) as fh:
            cached = fh.read().strip() or None
    except OSError:
        pass

    arp_hits = [ip for ip, _mac, _score in stick_candidates(KNOWN_MAC)]
    for addr in (hint, cached, LAST_KNOWN_IP, *arp_hits):
        if not addr or addr in tried:
            continue
        tried.append(addr)
        found = probe_serial(addr, port, unit)
        if found and (serial is None or found == serial):
            remember_host(addr, cache)
            return addr
        if found and verbose:
            print(f"{addr} answered but reports serial {found}, not {serial}",
                  file=sys.stderr)

    prefixes = scan_prefixes(known_hosts=tried)
    if verbose:
        print(f"inverter not at {', '.join(tried)} -- searching the network",
              file=sys.stderr)
        if not prefixes:
            print("no usable IPv4 interface found -- nothing to scan", file=sys.stderr)
    addr = scan_for_inverter(serial, port, unit, subnets=prefixes, verbose=verbose)
    if addr:
        if verbose:
            print(f"found inverter at {addr}", file=sys.stderr)
        remember_host(addr, cache)
        return addr

    # Nothing served Modbus. Before giving up, ask the link layer whether the
    # stick is on the network at all -- that separates "moved / DHCP changed"
    # from "online but Modbus is dead" from "not on this network".
    mac_hits = find_by_mac(prefixes, KNOWN_MAC, verbose=verbose)
    swept = ", ".join(f"{p}.0/24" for p in prefixes) or "no subnet"
    if mac_hits:
        seen = []
        for ip, mac, score in mac_hits:
            why = MAC_MATCH_REASONS.get(score, "similar MAC")
            if verbose:
                print(f"{ip} has MAC {mac} ({why}) -- probing it with a full timeout",
                      file=sys.stderr)
            if ip in tried:
                seen.append(f"{ip} ({mac}, {why}, already probed)")
                continue
            found = probe_serial(ip, port, unit)
            if found and (serial is None or found == serial):
                if verbose:
                    print(f"found inverter at {ip} (matched by MAC {mac})", file=sys.stderr)
                remember_host(ip, cache)
                return ip
            seen.append(f"{ip} ({mac}, {why}, serial probe -> {found!r})")
        raise ModbusError(
            f"a device with the stick's MAC is on the network but is not serving "
            f"Modbus on port {port}: {'; '.join(seen)} -- power-cycle the DTS-WL-G3 "
            f"stick, or check that Modbus TCP is still enabled on it")
    raise ModbusError(
        f"could not find an inverter with serial {serial}: probed "
        f"{', '.join(tried) or 'nothing'} directly, swept {swept} for port {port}, "
        f"and MAC {KNOWN_MAC} is not in the ARP cache either -- the stick looks "
        f"offline or is on a different network than this host")


def remember_host(addr, cache=HOST_CACHE):
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w") as fh:
            fh.write(addr)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def s16(value):
    """Interpret a raw register as a signed 16-bit integer."""
    return value - 0x10000 if value > 0x7FFF else value


def ascii_field(raw, first_reg, n_regs):
    chunk = raw[first_reg * 2:(first_reg + n_regs) * 2]
    return chunk.split(b"\x00")[0].decode("ascii", "replace").strip() or None


# --------------------------------------------------------------------------- #
# SunSpec: identity + nameplate + the two working temperatures
# --------------------------------------------------------------------------- #
LIMIT_REFRESH_S = 60  # power limit is a setting, not a measurement


def read_sunspec(mb, cache=None):
    """SunSpec identity, nameplate, status and power limit.

    Pass a dict as `cache` to keep it across calls and the static half of this
    is read exactly once. That matters more than it looks: uncached, this
    function is 13 of the 16 Modbus transactions a poll costs, and the stick
    opens and tears down a TCP connection for every one of them. Only model 701
    (state and the two temperatures) actually changes on a poll timescale --
    the signature, the model chain, the nameplate and the serial number never
    do, and the power limit is a setting, so it is refreshed on a timer rather
    than on every read.
    """
    if cache is None:
        cache = {}

    if "chain" not in cache:
        if bytes(b for r in mb.read(3, SUNSPEC_BASE, 2)
                 for b in struct.pack(">H", r)) != b"SunS":
            raise ModbusError(f"no SunSpec signature at register {SUNSPEC_BASE}")
        chain, addr = {}, SUNSPEC_BASE + 2
        for _ in range(32):  # bounded: this device advertises 5 models
            model_id, model_len = mb.read(3, addr, 2)
            if model_id in (0, 0xFFFF):
                break
            chain[model_id] = (addr, model_len)
            addr += 2 + model_len
        cache["chain"] = chain

        cache["static"] = {
            "models": {mid: {"addr": a, "len": l} for mid, (a, l) in chain.items()},
        }
        if 1 in chain:
            a, l = chain[1]
            raw = mb.read_bytes(3, a + 2, l)
            cache["static"]["device"] = {
                "manufacturer": ascii_field(raw, 0, 16),
                "model": ascii_field(raw, 16, 16),
                "options": ascii_field(raw, 32, 8),
                "firmware": ascii_field(raw, 40, 8),
                "serial": ascii_field(raw, 48, 16),
            }
        if 702 in chain:
            a, _ = chain[702]
            regs = mb.read(3, a + 2, 20)
            cache["static"]["nameplate"] = {
                "w_max": regs[0],
                "va_max": regs[5],
                "var_max_inject": regs[6],
            }

    chain = cache["chain"]
    info = dict(cache["static"])

    if 701 in chain:
        a, _ = chain[701]
        # offsets within model 701 payload: St=1 InvSt=2 ConnSt=3 TmpAmb=33 TmpSnk=35
        st, inv_st, conn_st = mb.read(3, a + 2 + 1, 3)
        tmp = mb.read(3, a + 2 + 33, 3)
        states = {0: "OFF", 1: "ON"}
        inv_states = {1: "OFF", 2: "SLEEPING", 3: "RUNNING", 4: "THROTTLED",
                      5: "SHUTTING_DOWN", 6: "FAULT", 7: "STANDBY"}
        info["status"] = {
            "state": states.get(st, st),
            "inverter_state": inv_states.get(inv_st, inv_st),
            "grid_connected": conn_st == 1,
            "temp_ambient_c": s16(tmp[0]),
            "temp_heatsink_c": s16(tmp[2]),
        }

    if 704 in chain and time.time() - cache.get("limit_at", 0) >= LIMIT_REFRESH_S:
        a, _ = chain[704]
        # offsets: WMaxLimPctEna=12 WMaxLimPct=13, scale factor WMaxLimPct_SF=52
        ena, pct = mb.read(3, a + 2 + 12, 2)
        sf = s16(mb.read(3, a + 2 + 52, 1)[0])
        cache["limit"] = {
            "enabled": bool(ena),
            "limit_pct": round(pct * (10 ** sf), 2),
            "control_model_addr": a,
        }
        cache["limit_at"] = time.time()
    if "limit" in cache:
        info["power_limit"] = cache["limit"]

    return info


# --------------------------------------------------------------------------- #
# Vendor live block (FC=0x04)
# --------------------------------------------------------------------------- #
# Exactly one past the highest offset used below (0x00C1, battery power). Worth
# keeping tight: the stick caps a read at 100 registers, so 194 costs two
# transactions where the old 208 cost three -- a third of the traffic for
# nothing. Raising this past 0x00C8 silently adds a whole extra round trip.
VENDOR_SPAN = 0x00C2


def read_live(mb):
    r = mb.read(4, 0x0000, VENDOR_SPAN)

    def v(a):   # 0.1 V
        return round(r[a] * 0.1, 1)

    def i(a):   # 0.01 A, signed (2026-10-16: unsigned gave ~655 A for small negative currents)
        return round(s16(r[a]) * 0.01, 2)

    def w(a):   # 1 W, signed
        return s16(r[a])

    mppt = []
    for n, (va, ia, pa) in enumerate(
        ((0x001B, 0x001C, 0x001D), (0x001E, 0x001F, 0x0020), (0x0021, 0x0022, 0x0023)), 1
    ):
        mppt.append({"tracker": n, "voltage_v": v(va), "current_a": i(ia), "power_w": w(pa)})

    pv_total = r[0x00BF]
    ac_phases = [
        {"phase": p,
         "voltage_v": v(va), "current_a": i(ia), "power_w": w(pa),
         "reactive_var": s16(r[qa])}
        for p, va, ia, pa, qa in (
            ("L1", 0x0043, 0x0046, 0x004A, 0x004E),
            ("L2", 0x0044, 0x0047, 0x004B, 0x004F),
            ("L3", 0x0045, 0x0048, 0x004C, 0x0050),
        )
    ]
    ac_total = sum(p["power_w"] for p in ac_phases)

    # House consumption, per phase. Register roles verified on 139 831 samples
    # of raw_block.csv (2026-08-14 .. 2026-09-23):
    #   0x0058-0x005A  apparent power S [VA] -- equals V*I to 0.2 % (median
    #                  S/(V*I) = 1.002 over the whole capture).
    #   0x005C-0x005E  REAL power P [W] -- NOT reactive. Two independent facts:
    #                  (a) sum(0x5C..0x5E) == 0x00B6 in every sample, and
    #                  (b) P/S rises monotonically with load: 0.51 at 0.5-1 kVA
    #                  (night standby, switching PSUs), 0.62 at 1-2 kVA, 0.89 at
    #                  2-4 kVA, 0.95 at 4-8 kVA, 0.998 at 11.9 kVA (EV charger).
    #                  That is how a power factor behaves; reactive power would
    #                  do the opposite. 0x00B6 also matches S-Miles "consumption"
    #                  directly (11 869 W vs 11.89 kW, 2026-09-23 23:17).
    # Until 2026-09-24 this code read 0x5C-0x5E as reactive power and published
    # sqrt(S^2 - Q^2) -- which, Q actually being P, is the REACTIVE power. That
    # inflated night standby (0.8*S published vs 0.5*S real, e.g. 900 W vs the
    # 545 W S-Miles showed) and collapsed an 11.9 kW EV charge to ~750 W. Every
    # figure derived from it (grid power, import/export energy) inherited the
    # error.
    load_phases = []
    for p, va, ia, sa, pa in (
        ("L1", 0x0051, 0x0054, 0x0058, 0x005C),
        ("L2", 0x0052, 0x0055, 0x0059, 0x005D),
        ("L3", 0x0053, 0x0056, 0x005A, 0x005E),
    ):
        apparent, real = w(sa), w(pa)
        reactive = round(math.sqrt(max(apparent * apparent - real * real, 0)))
        load_phases.append({
            "phase": p, "voltage_v": v(va), "current_a": i(ia),
            "power_w": real, "apparent_va": apparent, "reactive_var": reactive,
            "power_factor": round(real / apparent, 3) if apparent else None,
        })
    load_total = sum(p["power_w"] for p in load_phases)
    load_apparent = sum(p["apparent_va"] for p in load_phases)
    load_total_register = w(0x00B6)  # the inverter's own total; == load_total

    # Grid exchange is NOT measured anywhere in this block. Checked against two
    # snapshots 2.4 kW apart in PV output: no 16- or 32-bit register tracks
    # (pv - load) at both levels. 0x0060 looked right at one operating point
    # (5863 W vs the dashboard's 5.92 kW) but barely moved when PV fell by 35%,
    # so that match was a coincidence. The dashboard computes the figure too.
    #
    # Derived from the measured inverter output minus the measured load. An
    # earlier note here claimed this only holds while the battery is idle --
    # that was wrong. ac_total is measured on the AC phases, so it already
    # contains whatever the pack contributed, which the DC balance confirms:
    # (pv + battery 0x00C1) * efficiency == ac_total across a full discharge,
    # at 95% on the PV path and 92% on the battery path. The AC-node equation
    # therefore stands whatever the battery is doing.
    #
    # Both terms are real power (W) since the 0x5C-0x5E fix above, so the
    # household power factor no longer biases this figure.
    grid_derived = ac_total - load_total

    return {
        "pv": {
            "trackers": mppt,
            "total_power_w": pv_total,
            "sum_of_trackers_w": sum(m["power_w"] for m in mppt),
        },
        "ac_output": {
            "phases": ac_phases,
            "total_power_w": ac_total,
            "frequency_hz": round(r[0x0041] * 0.01, 2),
        },
        "consumption": {
            "phases": load_phases,
            "total_power_w": load_total,          # moc czynna (W), suma 0x5C-0x5E; jak w S-Miles
            "total_power_w_register": load_total_register,  # 0x00B6, ten sam wynik z jednego rejestru
            "total_apparent_va": load_apparent,   # moc pozorna (VA), suma 0x58-0x5A
            "power_factor": (round(load_total / load_apparent, 3)
                             if load_apparent else None),
        },
        "grid": {
            "power_w_derived": grid_derived,
            "_derivation": "ac_output.total_power_w - consumption.total_power_w; "
                           "not measured directly (both terms are real power)",
            "voltage_v": [v(0x003E), v(0x003F), v(0x0040)],
            "frequency_hz": round(r[0x0042] * 0.01, 2),
        },
        "ac_power_secondary_w": w(0x00A2),  # tracks 0.95x the phase-power sum; exact
                                           # meaning unknown, but a real measurement
        "efficiency_pct": round(ac_total / pv_total * 100, 1) if pv_total else None,
        "battery": {
            "_confidence": "SOC tentative; power confirmed in both directions",
            "soc_pct": r[0x009F],
            "soc_pct_alt": r[0x00B4],
            # 0x002E, not 0x003A (used until 1.2.6). On 139 840 samples of
            # raw_block.csv 0x002E * current (0x0030:0x0031, 0.01 A) equals the
            # battery power 0x0033: median ratio 1.0004. It rises while charging,
            # sags while discharging and stays within 50-57 V, a 16-cell LFP
            # pack. 0x003A (380-452 V) gives 7.7 times the power and climbs with
            # the sun: the high-voltage DC bus, kept under tentative.dc_v.
            "voltage_v": v(0x002E),
            # 0x00C1 tracks (ac_output - pv*0.95) at r=0.9999 over a full evening
            # discharge, sits at exactly 0 while the pack is full and idle, and
            # runs 8.9% above the AC-side figure at every load -- a ratio, not an
            # offset, i.e. the DC->AC conversion loss (92%). So this is battery
            # power on the DC side. 0x0033 mirrors it to within +-12 W.
            #
            # Charging confirmed too, on 2026-08-20 data: the register goes
            # negative, and in the last 3000 stored samples every rise in SOC
            # happened while it was negative and none while it was positive.
            # The DC balance holds on that side as well -- ac_output is 84% of
            # (pv + battery) with the pack absorbing ~3.7 kW, i.e. the PV enters
            # both the house and the battery through the same conversion loss.
            "power_w": w(0x00C1),
            "power_w_mirror": w(0x0033),
            "_power_note": "DC side, positive = discharging, negative = charging",
        },
        "tentative": {
            "_note": "weaker evidence than the confirmed fields above",
            "dc_v": [v(0x003A), v(0x003B), v(0x003C)],
        },
    }


RAW_SPAN = 0x0100  # wider than VENDOR_SPAN: also covers still-unidentified registers


def read_raw_block(mb, span=RAW_SPAN):
    """Every register in `span`, for spotting unidentified values (e.g. battery
    charge/discharge power) by comparing against independently known
    quantities such as SOC delta over time times BATTERY_CAPACITY_WH."""
    regs = []
    for base in range(0, span, mb.MAX_REGS):
        regs += mb.read(4, base, min(mb.MAX_REGS, span - base))
    return regs


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #
def render(snap):
    dev = snap.get("sunspec", {}).get("device", {}) or {}
    stat = snap.get("sunspec", {}).get("status", {}) or {}
    live = snap["live"]
    out = []
    out.append(f"{dev.get('manufacturer','?')} {dev.get('model','?')}  "
               f"S/N {dev.get('serial','?')}  fw {dev.get('firmware','?')}")
    out.append(f"{stat.get('inverter_state','?')} | grid "
               f"{'connected' if stat.get('grid_connected') else 'disconnected'} | "
               f"ambient {stat.get('temp_ambient_c','?')} C, "
               f"heatsink {stat.get('temp_heatsink_c','?')} C")
    lim = snap.get("sunspec", {}).get("power_limit", {})
    if lim:
        out.append(f"power limit: {'ON' if lim['enabled'] else 'off'} "
                   f"at {lim['limit_pct']}%")
    out.append("")
    out.append("PV                    V        A        W")
    for m in live["pv"]["trackers"]:
        out.append(f"  MPPT{m['tracker']}          {m['voltage_v']:8.1f} "
                   f"{m['current_a']:8.2f} {m['power_w']:8d}")
    out.append(f"  total{'':>34}{live['pv']['total_power_w']:8d}")
    out.append("")
    out.append("AC output             V        A        W      var")
    for p in live["ac_output"]["phases"]:
        out.append(f"  {p['phase']}           {p['voltage_v']:8.1f} {p['current_a']:8.2f} "
                   f"{p['power_w']:8d} {p['reactive_var']:8d}")
    out.append(f"  total{'':>34}{live['ac_output']['total_power_w']:8d}")
    out.append(f"  {live['ac_output']['frequency_hz']} Hz")
    out.append("")
    eff = live["efficiency_pct"]
    out.append("flows                     W")
    out.append(f"  PV                 {live['pv']['total_power_w']:8d}")
    out.append(f"  inverter AC out    {live['ac_output']['total_power_w']:8d}")
    out.append(f"  house consumption  {live['consumption']['total_power_w']:8d}")
    out.append(f"  grid (derived)     {live['grid']['power_w_derived']:8d}")
    out.append(f"  efficiency         {eff if eff is not None else 'n/a':>8}%")
    bat = live["battery"]
    out.append(f"  battery SOC        {bat['soc_pct']:8d}%   (tentative; "
               f"{bat['voltage_v']} V, power register not yet identified)")
    return "\n".join(out)


def snapshot(mb):
    snap = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    try:
        snap["sunspec"] = read_sunspec(mb)
    except ModbusError as exc:
        snap["sunspec_error"] = str(exc)
    snap["live"] = read_live(mb)
    return snap


def main():
    ap = argparse.ArgumentParser(
        description="Read a Hoymiles HIT-10L-G3 over Modbus TCP (read-only).")
    ap.add_argument("--host", default=DEFAULT_HOST,
                    help="inverter address, or 'auto' to find it by serial number")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--unit", type=int, default=DEFAULT_UNIT)
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    ap.add_argument("--watch", type=float, metavar="SECONDS",
                    help="repeat forever with this interval")
    ap.add_argument("--find", action="store_true",
                    help="show detected interfaces and the subnets that would be "
                         "swept, resolve the inverter, then exit")
    ap.add_argument("--identify", metavar="ADDRESS",
                    help="port-scan one host and report what it is: reverse DNS, "
                         "open ports, and any SunSpec serial found on them")
    ap.add_argument("--all-ports", action="store_true",
                    help="with --identify, scan all 65535 ports instead of a "
                         "curated list (slow, a few minutes)")
    ap.add_argument("--port-timeout", type=float, default=1.5, metavar="SECONDS",
                    help="per-port connect timeout for --identify (default 1.5; "
                         "0.5 is plenty on a local LAN and makes --all-ports ~3x "
                         "faster)")
    ap.add_argument("--wait-for", type=float, metavar="SECONDS",
                    help="keep retrying discovery until the inverter answers or "
                         "this many seconds have passed -- use it while "
                         "power-cycling the stick")
    args = ap.parse_args()

    if args.wait_for:
        deadline = time.time() + args.wait_for
        attempt = 0
        while True:
            attempt += 1
            try:
                host = resolve_host(port=args.port, unit=args.unit, verbose=False)
            except ModbusError as exc:
                left = deadline - time.time()
                if left <= 0:
                    print(f"error: gave up after {args.wait_for:.0f}s -- {exc}",
                          file=sys.stderr)
                    return 1
                print(f"attempt {attempt}: still nothing, {left:.0f}s left",
                      file=sys.stderr, flush=True)
                time.sleep(min(10.0, max(1.0, left)))
                continue
            print(f"inverter at {host} (after {attempt} attempt(s))")
            return 0

    if args.identify:
        ports = tuple(range(1, 65536)) if args.all_ports else COMMON_PORTS
        info = identify_host(args.identify, ports, args.unit,
                             timeout=args.port_timeout)
        if info["serials"]:
            for port, found in sorted(info["serials"].items()):
                verdict = ("this is the inverter" if found == KNOWN_SERIAL
                           else f"a SunSpec device, but serial {found} != {KNOWN_SERIAL}")
                print(f"{info['host']}:{port} -> {verdict}")
            return 0
        print(f"{info['host']} exposes no Modbus/SunSpec service on the ports "
              f"scanned ({len(ports)} port(s)); open ports: "
              + (", ".join(str(p) for p in info["open_ports"]) or "none"))
        return 1

    if args.find:
        ifaces = local_interfaces()
        print("interfaces: " + (", ".join(str(i) for i in ifaces) or "none"), flush=True)
        print(f"gateway:    {default_gateway() or 'none'}", flush=True)
        print("would sweep: " + ", ".join(
            f"{p}.0/24" for p in scan_prefixes(known_hosts=[LAST_KNOWN_IP])), flush=True)
        try:
            host = resolve_host(port=args.port, unit=args.unit)
        except ModbusError as exc:
            print(f"error: {exc}", file=sys.stderr)
            # The ping sweep has just refreshed the ARP cache. Dump it: a LAN with
            # only the gateway in it means this host is isolated from the other
            # clients (guest SSID, AP/client isolation, VPN) -- a completely
            # different problem from a stick that is switched off.
            table = arp_table()
            near = [f"{ip} ({mac}: {MAC_MATCH_REASONS.get(score, 'similar')})"
                    for ip, mac, score in stick_candidates(KNOWN_MAC, table)]
            print(f"MACs resembling the stick's {KNOWN_MAC}: "
                  + (", ".join(near) or "none"), file=sys.stderr)
            unicast = {ip: mac for ip, mac in table.items()
                       if not ipaddress.ip_address(ip).is_multicast
                       and not ip.endswith(".255")}
            print(f"ARP cache holds {len(unicast)} unicast neighbour(s):", file=sys.stderr)
            for ip in sorted(unicast, key=ipaddress.ip_address):
                print(f"  {ip:<16} {unicast[ip]}", file=sys.stderr)
            # A near-MAC match that refuses 502 is the interesting case: find out
            # what it actually exposes, and whether Modbus just moved ports.
            for ip, mac, _score in stick_candidates(KNOWN_MAC, table)[:2]:
                print(f"identifying {ip} ({mac}) ...", file=sys.stderr)
                info = identify_host(ip, COMMON_PORTS, args.unit)
                for port, found in sorted(info["serials"].items()):
                    print(f"  -> SunSpec serial {found} on port {port}"
                          f"{' -- this is the inverter' if found == KNOWN_SERIAL else ''}",
                          file=sys.stderr)
            return 1
        print(f"inverter at {host}")
        return 0

    host = args.host
    if host == "auto":
        try:
            host = resolve_host(port=args.port, unit=args.unit)
        except ModbusError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    mb = ModbusTCP(host, args.port, args.unit)
    while True:
        try:
            snap = snapshot(mb)
        except ModbusError as exc:
            print(f"error: {exc}", file=sys.stderr)
            if not args.watch:
                return 1
        else:
            print(json.dumps(snap, indent=2) if args.json else render(snap), flush=True)
        if not args.watch:
            return 0
        time.sleep(args.watch)
        if not args.json:
            print()


if __name__ == "__main__":
    sys.exit(main())
