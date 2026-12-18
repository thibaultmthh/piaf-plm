---
id: ADR-002
title: VBUS_SENSE Divider R1 Must Be 2.2k (C25879), Never 3.3k
date: 2026-12-05
status: accepted
parts: [pcba_motherboard_v11]
---

## Context
`R1` and `R2` (`3.3k`) divide `5V` VBUS to `ESP32-S3 GPIO6` (`VBUS_SENSE`, `VIH_min = 2.475 V`, abs max `3.6 V`) to trigger a `< 1 ms` power-loss interrupt for graceful supercap shutdown.

## Decision
Lock **`R1 = 2.2k` (`C25879`)** paired with `R2 = 3.3k` (`C25890`):
- At `4.75 V` minimum USB voltage: `2.85 V` (`+375 mV` margin above `VIH_min`).
- At `5.50 V` worst-case USB voltage: `3.33 V` (safely below `3.6 V` abs max).

A `3.3k / 3.3k` divider drops to `2.375 V` at `4.75 V`, causing false power-loss interrupts.

## Automated Enforcement
Enforced as an executable `kicad_bom_value` invariant on `parts/pcba_motherboard_v11/part.json`.
