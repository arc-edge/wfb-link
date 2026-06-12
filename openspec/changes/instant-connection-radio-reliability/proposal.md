## Why

Weeks of recurring field failures between the drone (Linux wfb-ng TX) and the
macOS ground station trace to four defects in this repo (evidence:
arc-uas `docs/wfb-instant-connection-design.md`, 2026-06-09 deep-dive):

1. Two hardware-verified fixes live on unmerged branches and are absent from the
   consumer pin (`rev 0636479`): `56c1d5a` (macOS RTL8812AU data frames are
   accepted by USB but do not radiate — mgmt-frame shim) and `c53b711` (TX
   helpers spawn before the radio is ready — first-launch race).
2. The RX DMA startup kick is applied exactly once; a mid-session RX wedge leaves
   the radio deaf while lifecycle stays `Ready` (timeouts are not errors).
3. The consumer has no recovery API: no way to re-kick RX or restart the backend
   without tearing down the process.
4. Radio init assets (firmware, init tables) load from `/tmp`, which macOS purges
   — first run after a Mac reboot fails with `BackendExitedBeforeReady`.

## What Changes

- Merge `fix/wfb-management-tx-shim` and `fix/stage-managed-tx-after-radio-ready`
  into one blessed branch (`arc/instant-connection`) so the consumer pin carries
  both hardware-verified fixes. The opt-in action-frame carrier
  (`ARC_WFB_TX_CARRIER=action`) is superseded by the always-on mgmt shim.
- **RX liveness watchdog** inside `wfb-radio-runtime`: when zero RX frames are
  observed for a configurable window while lifecycle is `Ready`, re-send the RX
  startup kick (bounded retries, counted in health).
- **Recovery API** on the link backend: `kick_rx()` and `restart()` so the
  consumer (dev-bridge) can climb a recovery ladder without process restart.
- **Stable asset path**: resolve firmware/init tables from an app-owned directory
  (falling back to `/tmp` for compat), so a Mac reboot doesn't break first launch.
- Config audit: no shipped production profile may carry a finite `duration_ms`
  that self-terminates the radio.

## Capabilities

### Modified Capabilities
- `wfb-radio-runtime`: RX liveness watchdog + re-kick; asset-path resolution.
- `radio-runtime-library`: backend recovery API (`kick_rx`, `restart`).

## Impact

- `crates/wfb-radio-runtime/src/lib.rs` (watchdog, kick refactor, asset paths)
- `crates/wfb-link/src/lib.rs` (recovery API surface, staged TX from merge)
- `crates/radio-core/src/rtl8812au.rs` + `crates/wfb-bridge` (mgmt shim, from merge)
- `configs/*.toml` (duration audit)
- Consumer: arc-uas dev-bridge re-pins to this branch.
