Build the entire **Midframe sub-assembly off-chassis on the bench** before mating it to the CNC body.

### 1. Stick 6× EVA Cushions onto the Midframe (Zero Adhesive on PCB)
1. Cut 6 pads of **1 mm single-sided black EVA foam (`foam_eva_1mm`)** (`65 mm` total):
   - 3× rear tilted flexure pads (Center-Mid `12×4.5`, Upper-Right `4×4.5`, Upper-Left `9×5.5 mm`)
   - 3× L-cheek edge clamps (Right lower `2.4×4.2`, Right upper `2.4×4.5`, Left edge `3×10 mm`)
2. Stick the **adhesive side onto `midframe_pcabs_v13` only** — the soft dry foam face will compress `25%` (`1.0 → 0.75 mm`) against verified bare-FR4 zones on the Motherboard so the assembly stays 100% tool-less and reworkable.

### 2. Solder & Insulate GH-2P Pigtails (On Open Bench)
1. Slide `2 mm` heat-shrink tubing (`40 mm` total, 4× `10 mm` sleeves) over the leads before soldering.
2. **Supercapacitor (`supercap_5v5_2f5`):** Solder one `cable_gh2p_pigtail` observing strict polarity (**Pin 1 `+` Red → `+` lead**, **Pin 2 `−` Black → `−` striped lead**). Shrink tubing completely over both joints.
3. **Speaker (`speaker_8r_1w`):** Solder the second `cable_gh2p_pigtail` to the speaker leads (unpolarized) and shrink tubing over both joints.

### 3. Populate All Modules into the Midframe Bays
1. Seat `sen66_sensor` into the lower-center bay (port face pointing rearward toward the backplate).
2. Seat `supercap_5v5_2f5` into the lower-left cradle and `speaker_8r_1w` into the upper-left acoustic pocket.
3. Seat `pcba_usbc_v11` into the lower-right USB-C pocket and `pcba_buttons_v11` into the top switch cradle.
4. *(Optional)* Seat `als_qwiic_veml7700` into its upper-right pocket.
5. Pre-plug the module-side ends of the harnesses into `SEN66`, `USBC U_J2`, `BTNS B_J1`, and *(optional)* `ALS QWIIC` so only the Motherboard-side plugs remain free.
