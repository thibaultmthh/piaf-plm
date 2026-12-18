### 1. Depanel the V11 Motherboard Carefully
1. Cut all 13× mouse-bite tabs on the JLCPCB V11 panel gently with **flush cutters** — **never snap by hand** near the top LED rail (`SK6812MINI-E` lead tips sit `0.20 mm` from `y = 0`).
2. Inspect the top FR-4 edge and confirm no lifted pads or cracked LEDs.

### 2. Insulate `B.Cu` with Kapton Film + Apply 4× Light Border Tabs
1. Apply two overlapping strips of **50 mm Kapton tape (`0.05 mm`)** flat across `B.Cu` of `pcba_motherboard_v11`, **strictly below the top LED cutout rail** (`96 × 54 mm` zone).
2. Cut **4× small `10 × 4 mm` corner border tabs** of **3M 300LSE (`0.13 mm`)** (total `40 mm`) and stick them **on top of the Kapton film** near the 4 corners of the E-Ink footprint (total stackup `0.05 + 0.13 = 0.18 mm ≤ 0.27 mm` gap).
   > **Glass Safety:** **Never** apply full-area adhesive to the `0.93 mm` E-Ink glass. Small corner border tabs prevent XY slipping inside the uniform CNC cavity (`±0.5 mm` window margin) while remaining cleanly reworkable with a drop of IPA + dental floss.

### 3. Center E-Ink, Tack Motherboard & Latch `J6` E-Ink FPC
1. Peek through the front CNC window and center the E-Ink active area evenly (`±0.5 mm` margin all around).
2. Peel the liners on the 4× corner tabs, lower `pcba_motherboard_v11` straight down behind the E-Ink so the 20× LEDs align squarely behind the PMMA diffuser, and press gently at the 4 corners to tack.
3. Open the ZIF actuator on `J6` (`AFC01-S24FCA-00`, bottom contact), fold the 24-pin E-Ink FPC gently around the `-X` edge, slide it **straight and fully seated** into `J6`, and close the latch firmly.
   > **Note:** `J6` is intentionally wired `24 → 1` (`conn_pin = 25 - fpc_pin`) to match the 180° left-edge fold — do not force or twist the ribbon.
