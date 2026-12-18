# Piaf hardware example

This snapshot pairs V11 electronics with V13 mechanics. It is for design review and local evaluation under the [example terms](LICENSE). The PLM software license does not apply to the hardware or its Python generators.

## Open in KiCad 10

Open [piaf_motherboard.kicad_pro](pcb/piaf_motherboard/piaf_motherboard.kicad_pro) to browse the five schematic sheets and routed layout. The [USB-C](pcb/piaf_usbc/) and [button](pcb/piaf_buttons/) projects are separate. The [panel](pcb/piaf_panel/) combines the three boards and has no separate schematic. Symbols are embedded in the schematics. Custom footprints live in the project libraries.

These layouts were regenerated from the schematic. The motherboard and panel now use the [2.2 kΩ R1](decisions/ADR-002-r1-vbus-sense-2k2.md) specified by the example BOM. They differ from the historical prototype. The external light sensor uses a straight-through Qwiic cable at J10. The [unused ALS design](decisions/ADR-003-exclude-als-from-panel.md) has a suspected mirrored footprint and is excluded.

## Reproduce the layouts

Run these commands from a disposable copy of this directory with KiCad closed. The generators overwrite local files. The tested environment used macOS, KiCad 10.0.8 with its bundled Python and standard footprint libraries, and Python 3. The included signature footprint is already generated.

```sh
py=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
python3 pcb/generate_kicad_sch.py
mb=pcb/piaf_motherboard/piaf_motherboard
kicad-cli sch export netlist --format kicadsexpr -o "$mb.net" "$mb.kicad_sch"
"$py" pcb/generate_daughterboards.py
"$py" pcb/build_motherboard_pcb.py
"$py" pcb/build_jlc_panel.py
```

The panel generator stops at the layout. Generated board BOMs are local outputs. The PLM demo reads a separate snapshot in [electronics](electronics/) and uses its own viewer meshes in [parts](parts/). Regeneration does not refresh these snapshots.

## Inspect the enclosure

Open the [assembly STEP](cad/exports/V13/piaf_V13_full_assembly.step) or browse [individual parts](cad/exports/V13/). To regenerate the assembly and print plate on macOS, run these commands from the same disposable copy.

```sh
fc=/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd
"$fc" cad/build_piaf_cad.py
"$fc" cad/export_print_plate.py
```

The generator uses Arial Bold for lettering. Set PIAF_FONT to an available TrueType font if necessary. The preview uses a simplified SEN66 envelope and omits optional detailed board STEP imports. The manufacturer's original sensor file is excluded.

## Before interpreting the checks

This prototype is unsuitable for fabrication. The mechanical check reports eight clearance alerts and the diffuser foam seal has a tolerance warning. KiCad electrical and layout checks do not verify mechanical fit, assembly orientation or thermal behavior. See the [PLM checks](../../README.md#prototype-limits).
