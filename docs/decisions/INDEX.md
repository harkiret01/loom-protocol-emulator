# Decision index

| id | title | status |
|---|---|---|
| [D-001](D-001-spread-placement.md) | Spread placement (PL_TARGET_DENSITY_PCT 60 -> 35) | accepted |
| [D-002](D-002-post-grt-repair.md) | Design repair and resizer timing after global routing; 400 um wire limit | accepted |
| [D-003](D-003-registered-fetch.md) | Registered instruction fetch | reverted |
| [D-004](D-004-input-synchronizer.md) | Two-flop synchronizer on every input pad | accepted |
| [D-005](D-005-remove-synthesis-buffers.md) | Remove synthesis buffers before design repair | accepted |
| [D-006](D-006-timing-driven-placement.md) | Timing-driven global placement | accepted |
| [D-007](D-007-readable-instance-names.md) | Readable instance names and start/end points in diagnostics | accepted |
| [D-008](D-008-keep-registered-fetch.md) | Keep the registered fetch until the next run | refuted |
| [D-009](D-009-model-hw-reset-and-diagnostics-exit.md) | Model hw_reset() for mid-run resets; GDS diagnostics step cannot fail the job | refuted |
| [D-010](D-010-spi-mode0-five-clocks-per-bit.md) | SPI mode 0 program: 5 clocks per bit (12 MHz SCK) so MISO is read after the synchronizer | accepted |
| [D-011](D-011-model-spec-config-reset-values.md) | Model and spec state the configuration reset values the RTL has | proposed |
| [D-012](D-012-keep-gds-diagnostics-exit-0.md) | Keep the GDS diagnostics step from failing the job | proposed |
