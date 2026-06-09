## Context

The arc-uas ground station pins this repo at `rev 0636479`
(`mhamann/macos-wfb-radio-reliability`). Field evidence (2026-05-18 range walk,
arc-uas deep-dive 2026-06-09) shows the recurring failures cluster in this repo's
TX radiate path, RX wedge behavior, and unrecoverable error handling. Two
hardware-verified fixes exist but sit on unmerged branches.

## Goals / Non-Goals

**Goals:**
- One blessed branch containing both hardware-verified fixes.
- The radio recovers from an RX wedge without process restart.
- The consumer can drive recovery (kick/restart) through the public API.
- Init assets survive a Mac reboot.

**Non-Goals:**
- RF calibration parity for ch 161/165 (EFUSE xtal, IQK, captured-tail port) —
  separate RF workstream; hardware-gated.
- Helper (`wfb_tx`/`wfb_rx`) auto-respawn policy — the consumer's reconciler owns
  restart policy for now via `restart()`.
- Linux backend work.

## Decisions

### D1: Merge, don't re-implement
`56c1d5a` and `c53b711` are hardware-verified. Merge them into
`arc/instant-connection` (based on the consumer pin) and resolve conflicts in
favor of the always-on mgmt shim. The action-frame carrier (`8a544e0`) stays in
the tree but is documented as superseded; removing it is a follow-up.

### D2: Watchdog lives inside the runtime loop
The RX kick is a TX-path operation only the runtime can perform safely. The
bridge loop already tracks per-iteration RX results; add `last_rx_at` and, when
`now - last_rx_at > rx_silence_rekick_ms` (default 5000) with lifecycle Ready,
re-submit the startup kick frame (min 5 s between kicks, counter in health JSON).
*Alternative:* consumer-driven kick only. Rejected as the sole mechanism — the
wedge is invisible to consumers that lack traffic expectations; the runtime knows
RX went silent.

### D3: Recovery API = explicit, synchronous-ish, conservative
`LinkBackend::kick_rx()` (enqueue a kick; cheap, safe anytime) and
`LinkBackend::restart()` (full stop → start of the radio runtime + helpers,
reusing existing teardown). No partial-restart variants yet — the ladder's
middle rungs can come later; restart() is the reliable big hammer.

### D4: Asset path resolution order
`$ARC_WFB_ASSET_DIR` → `~/Library/Application Support/arc-wfb/` → `/tmp`
(legacy). A one-time copy-through: when assets are found in `/tmp` but not the
app dir, copy them in so the next reboot survives.

## Risks / Trade-offs

- [Risk] Merge conflicts between the two fix branches and the reliability branch
  → resolve favoring mgmt shim; full `cargo test` + the repo's frame-format unit
  tests must stay green.
- [Risk] Re-kick during legitimate RF silence (drone off) wastes airtime →
  bounded to one kick / 5 s; kick frames are single null-data frames (negligible).
- [Risk] restart() races in-flight helper I/O → reuse existing stop path which
  already joins helpers; document not-thread-safe, consumer serializes.

## Migration Plan

1. Land this change on `arc/instant-connection`; push branch (no PR yet).
2. arc-uas re-pins `wfb-link` to the new rev.
3. Field-validate (arc-uas POV doc Experiments 0–2); then merge to `main` and tag.
