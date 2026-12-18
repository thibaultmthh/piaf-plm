---
id: ADR-001
title: Switch MCU to ESP32-S3-WROOM-1U with External U.FL FPC Antenna
date: 2026-12-04
status: accepted
parts: [pcba_motherboard_v11, antenna_fpc_24g, backplate_pcabs_v13]
---

## Context
The Piaf V13 enclosure is machined from solid 6061-T6 aluminum (`enclosure_body_cnc_v13`), which acts as a Faraday cage for an onboard PCB trace antenna (`WROOM-1`).

## Decision
Use **`ESP32-S3-WROOM-1U-N8R2`** (`LCSC C3013944`) with a U.FL coaxial connector routed to an adhesive **2.4 GHz FPC antenna** mounted inside the RF-transparent **PC/ABS rear backplate**.

## Consequences & Invariants
- Solid ground planes beneath `U3` on `piaf_motherboard` are **intentional and required** (no antenna keepout needed).
- `BOM_PROTO.md` previously mentioned `WROOM-1-N8R2` — superseded by this ADR.
