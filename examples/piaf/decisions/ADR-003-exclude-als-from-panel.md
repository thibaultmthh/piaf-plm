---
id: ADR-003
title: Exclude piaf_als from V11 JLCPCB Panel and Use Off-the-Shelf Qwiic VEML7700
date: 2026-12-05
status: accepted
parts: [als_qwiic_veml7700, cable_sh4p_10cm_1to1, pcba_motherboard_v11]
---

## Context
The custom footprint `Vishay_VEML7700_TT_Compact.kicad_mod` in `pcb/piaf_als` has pads numbered clockwise in Top View (`1=BL, 2=TL, 3=TR, 4=BR`), which is Y-mirrored vs. Vishay Doc 84286 CCW Top View. Rotating 180° reverse-biases `VDD`/`GND`.

## Decision
Exclude `piaf_als` from the V11 3-design JLCPCB panel. For V11/V13 prototypes, plug an off-the-shelf **Qwiic / STEMMA QT VEML7700** module into motherboard `J10` via a **1-to-1 straight-through** `SH1.0 4P` cable.

## Consequences & Invariants
- Never use a reversed (`1→4`) JST-SH cable on `J10` — it shorts `GND → SCL` and `+3.3V → SDA`.
- Do not fabricate `pcb/piaf_als` until the footprint is verified against Vishay Doc 84286.
