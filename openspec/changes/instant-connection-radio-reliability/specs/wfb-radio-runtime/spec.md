## ADDED Requirements

### Requirement: RX liveness watchdog re-kicks a silent receiver

The production runtime SHALL track the timestamp of the last received RX frame
and, when no RX frame has been observed for a configurable silence window
(default 5000 ms) while the runtime lifecycle is Ready, SHALL re-submit the RX
startup kick transmission. Re-kicks SHALL be rate-limited (minimum 5 s apart)
and counted in the runtime health snapshot.

#### Scenario: RX wedge recovers without restart

- **WHEN** the runtime is Ready and no RX frames arrive for longer than the silence window while a paired transmitter is active
- **THEN** the runtime SHALL re-send the RX kick frame and RX reception SHALL be able to resume without restarting the runtime process

#### Scenario: Kick activity is observable

- **WHEN** the watchdog issues a re-kick
- **THEN** the health snapshot SHALL include an incremented re-kick counter and the time of the last kick

### Requirement: Init assets resolve from a stable application directory

The runtime SHALL resolve firmware and init-table assets from, in order: the
`ARC_WFB_ASSET_DIR` environment variable, the per-user application support
directory, and finally the legacy `/tmp` locations. When assets are found only
in `/tmp`, the runtime SHALL copy them into the application directory.

#### Scenario: Survives macOS reboot

- **WHEN** macOS purges `/tmp` and the runtime starts with assets present in the application support directory
- **THEN** radio initialization SHALL succeed without re-staging assets

### Requirement: No shipped production profile self-terminates

Production radio-run configuration profiles shipped in `configs/` SHALL NOT set
a finite `duration_ms` that stops the radio during normal operation.

#### Scenario: Long-running session

- **WHEN** a consumer starts the radio with a shipped production profile
- **THEN** the radio SHALL continue running until explicitly stopped
