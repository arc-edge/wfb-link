"""Parser unit tests for wfb-dash against fixture log lines.

Fixtures are verbatim captures (ANSI escapes included) from:
  * the GS supervision log /tmp/wfb-night/gs-logs/gs-agility.log
  * `ssh pi@... 'docker logs arc-wfb-link-1 --tail 120 2>&1'`
  * the wfb-radio-runtime health JSON

No network or live rig required:  python3 -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "wfb_dash", os.path.join(_HERE, "..", "wfb-dash.py"))
wfb_dash = importlib.util.module_from_spec(_SPEC)
sys.modules["wfb_dash"] = wfb_dash
_SPEC.loader.exec_module(wfb_dash)


# ---------------------------------------------------------------------------
# Fixtures (verbatim, ANSI-colored as they appear on disk / over ssh)
# ---------------------------------------------------------------------------

E = "\x1b"  # escape

GS_LOG_LOCKED = (
    f"{E}[2m2026-06-12T16:12:30.101645Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m sweep locked channel=165"
)
GS_LOG_RETUNE_149 = (
    f"{E}[2m2026-06-12T16:12:29.102628Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m sweep retune channel=149"
)
GS_LOG_RETUNE_165 = (
    f"{E}[2m2026-06-12T16:12:24.143174Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m sweep retune channel=165"
)
GS_LOG_SWEEP_STARTED = (
    f"{E}[2m2026-06-12T15:51:55.099706Z{E}[0m {E}[33m WARN{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m rendezvous sweep started "
    f"channels=[165,149] reason=beacon_silence"
)
GS_LOG_FOLLOWING = (
    f"{E}[2m2026-06-12T15:20:06.093115Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m following announced move channel=149"
)
GS_LOG_ANNOUNCE = (
    f"{E}[2m2026-06-12T16:46:47.270385Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m drone announced a channel move; "
    f"following on silence {E}[3mnext_channel{E}[0m{E}[2m={E}[0m165 "
    f"{E}[3mbeacons_until_move{E}[0m{E}[2m={E}[0m9"
)
GS_LOG_RETUNE_REQUESTED = (
    f"{E}[2m2026-06-12T16:46:49.271701Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m sweep retune requested channel=165; "
    f"awaiting backend confirmation"
)
GS_LOG_RETUNE_CONFIRM_149 = (
    f"{E}[2m2026-06-12T15:20:07.292264Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m sweep retune channel=149"
)
GS_LOG_RECOVERY = (
    f"{E}[2m2026-06-12T16:12:28.101645Z{E}[0m {E}[33m WARN{E}[0m "
    f"{E}[2mdev_bridge{E}[0m{E}[2m:{E}[0m recovery ladder rung=kick_rx "
    f'{E}[3mreason{E}[0m{E}[2m={E}[0m"beacon_silence" '
    f"{E}[3msweep_active{E}[0m{E}[2m={E}[0mtrue"
)
GS_LOG_NOISE = (
    f"{E}[2m2026-06-12T16:41:08.812079Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mzenoh::net::runtime{E}[0m{E}[2m:{E}[0m Using ZID: 1d61789d3925f02b"
)

# Drone container RX_ANT lines, tracing-wrapped (chain in low byte of ant id).
# Real shape: <ts_ms> RX_ANT <freq>:<mcs>:<bw> <ant_hex> <pkts>:<min>:<avg>:<max>:<snr...> stream_id=2
DRONE_RX_CH1 = (
    f"{E}[2m2026-06-12T16:42:15.971049Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_proc{E}[0m{E}[2m:{E}[0m 2305521\tRX_ANT\t5825:0:20\t1\t"
    f"15:-70:-69:-69:0:0:0 {E}[3mstream_id{E}[0m{E}[2m={E}[0m2"
)
DRONE_RX_CH0 = (
    f"{E}[2m2026-06-12T16:42:15.971071Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_proc{E}[0m{E}[2m:{E}[0m 2305521\tRX_ANT\t5825:0:20\t0\t"
    f"15:-64:-63:-63:0:0:0 {E}[3mstream_id{E}[0m{E}[2m={E}[0m2"
)
DRONE_RX_CH0_B = (
    f"{E}[2m2026-06-12T16:42:17.971098Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_proc{E}[0m{E}[2m:{E}[0m 2307521\tRX_ANT\t5825:0:20\t0\t"
    f"5:-68:-68:-68:0:0:0 {E}[3mstream_id{E}[0m{E}[2m={E}[0m2"
)
DRONE_RX_OTHER_STREAM = (
    f"{E}[2m2026-06-12T16:42:15.971080Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_proc{E}[0m{E}[2m:{E}[0m 2305521\tRX_ANT\t5825:0:20\t0\t"
    f"99:-10:-10:-10:0:0:0 {E}[3mstream_id{E}[0m{E}[2m={E}[0m4"
)
DRONE_PKT_LINE = (
    f"{E}[2m2026-06-12T16:42:15.971076Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_proc{E}[0m{E}[2m:{E}[0m 2305521\tPKT\t16:3628:0:1:15:15:0:0:0:1:208 "
    f"{E}[3mstream_id{E}[0m{E}[2m={E}[0m2"
)
# Raw wfb-ng output without the tracing wrapper / stream tag (format drift).
DRONE_RX_RAW_UNTAGGED = "2305521\tRX_ANT\t5745:0:20\t1\t8:-80:-79:-78:0:0:0"

DRONE_STATUS_LINE = (
    f"{E}[2m2026-06-12T16:42:20.000000Z{E}[0m {E}[32m INFO{E}[0m "
    f"{E}[2mwfb_link{E}[0m{E}[2m:{E}[0m local/link/wfb/status channel=149 "
    f"hop_state=settled"
)

HEALTH_PREV = {
    "lifecycle": "running",
    "result": "pass",
    "updated_at_unix_ms": 1781282528648,
    "channel": {"number": 165, "frequency_mhz": 5825, "band": "ghz5"},
    "bandwidth": "mhz20",
    "last_retune": {"requested_channel": 165, "applied": True,
                    "unix_ms": 1781280749162, "channel_sequence_writes": 18},
    "rx": {
        "rssi_valid_frames": 20716000,
        "signal": {
            "rssi_dbm": {"last": -52, "min": -110, "max": 0, "average": -35},
            "snr_db": {"last": 25, "average": 22},
            "state": "fresh", "quality_label": "excellent",
            "last_sample_unix_ms": 1781282528648,
            "metadata": {"rssi_source": "rtl8812_phy_status_best_path"},
        },
        "rx_forwards": [
            {
                "config": {"channel_id": {"link_id": 0, "radio_port": 0}},
                "forwarded_bytes": 8342000000,
                "counters": {"received": 20716000, "matched": 9028000,
                             "forwarded": 9028000, "send_failed": 0},
                "last_rx_unix_ms": 1781282528648,
                "signal": {"rssi_dbm": {"last": -52, "average": -22}},
            },
            {
                "config": {"channel_id": {"link_id": 0, "radio_port": 1}},
                "forwarded_bytes": 443200000,
                "counters": {"received": 20716000, "matched": 1285000,
                             "forwarded": 1285000, "send_failed": 0},
                "last_rx_unix_ms": 1781282528569,
                "signal": {"rssi_dbm": {"last": -54, "average": -21}},
            },
        ],
    },
    "tx": {
        "datagrams_received": 417700,
        "submitted_frames": 417700,
        "failed_submissions": 0,
        "dropped_datagrams": 0,
        "bytes_written": 120450000,
        "last_submit_unix_ms": 1781282528096,
        "wfb_channel_observations": [{"source_radio_port": 2}],
    },
}


def _health_cur():
    """HEALTH_PREV advanced by exactly 2.0 s with known counter deltas."""
    cur = json.loads(json.dumps(HEALTH_PREV))
    cur["updated_at_unix_ms"] += 2000
    cur["rx"]["rx_forwards"][0]["counters"]["forwarded"] += 2000   # 1000 pkts/s
    cur["rx"]["rx_forwards"][0]["forwarded_bytes"] += 1_000_000    # 500 kB/s
    cur["rx"]["rx_forwards"][1]["counters"]["forwarded"] += 300    # 150 pkts/s
    cur["rx"]["rx_forwards"][1]["forwarded_bytes"] += 60_000       # 30 kB/s
    cur["tx"]["submitted_frames"] += 100                           # 50 pkts/s
    cur["tx"]["bytes_written"] += 28_800                           # 14400 B/s
    return cur


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestStripAnsi(unittest.TestCase):
    def test_removes_color_codes(self):
        self.assertEqual(
            wfb_dash.strip_ansi(f"{E}[2mhello{E}[0m {E}[32mworld{E}[0m"),
            "hello world")

    def test_plain_text_untouched(self):
        self.assertEqual(wfb_dash.strip_ansi("sweep locked channel=165"),
                         "sweep locked channel=165")


class TestParseIsoTs(unittest.TestCase):
    def test_z_suffix_parses_utc(self):
        ts = wfb_dash.parse_iso_ts("2026-06-12T16:12:30.101645Z")
        self.assertAlmostEqual(ts, 1781280750.101645, places=3)


class TestParseGsEvents(unittest.TestCase):
    def test_all_event_kinds(self):
        text = "\n".join([
            GS_LOG_NOISE, GS_LOG_FOLLOWING, GS_LOG_SWEEP_STARTED,
            GS_LOG_RECOVERY, GS_LOG_RETUNE_165, GS_LOG_RETUNE_149,
            GS_LOG_LOCKED,
        ])
        events = wfb_dash.parse_gs_events(text)
        kinds = [e["kind"] for e in events]
        self.assertEqual(kinds, ["following", "sweep_started", "recovery",
                                 "retune", "retune", "locked"])

    def test_locked_event_fields(self):
        ev = wfb_dash.parse_gs_events(GS_LOG_LOCKED)[0]
        self.assertEqual(ev["kind"], "locked")
        self.assertEqual(ev["channel"], 165)
        self.assertEqual(ev["ts_iso"], "2026-06-12T16:12:30.101645Z")
        self.assertIsNotNone(ev["ts"])

    def test_sweep_started_channels_and_reason(self):
        ev = wfb_dash.parse_gs_events(GS_LOG_SWEEP_STARTED)[0]
        self.assertEqual(ev["kind"], "sweep_started")
        self.assertEqual(ev["channels"], [165, 149])
        self.assertEqual(ev["reason"], "beacon_silence")

    def test_following_channel(self):
        ev = wfb_dash.parse_gs_events(GS_LOG_FOLLOWING)[0]
        self.assertEqual(ev["kind"], "following")
        self.assertEqual(ev["channel"], 149)

    def test_recovery_rung(self):
        ev = wfb_dash.parse_gs_events(GS_LOG_RECOVERY)[0]
        self.assertEqual(ev["kind"], "recovery")
        self.assertEqual(ev["rung"], "kick_rx")

    def test_announce_next_channel(self):
        ev = wfb_dash.parse_gs_events(GS_LOG_ANNOUNCE)[0]
        self.assertEqual(ev["kind"], "announce")
        self.assertEqual(ev["channel"], 165)

    def test_retune_requested_is_not_a_retune_event(self):
        # "sweep retune requested channel=N; awaiting backend confirmation"
        # precedes the real confirm; counting both would double events.
        self.assertEqual(wfb_dash.parse_gs_events(GS_LOG_RETUNE_REQUESTED), [])

    def test_noise_lines_ignored(self):
        self.assertEqual(wfb_dash.parse_gs_events(GS_LOG_NOISE), [])


class TestDeriveLinkState(unittest.TestCase):
    def _events(self, *lines):
        return wfb_dash.parse_gs_events("\n".join(lines))

    def test_locked_latest(self):
        st = wfb_dash.derive_link_state(
            self._events(GS_LOG_SWEEP_STARTED, GS_LOG_RETUNE_149, GS_LOG_LOCKED))
        self.assertEqual(st["state"], "LOCKED")
        self.assertEqual(st["channel"], 165)
        self.assertAlmostEqual(
            st["since"], wfb_dash.parse_iso_ts("2026-06-12T16:12:30.101645Z"), places=3)

    def test_sweeping_latest_keeps_sweep_start_time(self):
        st = wfb_dash.derive_link_state(
            self._events(GS_LOG_LOCKED, GS_LOG_SWEEP_STARTED,
                         GS_LOG_RETUNE_165, GS_LOG_RETUNE_149))
        self.assertEqual(st["state"], "SWEEPING")
        self.assertEqual(st["channel"], 149)   # latest retune target
        # `since` pins to the start of the sweep run, not the latest retune
        self.assertAlmostEqual(
            st["since"], wfb_dash.parse_iso_ts("2026-06-12T15:51:55.099706Z"), places=3)

    def test_following_latest(self):
        st = wfb_dash.derive_link_state(self._events(GS_LOG_LOCKED, GS_LOG_FOLLOWING))
        self.assertEqual(st["state"], "FOLLOWING")
        self.assertEqual(st["channel"], 149)

    def test_follow_confirm_retune_stays_following(self):
        # Live sequence on a drone-announced hop:
        #   following announced move channel=149
        #   sweep retune channel=149          <- backend confirm, NOT a sweep
        st = wfb_dash.derive_link_state(
            self._events(GS_LOG_LOCKED, GS_LOG_ANNOUNCE,
                         GS_LOG_FOLLOWING, GS_LOG_RETUNE_CONFIRM_149))
        self.assertEqual(st["state"], "FOLLOWING")
        self.assertEqual(st["channel"], 149)
        self.assertAlmostEqual(
            st["since"], wfb_dash.parse_iso_ts("2026-06-12T15:20:06.093115Z"), places=3)

    def test_announce_does_not_change_state(self):
        st = wfb_dash.derive_link_state(self._events(GS_LOG_LOCKED, GS_LOG_ANNOUNCE))
        self.assertEqual(st["state"], "LOCKED")

    def test_recovery_does_not_change_state(self):
        st = wfb_dash.derive_link_state(self._events(GS_LOG_LOCKED, GS_LOG_RECOVERY))
        self.assertEqual(st["state"], "LOCKED")

    def test_relock_same_channel_keeps_original_since(self):
        st = wfb_dash.derive_link_state(self._events(GS_LOG_LOCKED, GS_LOG_LOCKED))
        self.assertAlmostEqual(
            st["since"], wfb_dash.parse_iso_ts("2026-06-12T16:12:30.101645Z"), places=3)

    def test_empty_is_unknown(self):
        st = wfb_dash.derive_link_state([])
        self.assertEqual(st, {"state": "UNKNOWN", "channel": None, "since": None})


class TestParseRxAnt(unittest.TestCase):
    def test_two_chains_stream_filtered(self):
        text = "\n".join([DRONE_RX_CH1, DRONE_RX_CH0, DRONE_PKT_LINE,
                          DRONE_RX_OTHER_STREAM, DRONE_RX_CH0_B])
        out = wfb_dash.parse_rx_ant(text, stream=2)
        self.assertEqual(sorted(out["chains"]), [0, 1])
        self.assertEqual(out["freq"], 5825)
        self.assertIsNone(out["note"])
        c0 = out["chains"][0]
        self.assertEqual(c0["lines"], 2)
        self.assertEqual(c0["pkts"], 20)
        # packet-weighted avg: (15*-63 + 5*-68) / 20 = -64.25 -> -64.2/-64.3
        self.assertAlmostEqual(c0["rssi_avg"], -64.2, places=1)
        self.assertEqual(c0["rssi_min"], -68)
        self.assertEqual(c0["rssi_max"], -63)
        self.assertEqual(c0["last_avg"], -68)
        c1 = out["chains"][1]
        self.assertEqual(c1["pkts"], 15)
        self.assertEqual(c1["rssi_avg"], -69.0)

    def test_other_stream_excluded(self):
        out = wfb_dash.parse_rx_ant(DRONE_RX_OTHER_STREAM, stream=2)
        self.assertEqual(out["chains"], {})

    def test_untagged_fallback_with_note(self):
        out = wfb_dash.parse_rx_ant(DRONE_RX_RAW_UNTAGGED, stream=2)
        self.assertEqual(sorted(out["chains"]), [1])
        self.assertEqual(out["freq"], 5745)
        self.assertIn("no stream_id tags", out["note"])

    def test_untagged_ignored_when_tagged_present(self):
        text = "\n".join([DRONE_RX_CH0, DRONE_RX_RAW_UNTAGGED])
        out = wfb_dash.parse_rx_ant(text, stream=2)
        self.assertEqual(sorted(out["chains"]), [0])
        self.assertIsNone(out["note"])

    def test_chain_is_low_byte_of_antenna_id(self):
        line = DRONE_RX_RAW_UNTAGGED.replace("\t1\t", "\t101\t")  # card 1, chain 1
        out = wfb_dash.parse_rx_ant(line, stream=None)
        self.assertEqual(sorted(out["chains"]), [0x01])

    def test_empty_capture(self):
        out = wfb_dash.parse_rx_ant("", stream=2)
        self.assertEqual(out, {"chains": {}, "freq": None, "note": None})


class TestParseDroneStatus(unittest.TestCase):
    def test_status_line_parsed(self):
        st = wfb_dash.parse_drone_status(DRONE_STATUS_LINE)
        self.assertEqual(st, {"channel": 149, "hop_state": "settled"})

    def test_stat_lines_do_not_leak_channels(self):
        text = "\n".join([DRONE_RX_CH0, DRONE_RX_CH1, DRONE_PKT_LINE])
        st = wfb_dash.parse_drone_status(text)
        self.assertEqual(st, {"channel": None, "hop_state": None})

    def test_empty(self):
        self.assertEqual(wfb_dash.parse_drone_status(""),
                         {"channel": None, "hop_state": None})


class TestRssiClass(unittest.TestCase):
    """Boundary alignment with wfb-walkout: PASS >= -78, WARN [-84,-78), FAIL < -84."""

    def test_boundaries(self):
        self.assertEqual(wfb_dash.rssi_class(-52), "ok")
        self.assertEqual(wfb_dash.rssi_class(-78), "ok")
        self.assertEqual(wfb_dash.rssi_class(-78.1), "warn")
        self.assertEqual(wfb_dash.rssi_class(-84), "warn")
        self.assertEqual(wfb_dash.rssi_class(-84.1), "bad")
        self.assertEqual(wfb_dash.rssi_class(-95), "bad")
        self.assertEqual(wfb_dash.rssi_class(None), "na")


class TestSummarizeHealth(unittest.TestCase):
    def test_summary_shape(self):
        s = wfb_dash.summarize_health(HEALTH_PREV)
        self.assertEqual(s["lifecycle"], "running")
        self.assertEqual(s["channel"]["number"], 165)
        self.assertEqual(s["last_retune"]["requested_channel"], 165)
        self.assertEqual(s["rssi"]["last"], -52)
        self.assertEqual(s["rssi"]["source"], "rtl8812_phy_status_best_path")
        self.assertEqual([st["port"] for st in s["streams"]], [0, 1])
        self.assertEqual(s["streams"][0]["forwarded"], 9028000)
        self.assertEqual(s["tx"]["ports"], [2])
        self.assertEqual(s["tx"]["submitted_frames"], 417700)

    def test_empty_health_does_not_crash(self):
        s = wfb_dash.summarize_health({})
        self.assertIsNone(s["lifecycle"])
        self.assertEqual(s["streams"], [])


class TestComputeRates(unittest.TestCase):
    def test_rates_from_two_snapshots(self):
        prev = wfb_dash.summarize_health(HEALTH_PREV)
        cur = wfb_dash.summarize_health(_health_cur())
        rates = wfb_dash.compute_rates(prev, cur)
        self.assertEqual(rates["rx:0"], {"pkts_per_s": 1000.0, "bytes_per_s": 500000.0})
        self.assertEqual(rates["rx:1"], {"pkts_per_s": 150.0, "bytes_per_s": 30000.0})
        self.assertEqual(rates["tx"], {"pkts_per_s": 50.0, "bytes_per_s": 14400.0})

    def test_no_prev_gives_none(self):
        cur = wfb_dash.summarize_health(HEALTH_PREV)
        rates = wfb_dash.compute_rates(None, cur)
        self.assertEqual(rates["rx:0"], {"pkts_per_s": None, "bytes_per_s": None})
        self.assertEqual(rates["tx"], {"pkts_per_s": None, "bytes_per_s": None})

    def test_counter_reset_skipped(self):
        prev = wfb_dash.summarize_health(HEALTH_PREV)
        reset = json.loads(json.dumps(HEALTH_PREV))
        reset["updated_at_unix_ms"] += 2000
        reset["rx"]["rx_forwards"][0]["counters"]["forwarded"] = 5   # restarted
        reset["rx"]["rx_forwards"][0]["forwarded_bytes"] = 500
        cur = wfb_dash.summarize_health(reset)
        rates = wfb_dash.compute_rates(prev, cur)
        self.assertEqual(rates["rx:0"], {"pkts_per_s": None, "bytes_per_s": None})

    def test_too_close_snapshots_give_none(self):
        prev = wfb_dash.summarize_health(HEALTH_PREV)
        near = json.loads(json.dumps(HEALTH_PREV))
        near["updated_at_unix_ms"] += 50   # < 200 ms apart
        cur = wfb_dash.summarize_health(near)
        rates = wfb_dash.compute_rates(prev, cur)
        self.assertEqual(rates["rx:0"], {"pkts_per_s": None, "bytes_per_s": None})


class TestReadTail(unittest.TestCase):
    def test_small_file_read_whole(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("line1\nline2\n")
            path = f.name
        try:
            self.assertEqual(wfb_dash.read_tail(path, max_bytes=1024), "line1\nline2\n")
        finally:
            os.unlink(path)

    def test_large_file_drops_partial_first_line(self):
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("AAAA-partial\n" + "\n".join(f"line{i}" for i in range(100)) + "\n")
            path = f.name
        try:
            out = wfb_dash.read_tail(path, max_bytes=200)
            self.assertNotIn("partial", out)
            self.assertTrue(out.startswith("line"))
            self.assertIn("line99", out)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
