## 1. Merge the hardware-verified fixes

- [ ] 1.1 Branch `arc/instant-connection` from consumer pin `0636479`
- [ ] 1.2 Merge `origin/fix/wfb-management-tx-shim` (56c1d5a); resolve favoring the always-on mgmt shim
- [ ] 1.3 Merge `origin/fix/stage-managed-tx-after-radio-ready` (c53b711)
- [ ] 1.4 `cargo build` + full `cargo test` green after merges
- [ ] 1.5 Document the action-frame carrier (`ARC_WFB_TX_CARRIER`) as superseded

## 2. RX liveness watchdog

- [ ] 2.1 Track `last_rx_at` in the production bridge loop
- [ ] 2.2 Re-send the RX startup kick when silence > `rx_silence_rekick_ms` (default 5000) and lifecycle is Ready; min 5 s between kicks
- [ ] 2.3 Expose `rx_rekick_count` + `last_rekick_at` in the health snapshot
- [ ] 2.4 Unit tests for the watchdog trigger/rate-limit logic

## 3. Recovery API

- [ ] 3.1 `kick_rx()` on the link backend (enqueue kick TX)
- [ ] 3.2 `restart()` on the link backend (stop → start runtime + helpers, reuse teardown)
- [ ] 3.3 Unit tests (mock backend) for both

## 4. Stable asset paths

- [ ] 4.1 Asset resolution: `ARC_WFB_ASSET_DIR` → app-support dir → `/tmp` legacy
- [ ] 4.2 Copy-through from `/tmp` to app dir when only legacy assets exist
- [ ] 4.3 Unit tests for resolution order

## 5. Config audit

- [ ] 5.1 Remove/neutralize finite `duration_ms` from shipped production profiles
- [ ] 5.2 Note in config headers: duration is for bench runs only

## 6. Validation

- [ ] 6.1 Full `cargo test` green
- [ ] 6.2 `openspec validate instant-connection-radio-reliability`
- [ ] 6.3 (hardware-gated) bench: wedge RX, observe auto re-kick recovery
