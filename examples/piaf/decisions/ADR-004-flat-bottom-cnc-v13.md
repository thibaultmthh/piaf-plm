---
id: ADR-004
title: Flat-Bottom 3-Setup CNC Aluminum Enclosure (Zero Undercuts)
date: 2026-12-07
status: accepted
parts: [enclosure_body_cnc_v13, foot_silicone_26x20, fast_m25x6_din965]
---

## Context
Bottom silicone foot pockets and engraved bottom text required a 4th CNC setup, increasing machining cost without improving visual quality.

## Decision
Make the CNC aluminum body (`body_cnc`) **100% flat on the bottom** (`8.0 mm` solid 6061-T6 floor, `~184 g`), eliminating the 4th setup:
- Silicone feet (`26×20×1.5 mm`) stick directly onto the flat bottom.
- `"PIAF V13"` engraving is kept only on the 3D-printed variant (`body_print`).
- Backplate uses 4× `M2.5×6` DIN 965 90° countersunk screws into `5.5 mm` blind holes.
