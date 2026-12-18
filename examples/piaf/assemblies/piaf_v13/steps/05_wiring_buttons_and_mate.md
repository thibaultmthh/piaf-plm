### 1. Mandatory 1-to-1 Continuity Check (Before Plugging Into Motherboard)
All inter-board harnesses in Piaf are **1-to-1 straight-through** — **never** use generic reversed Pixhawk cables. Verify every cable with a multimeter in continuity mode before plugging it in:

| Harness | Connector Pair | Pinout | Failure Mode if Reversed |
| :--- | :--- | :--- | :--- |
| **USB-C** (`cable_gh6p_usbc`) | `MB J1 ↔ USBC U_J2` | `1,6=+5V, 2,5=GND, 3=D+, 4=D-` | No smoke, but silently swaps `D+/D-` (USB dead) |
| **SEN66** (`cable_gh6p_sen66_50mm`) | `MB J8 ↔ SEN66` | `1=VDD, 2=GND, 3=SDA, 4=SCL, 5=SEL, 6=NC` | Silently swaps I²C `SDA/SCL` |
| **Buttons** (`cable_sh4p_10cm_1to1`) | `MB J9 ↔ BTNS B_J1` | `1=GND, 2=VIEW, 3=LIGHT, 4=ACTION` | Breaks `VIEW` & `LIGHT` buttons |
| **ALS Qwiic** (`cable_sh4p_10cm_1to1`) | `MB J10 ↔ ALS` | `1=GND, 2=+3.3V, 3=SDA, 4=SCL` | **Shorts `GND→SCL` & `+3.3V→SDA`!** |

### 2. Drop the 3 CNC Button Caps (Held Until Midframe Seats)
1. With the CNC body resting face-down / tilted slightly upward, drop the 3 CNC button caps into the top holes from the inside:
   - Left (`X = -2`): **VIEW** (`button_cap_silver_cnc_v13`, silver)
   - Center (`X = +15`): **LIGHT** (`button_cap_silver_cnc_v13`, silver)
   - Right (`X = +34`): **ACTION** (`button_cap_orange_cnc_v13`, orange)
2. *Tip:* Place a light strip of painter's tape across the outside of the 3 button caps temporarily so they cannot slip out while mating the Midframe.

### 3. Connect All Harnesses & U.FL Coax, Then Seat Midframe
1. Plug the Motherboard-side harnesses into `pcba_motherboard_v11`:
   - `J1` (USB-C GH-6P), `J8` (SEN66 GH-6P), `J2` (Supercap GH-2P), `J7` (Speaker GH-2P), `J9` (Buttons SH-4P), and *(optional)* `J10` (ALS SH-4P).
2. Snap the `antenna_fpc_24g` **U.FL micro-coax** straight down onto `ESP32-S3-WROOM-1U (U3)` until it clicks — leave the adhesive FPC tail free for Step 6.
3. Tuck excess cable slack cleanly into the cavity (do not pinch over the `J6` FPC or EVA flexure pads) and slide the populated **Midframe** straight into the CNC body:
   - Engage the Motherboard bottom edge into the Midframe's **2× Z-cradle tongues** (`X = [-14..-7]` & `[+7..+14]`).
   - Confirm the 6× EVA cushions contact bare FR-4 cleanly and all 3 button switches click crisply against the CNC button caps.

### 4. Open-Chassis Smoke Test & Firmware Gate *(Before Closing Backplate)*
1. Connect USB-C power (`5 V`) and flash firmware with the **mandatory `SK6812MINI-E ≤ 35%` brightness cap** enabled (`≤ 2 W` max).
2. Verify before closing the enclosure:
   - USB enumeration works (`J1 ↔ U_J2` polarity OK)
   - E-Ink performs a clean full refresh (`J6` FPC seated)
   - SEN66 responds on I²C (`0x6B`)
   - All 3 buttons (`VIEW`, `LIGHT`, `ACTION`) register cleanly and speaker chirps
3. Unplug USB-C and let the supercap discharge gracefully before Step 6.
