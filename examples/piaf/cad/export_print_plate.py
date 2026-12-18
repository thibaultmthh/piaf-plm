#!/usr/bin/env python3
"""
Exports a single ready-to-slice 3D-print build plate STL containing all Piaf V13
printable mechanical parts laid flat on Z = 0 in their optimal print orientation:
  - Body (upright on flat bottom Z=0)
  - Backplate (flat inner face down, outer countersinks up)
  - Internal Midframe (flat rear plane down)
  - 3x Button Caps (flange down, top up)
  - LED Diffuser bar (flange down)
  - SEN66 Silicone Gasket template (flat)
"""
import os
import math
import FreeCAD as App
import Part

REV = "V13"
BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "exports", REV)
doc = App.openDocument(os.path.join(OUT, f"piaf_{REV}_assembly.FCStd"))


def get_shp(name):
    for o in doc.Objects:
        if o.Name == name:
            return o.Shape.copy()
    raise KeyError(name)


def place_on_bed(shp, tx, ty):
    bb = shp.BoundBox
    shp.translate(App.Vector(tx - bb.XMin, ty - bb.YMin, -bb.ZMin))
    return shp


# 1. Body upright (3D-print version with foot pockets & bottom REV text, flat bottom Z=0 on bed)
body_print_shp = Part.Shape()
body_print_shp.read(os.path.join(OUT, f"piaf_{REV}_body_print.step"))
body = place_on_bed(body_print_shp, 0.0, 0.0)

# 2. Backplate flat (inner flat face DOWN on Z=0, outer engraved/countersink face UP)
back = get_shp("_02_Backplate_PCABS_RF")
back.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), -90.0)
back = place_on_bed(back, 0.0, 52.5)

# 3. Internal Midframe flat (rear flat plane Y_rear DOWN on Z=0)
mf = get_shp("_07_Internal_Midframe_PCABS")
mf.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 90.0)
mf = place_on_bed(mf, 0.0, 136.5)

# 4. 3x Button Caps (flange DOWN on Z=0, top UP)
btns = []
for i, bname in enumerate([
    "_04_Button_VIEW_Silver",
    "_05_Button_LIGHT_Silver",
    "_06_Button_ACTION_Orange",
]):
    btns.append(place_on_bed(get_shp(bname), 132.0, i * 20.0))

# 5. Diffuser bar (undo 14.04 deg tilt, lay flange flat on Z=0, align along Y)
tilt_deg = math.degrees(math.atan2(20.0, 80.0))
diff = get_shp("_03_LED_Diffuser_PMMA")
diff.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), +tilt_deg)
diff.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 90.0)
diff.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 90.0)
diff = place_on_bed(diff, 132.0, 65.0)

# 6. SEN66 Silicone Gasket (laid flat on Z=0, rotated 90 deg around Z)
gask = get_shp("_08_SEN66_Gasket_Silicone")
gask.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 90.0)
gask.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 90.0)
gask = place_on_bed(gask, 145.0, 65.0)

parts = [
    ("Body", body),
    ("Backplate", back),
    ("Midframe", mf),
    ("Btn_VIEW", btns[0]),
    ("Btn_LIGHT", btns[1]),
    ("Btn_ACTION", btns[2]),
    ("Diffuser", diff),
    ("SEN66Gasket", gask),
]

print(f"{REV} Single Build-Plate Layout (all parts flush at Z=0.00):")
for name, p in parts:
    b = p.BoundBox
    print(f"  {name:11s}: X[{b.XMin:5.1f},{b.XMax:5.1f}] Y[{b.YMin:5.1f},{b.YMax:5.1f}] Z[{b.ZMin:4.2f},{b.ZMax:4.1f}]")

plate = Part.makeCompound([p for _, p in parts])
pb = plate.BoundBox
print(f"\nTOTAL PLATE FOOTPRINT: {pb.XLength:.1f} x {pb.YLength:.1f} x {pb.ZLength:.1f} mm")

out_stl = os.path.join(OUT, f"piaf_{REV}_print_plate.stl")
plate.exportStl(out_stl, 0.05)
print(f"Exported: {out_stl} ({os.path.getsize(out_stl) // 1024} KB)")
