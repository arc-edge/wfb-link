## ADDED Requirements

### Requirement: Consumer-driven recovery API

The link backend SHALL expose `kick_rx()` — enqueue an RX kick transmission —
and `restart()` — stop and restart the radio runtime and supervised helpers
within the same process. Both SHALL be safe to call while the backend is in any
lifecycle state; `restart()` SHALL reuse the existing teardown path and SHALL
return the backend to Ready on success.

#### Scenario: Ladder rung 1 — cheap kick

- **WHEN** the consumer observes link silence and calls `kick_rx()`
- **THEN** the backend SHALL submit an RX kick without disturbing helpers or lifecycle

#### Scenario: Ladder rung 3 — full restart without process exit

- **WHEN** the consumer calls `restart()` on a Failed or wedged backend
- **THEN** the backend SHALL stop helpers and the radio runtime, start them again, and report Ready on success — without requiring the consumer process to exit

### Requirement: TX data frames radiate on macOS by default

The macOS TX path SHALL transmit WFB data frames in a form that radiates over
the air with stock receiver compatibility (management-frame shim), enabled by
default, with no environment-variable opt-in required.

#### Scenario: Control uplink radiates

- **WHEN** the consumer sends a control datagram over an uplink stream on macOS
- **THEN** a stock svpcom `wfb_rx` on the peer SHALL receive and decode it

### Requirement: TX helpers start only after the radio is ready

Supervised TX helpers SHALL NOT be spawned before the radio runtime reports
ready; helper startup SHALL be staged on radio readiness.

#### Scenario: First launch is deterministic

- **WHEN** the backend starts on a cold machine
- **THEN** no TX helper SHALL run before the radio runtime is ready, and first-launch startup SHALL NOT fail with BackendExitedBeforeReady due to early helper exit
