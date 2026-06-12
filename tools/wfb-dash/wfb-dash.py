#!/usr/bin/env python3
"""wfb-dash -- live metrics dashboard for the ARC WFB link (both ends).

    ./wfb-dash.py --port 8090

serves a single-page, auto-refreshing (1.5 s) dark dashboard that fuses
three read-only data sources:

  1. GS runtime health JSON (wfb-radio-runtime snapshot, rewritten ~1/s):
       /tmp/arc-dev-bridge-wfb-health.json
     -> lifecycle, live channel, last_retune, per-stream RX/TX counters,
        and radiotap RSSI on received frames = how loudly the GS hears
        the drone.

  2. GS supervision log (dev-bridge agility events, ANSI-colored tracing):
       /tmp/wfb-night/gs-logs/gs-agility.log
     -> "sweep locked channel=N" / "sweep retune channel=N" /
        "rendezvous sweep started channels=[..]" / "following announced
        move channel=N" lines give the lock / sweep / follow state.
     Tail-seek read (last 512 KiB) so a multi-GB log stays cheap.

  3. Drone side over SSH (read-only, BatchMode, ConnectTimeout 5):
       ssh pi@100.121.145.106 'docker logs arc-wfb-link-1 --tail 120 2>&1'
     -> RX_ANT lines for stream_id=2 = how loudly the drone hears the GS,
        per RX chain. Polled every ~3 s in a background thread; the last
        good sample is cached and served with a staleness stamp, so a
        flapping tailnet degrades to "drone: unreachable (Xs ago)" instead
        of breaking the page.

Signal coloring matches tools/wfb-walkout in the arc-uas repo:
    go    avg >= -78 dBm
    warn  avg in [-84, -78)
    no-go avg <  -84 dBm

Pure python3 stdlib. No third-party deps. Everything is read-only; this
tool never reconfigures the link.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------------------
# Defaults (overridable via CLI flags)
# ---------------------------------------------------------------------------

DEFAULT_PORT = 8090
DEFAULT_HEALTH_FILE = "/tmp/arc-dev-bridge-wfb-health.json"
DEFAULT_GS_LOG = "/tmp/wfb-night/gs-logs/gs-agility.log"
DEFAULT_DRONE_HOST = "pi@100.121.145.106"
DEFAULT_CONTAINER = "arc-wfb-link-1"
DEFAULT_DRONE_TAIL = 120
DEFAULT_DRONE_STREAM = 2        # control/uplink stream: drone hears GS
DEFAULT_DRONE_INTERVAL = 3.0    # seconds between SSH polls
DEFAULT_SSH_TIMEOUT = 15        # hard subprocess timeout (ConnectTimeout is 5)
GS_LOG_TAIL_BYTES = 512 * 1024  # tail-seek window into the GS log
GS_EVENT_FEED_LEN = 12          # events shown in the activity feed

# Go / no-go RSSI thresholds (dBm) -- keep in lockstep with
# arc-uas tools/wfb-walkout (PASS >= -78, WARN [-84, -78), FAIL < -84).
PASS_RSSI = -78
FAIL_RSSI = -84

# ---------------------------------------------------------------------------
# Parsing helpers (pure functions -- unit-tested in tests/)
# ---------------------------------------------------------------------------

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
ISO_TS_RE = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)")

# GS dev-bridge agility events (tracing fmt, ANSI-colored in the log):
#   ... INFO dev_bridge: sweep retune channel=149
#   ... INFO dev_bridge: sweep locked channel=165
#   ... WARN dev_bridge: rendezvous sweep started channels=[165,149] reason=beacon_silence
#   ... INFO dev_bridge: following announced move channel=149
#   ... WARN dev_bridge: recovery ladder rung=kick_rx reason="beacon_silence" ...
SWEEP_RE = re.compile(r"sweep\s+(?P<kind>retune|locked)\s+channel=(?P<channel>\d+)")
SWEEP_STARTED_RE = re.compile(
    r"sweep started\s+channels=\[(?P<channels>[\d,\s]*)\](?:\s+reason=(?P<reason>\S+))?"
)
FOLLOWING_RE = re.compile(r"following announced move\s+channel=(?P<channel>\d+)")
ANNOUNCE_RE = re.compile(
    r"drone announced a channel move.*?next_channel\s*=\s*(?P<channel>\d+)")
RECOVERY_RE = re.compile(r"recovery ladder\s+rung=(?P<rung>\S+)")

# wfb-ng wfb_rx stat line, wrapped by wfb-link's tracing pump in docker logs:
#   <ts_ms>  RX_ANT  <freq>:<mcs>:<bw>  <ant_id_hex>  <pkts>:<rssi_min>:<rssi_avg>:<rssi_max>[:<snr...>]  stream_id=2
RX_ANT_RE = re.compile(
    r"RX_ANT\s+"
    r"(?P<freq>\d+):(?P<mcs>[^:\s]+):(?P<bw>\d+)\s+"
    r"(?P<ant>[0-9a-fA-F]+)\s+"
    r"(?P<pkts>\d+):(?P<rmin>-?\d+):(?P<ravg>-?\d+):(?P<rmax>-?\d+)"
    r"(?::(?P<smin>-?\d+):(?P<savg>-?\d+):(?P<smax>-?\d+))?"
)
STREAM_ID_RE = re.compile(r"stream_id\s*=\s*(\d+)")

# Drone-side status-equivalent lines (channel / hop state), if the container
# logs them. Absent in steady state -- parser degrades to None gracefully.
DRONE_HOP_STATE_RE = re.compile(r"hop_state\s*=\s*\"?(?P<state>[A-Za-z_]+)\"?")
DRONE_CHANNEL_RE = re.compile(r"\bchannel\s*=\s*(?P<channel>\d+)")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def parse_iso_ts(s: str) -> float:
    """Tracing ISO-8601 UTC timestamp ('...Z') -> unix seconds (float)."""
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).timestamp()


def read_tail(path: str, max_bytes: int = GS_LOG_TAIL_BYTES) -> str:
    """Read at most the last max_bytes of a file (seek, don't slurp)."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
    # Drop the (possibly partial) first line when we landed mid-file.
    if size > max_bytes:
        nl = data.find(b"\n")
        if nl >= 0:
            data = data[nl + 1:]
    return data.decode("utf-8", errors="replace")


def parse_gs_events(text: str) -> list[dict]:
    """Extract agility events from a GS log capture, oldest first.

    Each event: {ts (unix float | None), ts_iso, kind, channel, channels,
    reason, rung} with kind in {"locked", "retune", "sweep_started",
    "following", "recovery"}.
    """
    events: list[dict] = []
    for raw_line in text.splitlines():
        line = strip_ansi(raw_line)
        ts_m = ISO_TS_RE.search(line)
        ts_iso = ts_m.group(1) if ts_m else None
        ts = parse_iso_ts(ts_iso) if ts_iso else None

        m = SWEEP_RE.search(line)
        if m:
            events.append({
                "ts": ts, "ts_iso": ts_iso, "kind": m.group("kind"),
                "channel": int(m.group("channel")),
                "channels": None, "reason": None, "rung": None,
            })
            continue
        m = SWEEP_STARTED_RE.search(line)
        if m:
            chans = [int(c) for c in m.group("channels").replace(" ", "").split(",") if c]
            events.append({
                "ts": ts, "ts_iso": ts_iso, "kind": "sweep_started",
                "channel": None, "channels": chans,
                "reason": m.group("reason"), "rung": None,
            })
            continue
        m = FOLLOWING_RE.search(line)
        if m:
            events.append({
                "ts": ts, "ts_iso": ts_iso, "kind": "following",
                "channel": int(m.group("channel")),
                "channels": None, "reason": None, "rung": None,
            })
            continue
        m = ANNOUNCE_RE.search(line)
        if m:
            events.append({
                "ts": ts, "ts_iso": ts_iso, "kind": "announce",
                "channel": int(m.group("channel")),
                "channels": None, "reason": None, "rung": None,
            })
            continue
        m = RECOVERY_RE.search(line)
        if m:
            events.append({
                "ts": ts, "ts_iso": ts_iso, "kind": "recovery",
                "channel": None, "channels": None, "reason": None,
                "rung": m.group("rung"),
            })
    return events


def derive_link_state(events: list[dict]) -> dict:
    """Walk agility events oldest-to-newest and derive the GS link state.

    Returns {state, channel, since (unix | None)} where state is one of
    "LOCKED", "SWEEPING", "FOLLOWING", "UNKNOWN". `since` is the timestamp
    of the transition INTO the current state (retunes during one sweep run
    keep the sweep's start time; lock-on-same-channel keeps the original
    lock time).

    A retune seen while FOLLOWING is the backend confirmation of the
    announced move ("following announced move channel=N" is immediately
    followed by "sweep retune channel=N"), NOT a sweep hunt -- it keeps
    the FOLLOWING state. Retunes in any other state mean SWEEPING.
    """
    state = "UNKNOWN"
    channel = None
    since = None
    for ev in events:
        kind = ev["kind"]
        if kind == "locked":
            if state != "LOCKED" or channel != ev["channel"]:
                since = ev["ts"]
            state, channel = "LOCKED", ev["channel"]
        elif kind == "sweep_started":
            if state != "SWEEPING":
                since = ev["ts"]
            state = "SWEEPING"
        elif kind == "retune":
            if state == "FOLLOWING":
                channel = ev["channel"]   # confirm of the announced move
            else:
                if state != "SWEEPING":
                    since = ev["ts"]
                state, channel = "SWEEPING", ev["channel"]
        elif kind == "following":
            if state != "FOLLOWING" or channel != ev["channel"]:
                since = ev["ts"]
            state, channel = "FOLLOWING", ev["channel"]
        # "announce" / "recovery" events don't change lock state.
    return {"state": state, "channel": channel, "since": since}


def parse_rx_ant(text: str, stream: int | None = DEFAULT_DRONE_STREAM) -> dict:
    """Aggregate RX_ANT lines from a drone docker-logs capture per chain.

    Returns {"chains": {chain_idx: {...}}, "freq": int | None,
    "note": str | None}. Per chain: lines, pkts, rssi_min, rssi_avg
    (packet-weighted across lines), rssi_max, last_avg, last_ts_iso.

    Stream filtering matches wfb-walkout: wfb-link's supervisor tags every
    forwarded wfb-ng stdout line with ``stream_id=N``. If the capture has
    RX_ANT lines but NONE carry a tag (raw wfb-ng output / format drift),
    all lines are accepted and a note says so.
    """
    tagged: list[dict] = []
    untagged: list[dict] = []
    for raw_line in text.splitlines():
        line = strip_ansi(raw_line)
        m = RX_ANT_RE.search(line)
        if not m:
            continue
        ant = int(m.group("ant"), 16)
        ts_m = ISO_TS_RE.search(line)
        sample = {
            "freq": int(m.group("freq")),
            "chain": ant & 0xFF,
            "pkts": int(m.group("pkts")),
            "rmin": int(m.group("rmin")),
            "ravg": int(m.group("ravg")),
            "rmax": int(m.group("rmax")),
            "ts_iso": ts_m.group(1) if ts_m else None,
        }
        sid_m = STREAM_ID_RE.search(line)
        if sid_m:
            if stream is None or int(sid_m.group(1)) == stream:
                tagged.append(sample)
        else:
            untagged.append(sample)

    note = None
    samples = tagged
    if not tagged and untagged:
        samples = untagged
        note = "no stream_id tags on RX_ANT lines; accepted all of them"

    chains: dict[int, dict] = {}
    freq = None
    for s in samples:
        freq = s["freq"]
        c = chains.setdefault(s["chain"], {
            "lines": 0, "pkts": 0, "rssi_min": s["rmin"],
            "rssi_max": s["rmax"], "_wsum": 0.0,
            "last_avg": None, "last_ts_iso": None,
        })
        c["lines"] += 1
        c["pkts"] += s["pkts"]
        c["rssi_min"] = min(c["rssi_min"], s["rmin"])
        c["rssi_max"] = max(c["rssi_max"], s["rmax"])
        c["_wsum"] += s["ravg"] * s["pkts"]
        c["last_avg"] = s["ravg"]
        c["last_ts_iso"] = s["ts_iso"]
    for c in chains.values():
        c["rssi_avg"] = round(c["_wsum"] / c["pkts"], 1) if c["pkts"] else None
        del c["_wsum"]
    return {"chains": chains, "freq": freq, "note": note}


def parse_drone_status(text: str) -> dict:
    """Best-effort drone-side channel / hop_state from non-stat log lines.

    Steady-state containers emit only wfb_proc stat lines, so this usually
    returns {"channel": None, "hop_state": None}. RX_ANT/TX_ANT/PKT lines
    are skipped so their numeric fields can't be misread as a channel.
    """
    channel = None
    hop_state = None
    for raw_line in text.splitlines():
        line = strip_ansi(raw_line)
        if "RX_ANT" in line or "TX_ANT" in line or "\tPKT\t" in line or " PKT " in line:
            continue
        m = DRONE_HOP_STATE_RE.search(line)
        if m:
            hop_state = m.group("state")
        m = DRONE_CHANNEL_RE.search(line)
        if m:
            channel = int(m.group("channel"))
    return {"channel": channel, "hop_state": hop_state}


def rssi_class(dbm: float | None) -> str:
    """walkout-aligned go/no-go bucket: ok / warn / bad / na."""
    if dbm is None:
        return "na"
    if dbm >= PASS_RSSI:
        return "ok"
    if dbm >= FAIL_RSSI:
        return "warn"
    return "bad"


def summarize_health(health: dict) -> dict:
    """Pull the dashboard-relevant subset out of the runtime health JSON."""
    rx = health.get("rx") or {}
    sig = rx.get("signal") or {}
    rssi = sig.get("rssi_dbm") or {}
    snr = sig.get("snr_db") or {}
    meta = sig.get("metadata") or {}
    tx = health.get("tx") or {}
    streams = []
    for fwd in rx.get("rx_forwards") or []:
        cfg = fwd.get("config") or {}
        cid = cfg.get("channel_id") or {}
        cnt = fwd.get("counters") or {}
        frssi = ((fwd.get("signal") or {}).get("rssi_dbm")) or {}
        streams.append({
            "dir": "rx",
            "port": cid.get("radio_port"),
            "received": cnt.get("received"),
            "matched": cnt.get("matched"),
            "forwarded": cnt.get("forwarded"),
            "forwarded_bytes": fwd.get("forwarded_bytes"),
            "send_failed": cnt.get("send_failed"),
            "last_rx_unix_ms": fwd.get("last_rx_unix_ms"),
            "rssi_last": frssi.get("last"),
            "rssi_avg": frssi.get("average"),
        })
    tx_ports = [obs.get("source_radio_port")
                for obs in (tx.get("wfb_channel_observations") or [])]
    return {
        "lifecycle": health.get("lifecycle"),
        "result": health.get("result"),
        "updated_at_unix_ms": health.get("updated_at_unix_ms"),
        "channel": health.get("channel") or {},
        "bandwidth": health.get("bandwidth"),
        "last_retune": health.get("last_retune") or {},
        "rssi": {
            "last": rssi.get("last"),
            "min": rssi.get("min"),
            "max": rssi.get("max"),
            "average": rssi.get("average"),
            "snr_last": snr.get("last"),
            "snr_avg": snr.get("average"),
            "state": sig.get("state"),
            "quality_label": sig.get("quality_label"),
            "last_sample_unix_ms": sig.get("last_sample_unix_ms"),
            "source": meta.get("rssi_source"),
            "valid_frames": rx.get("rssi_valid_frames"),
        },
        "streams": streams,
        "tx": {
            "ports": tx_ports,
            "datagrams_received": tx.get("datagrams_received"),
            "submitted_frames": tx.get("submitted_frames"),
            "failed_submissions": tx.get("failed_submissions"),
            "dropped_datagrams": tx.get("dropped_datagrams"),
            "bytes_written": tx.get("bytes_written"),
            "last_submit_unix_ms": tx.get("last_submit_unix_ms"),
        },
    }


def compute_rates(prev: dict | None, cur: dict) -> dict:
    """Per-stream packet/byte rates from two summarize_health() snapshots.

    Keyed by "rx:<port>" plus "tx". Rates are None when there is no prior
    snapshot or the snapshots are not far enough apart (< 200 ms).
    """
    rates: dict[str, dict] = {}
    for s in cur["streams"]:
        rates[f"rx:{s['port']}"] = {"pkts_per_s": None, "bytes_per_s": None}
    rates["tx"] = {"pkts_per_s": None, "bytes_per_s": None}
    if not prev:
        return rates
    dt = (cur.get("updated_at_unix_ms", 0) - prev.get("updated_at_unix_ms", 0)) / 1000.0
    if dt < 0.2:
        return rates
    prev_streams = {s["port"]: s for s in prev["streams"]}
    for s in cur["streams"]:
        p = prev_streams.get(s["port"])
        if not p:
            continue
        d_pkts = (s["forwarded"] or 0) - (p["forwarded"] or 0)
        d_bytes = (s["forwarded_bytes"] or 0) - (p["forwarded_bytes"] or 0)
        if d_pkts < 0 or d_bytes < 0:    # runtime restarted, counters reset
            continue
        rates[f"rx:{s['port']}"] = {
            "pkts_per_s": round(d_pkts / dt, 1),
            "bytes_per_s": round(d_bytes / dt, 1),
        }
    d_tx_pkts = (cur["tx"]["submitted_frames"] or 0) - (prev["tx"]["submitted_frames"] or 0)
    d_tx_bytes = (cur["tx"]["bytes_written"] or 0) - (prev["tx"]["bytes_written"] or 0)
    if d_tx_pkts >= 0 and d_tx_bytes >= 0:
        rates["tx"] = {
            "pkts_per_s": round(d_tx_pkts / dt, 1),
            "bytes_per_s": round(d_tx_bytes / dt, 1),
        }
    return rates


# ---------------------------------------------------------------------------
# Collectors
# ---------------------------------------------------------------------------

class DronePoller(threading.Thread):
    """Background SSH poller for the drone container logs.

    Caches the last GOOD parse with its capture time; SSH failures only
    update the error/last-attempt fields so the dashboard can show
    "unreachable (last good Xs ago)" instead of losing the data.
    """

    daemon = True

    def __init__(self, host: str, container: str, tail: int, stream: int,
                 interval: float, ssh_timeout: float):
        super().__init__(name="drone-poller")
        self.host = host
        self.container = container
        self.tail = tail
        self.stream = stream
        self.interval = interval
        self.ssh_timeout = ssh_timeout
        self._lock = threading.Lock()
        self._last_good: dict | None = None    # {"ts", "rx", "status"}
        self._last_error: str | None = None
        self._last_attempt: float | None = None
        self._stop = threading.Event()

    def fetch_once(self) -> str:
        cmd = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=5",
            "-o", "StrictHostKeyChecking=accept-new",
            self.host,
            f"docker logs {self.container} --tail {self.tail} 2>&1",
        ]
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=self.ssh_timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip().splitlines()
            raise RuntimeError(err[-1] if err else f"ssh exit {proc.returncode}")
        return proc.stdout

    def poll(self) -> None:
        now = time.time()
        try:
            text = self.fetch_once()
            rx = parse_rx_ant(text, self.stream)
            status = parse_drone_status(text)
            with self._lock:
                self._last_good = {"ts": now, "rx": rx, "status": status}
                self._last_error = None
                self._last_attempt = now
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as e:
            with self._lock:
                self._last_error = str(e)
                self._last_attempt = now

    def run(self) -> None:
        while not self._stop.is_set():
            self.poll()
            self._stop.wait(self.interval)

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self, now: float) -> dict:
        with self._lock:
            good = self._last_good
            err = self._last_error
            attempt = self._last_attempt
        out = {
            "reachable": err is None and good is not None,
            "error": err,
            "host": self.host,
            "container": self.container,
            "stream": self.stream,
            "age_s": round(now - good["ts"], 1) if good else None,
            "last_attempt_age_s": round(now - attempt, 1) if attempt else None,
            "rx": None,
            "status": None,
        }
        if good:
            rx = good["rx"]
            chains = {}
            for idx, c in sorted(rx["chains"].items()):
                chains[str(idx)] = dict(c, klass=rssi_class(c["rssi_avg"]))
            out["rx"] = {"chains": chains, "freq": rx["freq"], "note": rx["note"]}
            out["status"] = good["status"]
        return out


class GsCollector:
    """Reads the health JSON + GS log on demand; keeps the previous health
    snapshot so per-stream rates can be derived between distinct writes."""

    def __init__(self, health_file: str, gs_log: str):
        self.health_file = health_file
        self.gs_log = gs_log
        self._lock = threading.Lock()
        self._prev_summary: dict | None = None
        self._last_rates: dict | None = None

    def collect(self, now: float) -> dict:
        out: dict = {"health": None, "health_error": None,
                     "log": None, "log_error": None}

        # --- health JSON ---
        try:
            with open(self.health_file, "r", encoding="utf-8") as f:
                health = json.load(f)
            summary = summarize_health(health)
            with self._lock:
                prev = self._prev_summary
                if prev is None or prev.get("updated_at_unix_ms") != summary.get("updated_at_unix_ms"):
                    rates = compute_rates(prev, summary)
                    # Only adopt fresh rates when they computed (dt ok).
                    if prev is not None:
                        self._last_rates = rates
                    self._prev_summary = summary
                rates_out = self._last_rates
            up_ms = summary.get("updated_at_unix_ms") or 0
            summary["age_s"] = round(now - up_ms / 1000.0, 1) if up_ms else None
            summary["rates"] = rates_out
            summary["rssi"]["klass"] = rssi_class(summary["rssi"].get("last"))
            out["health"] = summary
        except (OSError, json.JSONDecodeError) as e:
            out["health_error"] = f"{type(e).__name__}: {e}"

        # --- GS log ---
        try:
            text = read_tail(self.gs_log)
            events = parse_gs_events(text)
            state = derive_link_state(events)
            state["since_age_s"] = (
                round(now - state["since"], 1) if state["since"] else None
            )
            feed = [
                {k: ev[k] for k in ("ts_iso", "kind", "channel", "channels", "reason", "rung")}
                for ev in events[-GS_EVENT_FEED_LEN:]
            ]
            feed.reverse()  # newest first for display
            last_ts = events[-1]["ts"] if events else None
            out["log"] = {
                "state": state,
                "events": feed,
                "event_count": len(events),
                "last_event_age_s": round(now - last_ts, 1) if last_ts else None,
            }
        except OSError as e:
            out["log_error"] = f"{type(e).__name__}: {e}"

        return out


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

class Dashboard:
    def __init__(self, args: argparse.Namespace):
        self.gs = GsCollector(args.health_file, args.gs_log)
        self.drone: DronePoller | None = None
        if not args.no_drone:
            self.drone = DronePoller(
                host=args.drone_host, container=args.container,
                tail=args.drone_tail, stream=args.stream,
                interval=args.drone_interval, ssh_timeout=args.ssh_timeout,
            )

    def snapshot(self) -> dict:
        now = time.time()
        data = {
            "now_unix": round(now, 3),
            "thresholds": {"pass_dbm": PASS_RSSI, "fail_dbm": FAIL_RSSI},
            "gs": self.gs.collect(now),
            "drone": self.drone.snapshot(now) if self.drone else {
                "reachable": False, "error": "drone polling disabled (--no-drone)",
                "rx": None, "status": None, "age_s": None,
                "last_attempt_age_s": None, "host": None, "container": None,
                "stream": None,
            },
        }
        return data


def make_handler(app: Dashboard):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (stdlib API)
            if self.path in ("/", "/index.html"):
                body = PAGE_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/data.json":
                try:
                    body = json.dumps(app.snapshot()).encode("utf-8")
                    code = 200
                except Exception as e:  # defensive: never 500 without a body
                    body = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode()
                    code = 500
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def log_message(self, fmt, *log_args):  # quiet: stat polls every 1.5 s
            pass

    return Handler


# ---------------------------------------------------------------------------
# Page (inline CSS/JS, no frameworks)
# ---------------------------------------------------------------------------

PAGE_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>wfb-dash &middot; ARC WFB link</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --border: #21262d;
    --fg: #c9d1d9; --dim: #8b949e; --faint: #484f58;
    --ok: #3fb950; --warn: #d29922; --bad: #f85149;
    --info: #58a6ff; --mono: ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 16px; background: var(--bg); color: var(--fg);
    font-family: var(--mono); font-size: 13px; line-height: 1.45;
  }
  h1 { font-size: 14px; margin: 0 0 12px; color: var(--dim); font-weight: 600; }
  h1 .live { color: var(--ok); }
  h1 .stale { color: var(--bad); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 12px; }
  .panel {
    background: var(--panel); border: 1px solid var(--border);
    border-radius: 8px; padding: 12px 14px;
  }
  .panel h2 {
    font-size: 11px; text-transform: uppercase; letter-spacing: 1px;
    color: var(--dim); margin: 0 0 10px; font-weight: 600;
  }
  .banner {
    grid-column: 1 / -1; display: flex; align-items: baseline; gap: 18px;
    flex-wrap: wrap; font-size: 15px;
  }
  .state { font-size: 22px; font-weight: 700; }
  .state.LOCKED { color: var(--ok); }
  .state.SWEEPING { color: var(--bad); }
  .state.FOLLOWING { color: var(--warn); }
  .state.UNKNOWN { color: var(--faint); }
  .dim { color: var(--dim); } .faint { color: var(--faint); }
  .ok { color: var(--ok); } .warn { color: var(--warn); } .bad { color: var(--bad); }
  .na { color: var(--faint); }
  .meter { display: flex; align-items: center; gap: 8px; margin: 3px 0 8px; }
  .meter .label { width: 150px; color: var(--dim); flex: none; }
  .meter .bar {
    flex: 1; height: 14px; background: #0a0d12; border: 1px solid var(--border);
    border-radius: 3px; overflow: hidden; position: relative;
  }
  .meter .fill { height: 100%; transition: width .4s; }
  .fill.ok { background: var(--ok); } .fill.warn { background: var(--warn); }
  .fill.bad { background: var(--bad); } .fill.na { background: var(--faint); }
  .meter .val { width: 120px; text-align: right; flex: none; }
  /* threshold ticks at -78 / -84 dBm on the -100..-30 scale */
  .bar .tick { position: absolute; top: 0; bottom: 0; width: 1px; background: #ffffff2e; }
  table { border-collapse: collapse; width: 100%; }
  th, td { text-align: right; padding: 2px 8px; white-space: nowrap; }
  th { color: var(--dim); font-weight: 600; border-bottom: 1px solid var(--border); }
  th:first-child, td:first-child { text-align: left; padding-left: 0; }
  .events { max-height: 230px; overflow-y: auto; }
  .ev { display: flex; gap: 10px; padding: 1px 0; }
  .ev .t { color: var(--faint); flex: none; }
  .kv { display: grid; grid-template-columns: max-content 1fr; gap: 2px 14px; }
  .kv div:nth-child(odd) { color: var(--dim); }
  .err { color: var(--bad); }
  .legend { margin-top: 8px; color: var(--faint); font-size: 11px; }
</style>
</head>
<body>
<h1>wfb-dash &mdash; ARC WFB link &nbsp; <span id="beat" class="faint">&middot;</span>
  <span id="fetchstate" class="faint"></span></h1>
<div class="grid">
  <div class="panel banner" id="banner">
    <span class="state UNKNOWN" id="state">&mdash;</span>
    <span id="lockinfo" class="dim"></span>
    <span id="bannerextra" class="faint"></span>
  </div>

  <div class="panel">
    <h2>Signal &mdash; both ways</h2>
    <div id="signal"></div>
    <div class="legend">go &ge; -78 dBm &middot; warn &ge; -84 &middot; no-go &lt; -84
      (wfb-walkout thresholds) &middot; ticks at -78 / -84</div>
  </div>

  <div class="panel">
    <h2>Channel &amp; hop activity</h2>
    <div id="channel" class="kv"></div>
    <div style="margin-top:10px" class="events" id="events"></div>
  </div>

  <div class="panel">
    <h2>Per-stream packet rates (GS health)</h2>
    <div id="streams"></div>
  </div>

  <div class="panel">
    <h2>Ends</h2>
    <div id="ends" class="kv"></div>
  </div>
</div>

<script>
"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g,
  c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const STREAM_NAMES = {
  "rx:0": "video down (port 0)",
  "rx:1": "telemetry down (port 1)",
  "rx:3": "aux down (port 3)",
  "tx":   "control up (tx)",
};

// dBm -> bar percent: -100 dBm = 0 %, -30 dBm = 100 %
const SCALE_MIN = -100, SCALE_MAX = -30;
function pct(dbm) {
  if (dbm == null) return 0;
  return Math.max(0, Math.min(100, (dbm - SCALE_MIN) / (SCALE_MAX - SCALE_MIN) * 100));
}
function fmtAge(s) {
  if (s == null) return "?";
  if (s < 90) return s.toFixed(0) + "s";
  if (s < 5400) return (s / 60).toFixed(0) + "m";
  return (s / 3600).toFixed(1) + "h";
}
function fmtBytes(b) {
  if (b == null) return "&mdash;";
  if (b > 1e6) return (b / 1e6).toFixed(2) + " MB/s";
  if (b > 1e3) return (b / 1e3).toFixed(1) + " kB/s";
  return b.toFixed(0) + " B/s";
}
function meter(label, dbm, klass, extra) {
  const ticks = [-78, -84].map(t =>
    `<span class="tick" style="left:${pct(t)}%"></span>`).join("");
  const val = dbm == null ? "&mdash;" : dbm.toFixed ? dbm.toFixed(1) : dbm;
  return `<div class="meter">
    <span class="label">${esc(label)}</span>
    <span class="bar">${ticks}<span class="fill ${klass}" style="width:${pct(dbm)}%"></span></span>
    <span class="val ${klass}">${val} dBm <span class="faint">${extra || ""}</span></span>
  </div>`;
}

function render(d) {
  const gs = d.gs, drone = d.drone;
  const log = gs.log, health = gs.health;

  // --- banner ---
  const st = log && log.state ? log.state : {state: "UNKNOWN", channel: null};
  const stEl = $("state");
  stEl.className = "state " + st.state;
  stEl.textContent = st.state + (st.channel != null ? " ch" + st.channel : "");
  let lock = "";
  if (st.since_age_s != null) {
    const verb = {LOCKED: "locked", SWEEPING: "sweeping", FOLLOWING: "following"}[st.state] || "in state";
    lock = verb + " for " + fmtAge(st.since_age_s);
  }
  $("lockinfo").textContent = lock;
  let extra = [];
  if (gs.log_error) extra.push("GS log: " + gs.log_error);
  else if (log) extra.push("last GS event " + fmtAge(log.last_event_age_s) + " ago");
  if (health && health.lifecycle) extra.push("runtime: " + health.lifecycle);
  if (gs.health_error) extra.push("health: " + gs.health_error);
  $("bannerextra").textContent = extra.join("  ·  ");

  // --- signal both ways ---
  let sig = "";
  sig += `<div class="dim" style="margin-bottom:2px">GS hears drone <span class="faint">(radiotap on GS RX)</span></div>`;
  if (health && health.rssi && health.rssi.last != null) {
    const r = health.rssi;
    sig += meter("GS rx (last)", r.last, r.klass,
      `avg ${r.average} &middot; snr ${r.snr_last} dB`);
  } else {
    sig += `<div class="na">no GS RSSI ${gs.health_error ? "&mdash; " + esc(gs.health_error) : ""}</div>`;
  }
  sig += `<div class="dim" style="margin:8px 0 2px">Drone hears GS <span class="faint">(RX_ANT stream ${drone.stream ?? "?"})</span></div>`;
  if (drone.rx && Object.keys(drone.rx.chains).length) {
    for (const [idx, c] of Object.entries(drone.rx.chains)) {
      sig += meter(`drone chain ${idx}`, c.rssi_avg, c.klass,
        `${c.rssi_min}/${c.rssi_max} &middot; ${c.pkts} pkts`);
    }
    if (Object.keys(drone.rx.chains).length === 1)
      sig += `<div class="warn">one chain ABSENT &mdash; check pigtail / USB before blaming range</div>`;
    if (!drone.reachable)
      sig += `<div class="warn">drone unreachable &mdash; showing last good sample (${fmtAge(drone.age_s)} old)</div>`;
    else if (drone.age_s != null && drone.age_s > 10)
      sig += `<div class="warn">drone sample is ${fmtAge(drone.age_s)} old</div>`;
  } else {
    sig += `<div class="bad">drone: ${drone.error ? esc(drone.error) : "no RX_ANT data"}</div>`;
  }
  $("signal").innerHTML = sig;

  // --- channel & hop activity ---
  let ch = "";
  if (health) {
    const c = health.channel || {}, lr = health.last_retune || {};
    ch += `<div>GS channel</div><div>${c.number ?? "?"} (${c.frequency_mhz ?? "?"} MHz, ${esc(c.band ?? "?")}, ${esc(health.bandwidth ?? "?")})</div>`;
    if (lr.unix_ms) {
      const age = fmtAge(d.now_unix - lr.unix_ms / 1000);
      ch += `<div>last retune</div><div>ch${lr.requested_channel} ${lr.applied ? "applied" : '<span class="bad">NOT applied</span>'} &middot; ${age} ago &middot; ${lr.channel_sequence_writes} writes</div>`;
    }
  }
  if (drone.status && (drone.status.channel != null || drone.status.hop_state)) {
    ch += `<div>drone reports</div><div>${drone.status.channel != null ? "ch" + drone.status.channel : ""} ${esc(drone.status.hop_state ?? "")}</div>`;
  } else if (drone.rx && drone.rx.freq) {
    ch += `<div>drone rx freq</div><div>${drone.rx.freq} MHz</div>`;
  }
  $("channel").innerHTML = ch || '<div class="na">no channel data</div>';

  let ev = "";
  if (log && log.events.length) {
    for (const e of log.events) {
      let txt, cls = "dim";
      if (e.kind === "locked") { txt = "sweep locked ch" + e.channel; cls = "ok"; }
      else if (e.kind === "retune") { txt = "sweep retune ch" + e.channel; cls = "warn"; }
      else if (e.kind === "sweep_started") { txt = "sweep started [" + (e.channels || []).join(",") + "]" + (e.reason ? " " + e.reason : ""); cls = "bad"; }
      else if (e.kind === "following") { txt = "following move ch" + e.channel; cls = "warn"; }
      else if (e.kind === "announce") { txt = "drone announced hop -> ch" + e.channel; cls = "dim"; }
      else { txt = "recovery " + (e.rung || ""); cls = "faint"; }
      ev += `<div class="ev"><span class="t">${esc((e.ts_iso || "").slice(5, 19))}</span><span class="${cls}">${esc(txt)}</span></div>`;
    }
  } else {
    ev = `<div class="na">no agility events in log window</div>`;
  }
  $("events").innerHTML = ev;

  // --- per-stream rates ---
  let strm = "";
  if (health) {
    const rates = health.rates || {};
    strm += `<table><tr><th>stream</th><th>pkts/s</th><th>rate</th><th>fwd total</th><th>rssi</th></tr>`;
    for (const s of health.streams) {
      const key = "rx:" + s.port;
      const r = rates[key] || {};
      strm += `<tr><td>${esc(STREAM_NAMES[key] || key)}</td>
        <td>${r.pkts_per_s ?? "&mdash;"}</td>
        <td>${fmtBytes(r.bytes_per_s)}</td>
        <td class="dim">${(s.forwarded ?? 0).toLocaleString()}</td>
        <td class="dim">${s.rssi_last ?? "&mdash;"}</td></tr>`;
    }
    const rt = rates["tx"] || {};
    strm += `<tr><td>${STREAM_NAMES["tx"]}${health.tx.ports && health.tx.ports.length ? " port " + health.tx.ports.join(",") : ""}</td>
      <td>${rt.pkts_per_s ?? "&mdash;"}</td>
      <td>${fmtBytes(rt.bytes_per_s)}</td>
      <td class="dim">${(health.tx.submitted_frames ?? 0).toLocaleString()}</td>
      <td class="dim">&mdash;</td></tr>`;
    strm += `</table>`;
    if (health.tx.failed_submissions) strm += `<div class="bad">tx failed_submissions: ${health.tx.failed_submissions}</div>`;
  } else {
    strm = `<div class="na">health JSON unavailable${gs.health_error ? " &mdash; " + esc(gs.health_error) : ""}</div>`;
  }
  $("streams").innerHTML = strm;

  // --- ends panel ---
  let ends = "";
  if (health) {
    ends += `<div>GS runtime</div><div class="${health.lifecycle === "running" ? "ok" : "warn"}">${esc(health.lifecycle ?? "?")} &middot; snapshot ${fmtAge(health.age_s)} old</div>`;
    ends += `<div>GS rssi source</div><div class="dim">${esc(health.rssi.source ?? "?")} &middot; ${(health.rssi.valid_frames ?? 0).toLocaleString()} valid frames</div>`;
  } else {
    ends += `<div>GS runtime</div><div class="bad">${esc(gs.health_error || "unavailable")}</div>`;
  }
  if (drone.reachable) {
    ends += `<div>drone</div><div class="ok">reachable &middot; sample ${fmtAge(drone.age_s)} old</div>`;
  } else {
    ends += `<div>drone</div><div class="bad">unreachable${drone.error ? " &mdash; " + esc(drone.error) : ""}${drone.age_s != null ? ` (last good ${fmtAge(drone.age_s)} ago)` : ""}</div>`;
  }
  ends += `<div>drone target</div><div class="dim">${esc(drone.host ?? "&mdash;")} / ${esc(drone.container ?? "&mdash;")}</div>`;
  $("ends").innerHTML = ends;
}

let beatOn = false;
async function tick() {
  try {
    const resp = await fetch("/data.json", {cache: "no-store"});
    const d = await resp.json();
    render(d);
    $("fetchstate").textContent = "";
    $("fetchstate").className = "faint";
  } catch (e) {
    $("fetchstate").textContent = "fetch failed: " + e;
    $("fetchstate").className = "bad";
  }
  beatOn = !beatOn;
  $("beat").textContent = beatOn ? "●" : "○";
}
tick();
setInterval(tick, 1500);
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Live WFB link dashboard (GS + drone). Read-only.")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--bind", default="0.0.0.0", help="bind address (default all)")
    p.add_argument("--health-file", default=DEFAULT_HEALTH_FILE,
                   help="GS wfb-radio-runtime health JSON")
    p.add_argument("--gs-log", default=DEFAULT_GS_LOG,
                   help="GS dev-bridge supervision log")
    p.add_argument("--drone-host", default=DEFAULT_DRONE_HOST)
    p.add_argument("--container", default=DEFAULT_CONTAINER)
    p.add_argument("--drone-tail", type=int, default=DEFAULT_DRONE_TAIL)
    p.add_argument("--stream", type=int, default=DEFAULT_DRONE_STREAM,
                   help="RX_ANT stream id to read on the drone (default 2)")
    p.add_argument("--drone-interval", type=float, default=DEFAULT_DRONE_INTERVAL,
                   help="seconds between drone SSH polls")
    p.add_argument("--ssh-timeout", type=float, default=DEFAULT_SSH_TIMEOUT)
    p.add_argument("--no-drone", action="store_true",
                   help="skip drone SSH polling entirely")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    app = Dashboard(args)
    if app.drone:
        app.drone.start()
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(app))
    print(f"wfb-dash: serving on http://{args.bind}:{args.port}  "
          f"(health={args.health_file}, gs_log={args.gs_log}, "
          f"drone={'disabled' if args.no_drone else args.drone_host})",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.drone:
            app.drone.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
