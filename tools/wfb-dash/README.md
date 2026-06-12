# wfb-dash — live metrics dashboard for the WFB link

Single-file, stdlib-only web dashboard that shows **both ends** of the
ARC WFB link at once: GS lock state, signal in both directions with
go/no-go coloring, channel + hop activity, and per-stream packet rates.

```
tools/wfb-dash/
  wfb-dash.py    the whole app (HTTP server + collectors + inline page)
  tests/         stdlib unittest suite against fixture log lines
```

Everything is **read-only**: it reads two local files and runs
`docker logs` on the drone over SSH. It never reconfigures the link.

## Run

```sh
cd tools/wfb-dash
python3 wfb-dash.py --port 8090
# open http://localhost:8090
```

The page auto-refreshes every 1.5 s (`fetch /data.json`). No pip deps,
no frameworks; inline CSS/JS only.

Useful flags (defaults in parentheses):

| Flag | Purpose |
|---|---|
| `--port` (8090) / `--bind` (0.0.0.0) | HTTP listen address |
| `--health-file` (`/tmp/arc-dev-bridge-wfb-health.json`) | GS runtime health JSON |
| `--gs-log` (`/tmp/wfb-night/gs-logs/gs-agility.log`) | GS supervision log |
| `--drone-host` (`pi@100.121.145.106`) / `--container` (`arc-wfb-link-1`) | drone SSH target |
| `--stream` (2) | RX_ANT stream id read on the drone (2 = control = drone-hears-GS) |
| `--drone-interval` (3) / `--ssh-timeout` (15) / `--drone-tail` (120) | drone poll cadence |
| `--no-drone` | GS-only mode, skip SSH polling entirely |

## Panels

1. **Link state banner** — `LOCKED ch165` / `SWEEPING` / `FOLLOWING chN`
   plus time-in-state. Derived from the GS supervision log: the latest of
   `sweep locked channel=N`, `sweep retune channel=N`,
   `rendezvous sweep started channels=[..]`,
   `following announced move channel=N`. Retunes inside one sweep run keep
   the sweep's start time, so "sweeping for 4m" means 4 minutes of hunting,
   not 4 seconds since the last retune. A retune seen while FOLLOWING is
   the backend confirmation of the announced move (the live sequence is
   `following announced move channel=N` then `sweep retune channel=N`) and
   keeps the FOLLOWING state instead of flipping to SWEEPING.
2. **Signal — both ways**
   - *GS hears drone*: radiotap RSSI from the health JSON
     (`rx.signal.rssi_dbm`, source `rtl8812_phy_status_best_path`).
   - *Drone hears GS*: per-chain RSSI from `RX_ANT ... stream_id=2` lines
     in the drone container logs (chain = low byte of the antenna id).
   Bar meters span −100…−30 dBm with ticks and coloring at the
   **wfb-walkout thresholds**: go ≥ −78 dBm, warn ≥ −84, no-go < −84.
   One chain missing? Suspect a pigtail / USB flap before blaming range.
3. **Channel & hop activity** — live channel/frequency/bandwidth and
   `last_retune` from the health JSON, plus a newest-first feed of the
   last agility events (locks, retunes, sweep starts, hop announcements,
   follows, recovery ladder rungs).
4. **Per-stream packet rates** — pkts/s and bytes/s per RX forward
   (port 0 video, port 1 telemetry, …) and the TX control stream,
   computed from counter deltas between successive health-JSON writes
   (`updated_at_unix_ms`). Counter resets (runtime restart) are detected
   and skipped rather than shown as huge negative rates.

## Data sources & failure behavior

| Source | Read | Degrades to |
|---|---|---|
| `/tmp/arc-dev-bridge-wfb-health.json` | re-read per page poll, staleness from `updated_at_unix_ms` | "health JSON unavailable" panel note |
| `/tmp/wfb-night/gs-logs/gs-agility.log` | tail-seek (last 512 KiB) per poll — multi-GB logs stay cheap; ANSI stripped | banner `UNKNOWN` + error note |
| `ssh pi@… 'docker logs arc-wfb-link-1 --tail 120 2>&1'` | background thread every ~3 s, `BatchMode=yes`, `ConnectTimeout=5` | "drone: unreachable" + **last good sample kept** with an age stamp |

The drone poller never blocks page loads: HTTP requests only read its
cache. A flapping tailnet shows as an amber "showing last good sample
(Xs old)" warning instead of a broken page.

## Tests

```sh
cd tools/wfb-dash
python3 -m unittest discover -s tests -v
```

37 tests, no network or live rig required: ANSI stripping, GS event
parsing (verbatim ANSI-colored fixtures), link-state derivation
(lock/sweep/follow/announce/recovery transitions, follow-confirm
retunes, and `since` pinning), RX_ANT
parsing (stream filtering, packet-weighted chain aggregation, raw
untagged fallback, antenna-id low-byte chain mapping), drone status
lines, walkout-aligned RSSI boundaries, health summarization, rate
computation (including counter-reset and too-close snapshots), and
tail-seek reads.

## Extension points

- **More GS events**: add a regex + branch in `parse_gs_events()` and a
  `kind` case in the page's event feed renderer. `derive_link_state()`
  only needs touching if the new event changes lock state.
- **Drone-side status lines**: `parse_drone_status()` already looks for
  `channel=N` / `hop_state=X` on non-stat lines (the
  `local/link/wfb/status`-equivalent). Today's containers emit only
  `wfb_proc` stat lines, so it usually reports nothing — when wfb-link
  starts logging hop state, it will appear in the channel panel
  automatically.
- **History / sparklines**: `Dashboard.snapshot()` is a pure dict; keep a
  ring buffer of snapshots server-side and add a `/history.json`
  endpoint, or accumulate client-side in JS (the page state is already
  re-rendered from JSON every tick).
- **Different rig**: every host/path is a flag; point `--health-file` /
  `--gs-log` / `--drone-host` at another GS or drone. Multi-drone would
  mean one `DronePoller` per host and a chain table per drone.
- **Thresholds**: `PASS_RSSI` / `FAIL_RSSI` constants at the top of
  `wfb-dash.py`; keep them in lockstep with `tools/wfb-walkout` in the
  arc-uas repo.
