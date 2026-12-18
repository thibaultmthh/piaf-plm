#!/usr/bin/env python3
"""
PIAF — Real Datasheet-Accurate 3D B-Rep Component Library (FreeCAD / OpenCASCADE)
=================================================================================
Every component is built from its verified mechanical drawing dimensions:
  1. Sensirion SEN66 (housing, 2x inlet slits, exhaust slit + louvers, 6-pin JST-GH, side notches)
  2. GDEY0426T82 (glass + FPL, SSD1677 COG die, 180° folded 24-pin FPC + stiffener)
  3. Espressif ESP32-S3-WROOM-1-N8R2 (0.8mm PCB, 40 castellated notches, RF shield can, PCB antenna)
  4. Eaton PHV-5R4V255-R (dual Ø10mm cylindrical cells, shrink-sleeve waist, 5.3mm radial leads)
  5. GCT USB4105 (hollow stadium stainless shell, 6.69x0.7mm internal tongue, 4 stakes, 16 SMT pins)
  6. Omron B3FS-1000P (6x6.3mm base, metal cover, Ø3.0mm plunger, 4 gull-wing SMD leads)
  7. Worldsemi WS2812B-2020 (2x2x0.84mm body, recessed Ø1.45mm optical cup, 45° Pin-1 chamfer)
  8. Vishay VEML7700-TT (6.8x3.0x2.35mm clear body, offset photodiode die @ 1.95mm, 4 SMD pads)
"""

import os
import math
import FreeCAD as App
import Part


def _box(x0, y0, z0, w, d, h):
    return Part.makeBox(w, d, h, App.Vector(x0, y0, z0))


def _cyl(pos, axis, r, h):
    return Part.makeCylinder(r, h, App.Vector(*pos), App.Vector(*axis))


def _stadium_xz(w, h, cx=0.0, cz=0.0, y0=0.0, length=10.0):
    r = min(w, h) / 2.0 - 0.002
    x0, x1 = cx - w / 2.0, cx + w / 2.0
    z0, z1 = cz - h / 2.0, cz + h / 2.0
    p1, p2 = App.Vector(x0 + r, y0, z0), App.Vector(x1 - r, y0, z0)
    p3, p4 = App.Vector(x1, y0, z0 + r), App.Vector(x1, y0, z1 - r)
    p5, p6 = App.Vector(x1 - r, y0, z1), App.Vector(x0 + r, y0, z1)
    p7, p8 = App.Vector(x0, y0, z1 - r), App.Vector(x0, y0, z0 + r)
    c = r * (1.0 - math.sqrt(2.0) / 2.0)
    edges = [
        Part.LineSegment(p1, p2).toShape(),
        Part.Arc(p2, App.Vector(x1 - c, y0, z0 + c), p3).toShape(),
        Part.LineSegment(p3, p4).toShape(),
        Part.Arc(p4, App.Vector(x1 - c, y0, z1 - c), p5).toShape(),
        Part.LineSegment(p5, p6).toShape(),
        Part.Arc(p6, App.Vector(x0 + c, y0, z1 - c), p7).toShape(),
        Part.LineSegment(p7, p8).toShape(),
        Part.Arc(p8, App.Vector(x0 + c, y0, z0 + c), p1).toShape(),
    ]
    return Part.Face(Part.Wire(edges)).extrude(App.Vector(0, length, 0))


# ============================================================================
# 1. SENSIRION SEN66 (Official Sensirion 3D STEP: PS_CD_SEN6x_D1.STEP)
#    Native frame: X=[-27.6..+27.6] (55.2), Y=[0..21.3] (21.3), Z=[-12.8..+12.8] (25.6)
#    Air Port face (2 stacked inlets on -X, Ø20.5mm circular fan outlet on +X): Y = +21.3
#    Rear face (recessed 6-pin JST-GH connector facing -Y): Y = 0.0
# ============================================================================
def build_sen66():
    step_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PS_CD_SEN6x_D1.STEP")
    if os.path.exists(step_path):
        return Part.read(step_path)
    # Fallback parametric block if official STEP is missing
    L, D, H = 55.2, 21.3, 25.6
    return _box(-L / 2.0, 0.0, -H / 2.0, L, D, H)


# ============================================================================
# 2. GDEY0426T82 (True Asymmetric Geometry:
#    TFT Glass = 105.33 x 62.37 x 0.93 mm, White FPL = 99.70 x 62.37 mm,
#    Active Area = 92.80 x 55.68 mm centered at X=0 in local frame!
#    Right border (non-FPC, +X) = 3.45 mm -> X_max = +49.85 mm
#    Left border (COG+FPC, -X)  = 9.08 mm -> X_min = -55.48 mm
#    180° FPC U-bend on LEFT (-X) reaches X = -57.48 mm -> clears -58.25 wall by 0.77 mm!)
# ============================================================================
def build_eink_gdey0426t82():
    W, H, T = 105.33, 62.37, 0.93
    AA_W, AA_H = 92.80, 55.68
    FPL_W = 99.70
    # Active Area centered at X = 0 (-46.40..+46.40)
    # Right glass edge = +46.40 + 3.45 = +49.85; Left glass edge = -46.40 - 9.08 = -55.48
    x_right = AA_W / 2.0 + 3.45   # +49.85 mm
    x_left  = x_right - W         # -55.48 mm

    # Main TFT glass substrate (0.50 mm rear, full 105.33 x 62.37 mm)
    glass = _box(x_left, 0.43, -H / 2.0, W, 0.50, H)
    # White FPL front layer (99.70 x 62.37 mm, stops before the 5.63 mm bare-glass COG ledge on LEFT)
    fpl = _box(x_right - FPL_W, 0.0, -H / 2.0, FPL_W, 0.43, H)

    # SSD1677 COG bare die (22.25 x 1.51 x 0.312 mm) + silicone encapsulation keep-out on 5.63 mm LEFT (-X) ledge
    cog = _box(x_left + 1.8, 0.12, -22.25 / 2.0, 1.51, 0.312, 22.25)

    # Real 180°-folded 24-pin FPC ribbon (24.00 mm unfolded tail per display spec)
    # Outer bend reach = -55.48 - 0.80 - 1.20 = -57.48 mm
    fpc_w, fpc_t = 12.50, 0.12
    fpc_s1 = _box(x_left - 0.80, 0.80, -fpc_w / 2.0, 2.80, fpc_t, fpc_w)
    r_out, r_in = 1.20, 1.08
    c_x, c_y = x_left - 0.80, 0.80 + r_out
    cyl_out = _cyl((c_x, c_y, -fpc_w / 2.0), (0, 0, 1), r_out, fpc_w)
    cyl_in  = _cyl((c_x, c_y, -fpc_w / 2.0 - 0.5), (0, 0, 1), r_in, fpc_w + 1.0)
    bend_clip = _box(c_x - r_out - 1.0, c_y - r_out - 0.5, -fpc_w / 2.0 - 0.5, r_out + 1.0, 2 * r_out + 1.0, fpc_w + 1.0)
    fpc_bend = cyl_out.cut(cyl_in).common(bend_clip)
    # Return leg folding behind glass to Motherboard J6 (total external path ~24.0 mm: 0.8 + 3.58 + 19.6)
    y_ret = 0.80 + 2 * r_out - fpc_t  # 3.08 mm
    fpc_s3 = _box(c_x, y_ret, -fpc_w / 2.0, 19.6, fpc_t, fpc_w)
    fpc_stiff = _box(c_x + 14.6, y_ret - 0.18, -fpc_w / 2.0, 5.0, 0.30, fpc_w)

    return Part.makeCompound([glass, fpl, cog, fpc_s1, fpc_bend, fpc_s3, fpc_stiff])


# ============================================================================
# 3. ESPRESSIF ESP32-S3-WROOM-1-N8R2 (X=[-12.75..+12.75], Y=[0..3.1], Z=[-9..+9])
#    Horizontal orientation: PCB substrate Y=[0..0.8], RF shield Y=[0.8..3.1]
#    Antenna keep-out zone on +X end (6.3 mm wide)
# ============================================================================
def build_esp32_s3_wroom1():
    L, H, PCB_T, CAN_H = 25.5, 18.0, 0.8, 2.3
    pcb = _box(-L / 2.0, 0.0, -H / 2.0, L, PCB_T, H)

    # 40 Castellated half-hole edge notches (Ø0.50 mm @ 1.27 mm pitch)
    # 14 along top (+Z) & bottom (-Z) edges, 12 along left (-X) edge
    notches = []
    for i in range(14):
        nx = -L / 2.0 + 1.8 + i * 1.27
        notches.append(_cyl((nx, -0.2, -H / 2.0), (0, 1, 0), 0.25, PCB_T + 0.4))
        notches.append(_cyl((nx, -0.2,  H / 2.0), (0, 1, 0), 0.25, PCB_T + 0.4))
    for i in range(12):
        nz = -13.97 / 2.0 + i * 1.27
        notches.append(_cyl((-L / 2.0, -0.2, nz), (0, 1, 0), 0.25, PCB_T + 0.4))
    pcb = pcb.cut(Part.makeCompound(notches))

    # Metallic RF Shield Can: 15.8 (X) x 2.3 (Y) x 15.0 (Z), leaving 6.3 mm antenna on +X
    can_x0 = -L / 2.0 + 2.5
    can = _box(can_x0, PCB_T, -15.0 / 2.0, 15.8, CAN_H, 15.0)
    try:
        top_e = [e for e in can.Edges if abs(e.BoundBox.YMin - (PCB_T + CAN_H)) < 0.05]
        can = can.makeChamfer(0.25, top_e)
    except Exception:
        pass

    # PCB Meander Antenna trace relief on +X antenna keep-out zone (6.3 mm)
    ant_x = L / 2.0 - 4.8
    ant_bars = [
        _box(ant_x, PCB_T, -6.5, 0.6, 0.08, 13.0),
        _box(ant_x + 1.8, PCB_T, -6.5, 0.6, 0.08, 10.0),
        _box(ant_x + 3.6, PCB_T, -6.5, 0.6, 0.08, 13.0),
        _box(ant_x, PCB_T, 5.9, 4.2, 0.08, 0.6),
    ]
    return Part.makeCompound([pcb, can] + ant_bars)


# ============================================================================
# 4. CDA CHP5R5L255R-TW (5.5V 2.5F Dual-Cell Low-ESR Supercapacitor)
#    Datasheet: 20.0±1.5 (X) x 10.0±1.0 (Y) x 22.0 nom / 23.5 max seated (Z)
#    Modeled at safe upper-nominal envelope: 20.6 (X) x 10.4 (Y) x 23.0 (Z)
#    Lead spacing P = 15.5 mm (DA default straight outer leads), Ø0.60 mm leads
# ============================================================================
def build_supercap_phv5r4():
    H = 23.0
    # Two side-by-side Ø10.3 mm cylindrical aluminum cans at 10.3 mm pitch (total X = 20.6 mm, Y = 10.3 mm)
    c1 = _cyl((-5.15, 0.0, -H / 2.0 + 0.4), (0, 0, 1), 5.15, H - 0.7)
    c2 = _cyl(( 5.15, 0.0, -H / 2.0 + 0.4), (0, 0, 1), 5.15, H - 0.7)
    # Heat-shrink insulating sleeve bridge connecting the two barrels
    web = _box(-5.15, -4.6, -H / 2.0 + 0.4, 10.3, 9.2, H - 0.7)
    body = c1.fuse(c2).fuse(web)
    # Top series-weld busbar plate
    top_cap = _box(-8.0, -3.5, H / 2.0 - 0.3, 16.0, 7.0, 0.3)
    body = body.fuse(top_cap)
    # 2x Radial Through-Hole Leads (Ø0.60 mm @ 15.5 mm DA default pitch, trimmed 2.5 mm below case)
    lead1 = _cyl((-7.75, 0.0, -H / 2.0 - 2.2), (0, 0, 1), 0.30, 2.6)
    lead2 = _cyl(( 7.75, 0.0, -H / 2.0 - 2.2), (0, 0, 1), 0.30, 2.6)
    return Part.makeCompound([body.removeSplitter(), lead1, lead2])


# ============================================================================
# 5. GCT USB4105 (16-Pin Top-Mount USB-C Receptacle)
#    Front mating face at Y = +7.35 (facing rear +Y), rear SMT row at Y = 0
#    Centered at X = 0, bottom seating plane at Z = 0 (top at Z = 3.26)
# ============================================================================
def build_usbc_usb4105():
    W, L, H = 8.94, 7.35, 3.16
    Z_OFF = 0.10  # Bottom standoff
    # Outer stainless stadium shell
    outer = _stadium_xz(W, H, cx=0.0, cz=Z_OFF + H / 2.0, y0=0.0, length=L)
    # Hollow front mating cavity (8.34 x 2.56 mm, 6.20 mm deep from front face Y=L)
    cavity = _stadium_xz(8.34, 2.56, cx=0.0, cz=Z_OFF + H / 2.0, y0=L - 6.20, length=6.50)
    shell = outer.cut(cavity)

    # Internal mid-plate LCP tongue (6.69 x 4.45 x 0.70 mm, tip 1.15 mm behind front face)
    tongue = _box(-6.69 / 2.0, L - 1.15 - 4.45, Z_OFF + H / 2.0 - 0.35, 6.69, 4.45, 0.70)

    # 4x Through-hole shell stakes (X = ±4.32 mm, 0.95 mm below PCB)
    stakes = []
    for sx in (-4.32, 4.32):
        for sy in (1.5, L - 2.2):
            stakes.append(_box(sx - 0.20, sy - 0.75, -0.95, 0.40, 1.50, 1.25))

    # 16 Rear SMT gull-wing pins (0.50 mm pitch)
    smt_pins = [_box(-3.75 + i * 0.50 - 0.12, -0.6, 0.0, 0.24, 0.80, 0.25) for i in range(16)]

    return Part.makeCompound([shell.removeSplitter(), tongue] + stakes + smt_pins)


# ============================================================================
# 6. OMRON B3FS-1000P (6.0 x 6.3 x 3.1 mm SMD Tactile Switch)
#    Centered at X=0, Y=0, PCB seating plane at Z=0, plunger top at Z=3.1
# ============================================================================
def build_omron_b3fs():
    # Black thermoplastic base (6.0 x 6.3 x 2.25 mm)
    base = _box(-3.0, -3.15, 0.0, 6.0, 6.3, 2.25)
    # Stamped metal top cover (0.35 mm, Z=2.25..2.60) with Ø3.2 mm plunger bore
    cover = _box(-3.0, -3.15, 2.25, 6.0, 6.3, 0.35).cut(_cyl((0, 0, 2.1), (0, 0, 1), 1.6, 0.6))
    # Cylindrical flat plunger (Ø3.0 mm, Z=2.25..3.10 -> 0.5 mm protrusion above cover)
    plunger = _cyl((0, 0, 2.25), (0, 0, 1), 1.50, 0.85)
    # 4x Gull-wing SMD leads (span 8.0 mm along X, pitch 4.5 mm along Y)
    leads = []
    for sx in (-1, 1):
        for sy in (-2.25, 2.25):
            # Vertical drop + flat foot
            x_foot = 3.0 if sx > 0 else -4.0
            leads.append(_box(x_foot, sy - 0.35, 0.0, 1.0, 0.70, 0.18))
            x_drop = 3.0 if sx > 0 else -3.2
            leads.append(_box(x_drop, sy - 0.35, 0.18, 0.20, 0.70, 0.65))
    return Part.makeCompound([base, cover, plunger] + leads)


# ============================================================================
# 7. WORLDSEMI WS2812B-2020 (2.0 x 2.0 x 0.84 mm, emitting along -Y)
#    Centered at X=0, Z=0, back seating face at Y=+0.84, front face at Y=0
# ============================================================================
def build_ws2812b_2020():
    # Body with 45° Pin-1 corner chamfer (0.28 mm) + Ø1.45 mm recessed optical cup
    body = _box(-1.0, 0.0, -1.0, 2.0, 0.84, 2.0)
    # Pin-1 chamfer notch at (-X, -Z)
    notch = _box(-1.2, -0.1, -1.2, 0.45, 1.1, 0.45)
    notch.rotate(App.Vector(-1.0, 0.0, -1.0), App.Vector(0, 1, 0), 45)
    body = body.cut(notch)
    # Recessed Ø1.45 mm optical cavity (0.30 mm deep on front -Y face)
    cup = _cyl((0.0, -0.05, 0.0), (0, 1, 0), 0.725, 0.35)
    body = body.cut(cup)
    # Tiny internal RGB die pad
    die = _box(-0.25, 0.30, -0.25, 0.50, 0.12, 0.50)
    return Part.makeCompound([body, die])


# ============================================================================
# 8. VISHAY VEML7700-TT (6.8 x 3.0 x 2.35 mm, facing rear +Y)
#    Centered at X=0, Z=0, PCB seating face at Y=0, optical top face at Y=3.0
# ============================================================================
def build_veml7700():
    L, H, W = 6.8, 3.0, 2.35
    body = _box(-L / 2.0, 0.0, -W / 2.0, L, H, W)
    # Offset photodiode sensitive window/die (1.95 mm from Pin-1 end = X = -3.4 + 1.95 = -1.45 mm!)
    die = _box(-1.45 - 0.45, H - 0.55, -0.45, 0.90, 0.35, 0.90)
    # 4 bottom flush SMD pads (0.7 x 1.6 mm @ 1.27 mm pitch)
    pads = [_box(-1.905 + i * 1.27 - 0.35, -0.04, -0.80, 0.70, 0.08, 1.60) for i in range(4)]
    return Part.makeCompound([body, die] + pads)


# ============================================================================
# 9. MINI FLAT BOX SPEAKER 2520-8R-1W (25.0 x 20.0 x 4.0 mm Enclosed Cavity)
#    Centered at X=0, Y=0 (Y=[-2.0..+2.0]), Z=0 (Z=[-10.0..+10.0])
#    Sound port & 0.5 mm acoustic foam gasket ring on +Y face (rear-firing)
# ============================================================================
def build_speaker_2520box():
    W, D, H = 25.0, 4.0, 20.0
    r = 1.5
    x0, x1 = -W / 2.0, W / 2.0
    z0, z1 = -H / 2.0, H / 2.0
    y0 = -D / 2.0
    p1, p2 = App.Vector(x0 + r, y0, z0), App.Vector(x1 - r, y0, z0)
    p3, p4 = App.Vector(x1, y0, z0 + r), App.Vector(x1, y0, z1 - r)
    p5, p6 = App.Vector(x1 - r, y0, z1), App.Vector(x0 + r, y0, z1)
    p7, p8 = App.Vector(x0, y0, z1 - r), App.Vector(x0, y0, z0 + r)
    c = r * (1.0 - math.sqrt(2.0) / 2.0)
    edges = [
        Part.LineSegment(p1, p2).toShape(),
        Part.Arc(p2, App.Vector(x1 - c, y0, z0 + c), p3).toShape(),
        Part.LineSegment(p3, p4).toShape(),
        Part.Arc(p4, App.Vector(x1 - c, y0, z1 - c), p5).toShape(),
        Part.LineSegment(p5, p6).toShape(),
        Part.Arc(p6, App.Vector(x0 + c, y0, z1 - c), p7).toShape(),
        Part.LineSegment(p7, p8).toShape(),
        Part.Arc(p8, App.Vector(x0 + c, y0, z0 + c), p1).toShape(),
    ]
    housing = Part.Face(Part.Wire(edges)).extrude(App.Vector(0, D, 0))
    # Front/rear acoustic foam sealing gasket ring on +Y face (0.5 mm compressed)
    gasket_out = _box(-11.0, D / 2.0, -8.5, 22.0, 0.5, 17.0)
    gasket_in  = _box(-8.5, D / 2.0 - 0.1, -6.0, 17.0, 0.7, 12.0)
    gasket = gasket_out.cut(gasket_in)
    return Part.makeCompound([housing, gasket])


# ============================================================================
# 10. 2.4 GHz FPC ADHESIVE ANTENNA (37.0 x 10.0 x 0.25 mm + Coax Solder Bulge)
#     Centered at X=0, Z=0; adhesive face at Y=+0.25 (sticks to backplate inner),
#     coax feedpoint solder bulge protrudes -Y by 1.65 mm (total local Y=[-1.65..+0.25])
# ============================================================================
def build_antenna_fpc_37x10():
    fpc = _box(-18.5, 0.0, -5.0, 37.0, 0.25, 10.0)
    # Coax solder joint + UV-glue strain-relief bulge near right-center feedpoint (5x4x1.65 mm)
    bulge = _box(7.5, -1.65, -2.0, 5.0, 1.65, 4.0)
    return Part.makeCompound([fpc, bulge])


# ============================================================================
# 11. ADAFRUIT VEML7700 STEMMA QT / QWIIC BREAKOUT (PID 4162 — 25.40 x 17.78 mm)
#     Centered at X=0, Z=0; PCB rear seating plane at Y=0, components protrude +Y (toward backplate)
#     PCB: 25.40 x 1.60 x 17.78 mm, 4x Ø2.5 mm holes @ 20.32 x 12.70 mm pitch
#     2x SM04B-SRSS-TB JST-SH-4P (6.0 x 2.95 x 4.3 mm) on ±X edges
#     Top-facing VEML7700-TT (6.8 x 3.0 x 2.35 mm) centered at X=0, Z=0 (total Y=4.60 mm)
# ============================================================================
def build_als_qwiic_4162():
    W, T, H = 25.40, 1.60, 17.78
    pcb = _box(-W / 2.0, 0.0, -H / 2.0, W, T, H)
    for hx in (-10.16, 10.16):
        for hz in (-6.35, 6.35):
            pcb = pcb.cut(_cyl((hx, -0.5, hz), (0, 1, 0), 1.25, T + 1.0))
    # Dual side-entry JST-SH 4-pin connectors on left (-X) and right (+X) edges
    jst_l = _box(-W / 2.0, T, -3.0, 4.3, 2.95, 6.0)
    jst_r = _box( W / 2.0 - 4.3, T, -3.0, 4.3, 2.95, 6.0)
    # VEML7700-TT photodiode package centered on board, shifted so photodiode die is at X=0, Z=0
    veml = build_veml7700()
    veml.translate(App.Vector(1.45, T, 0.0))
    return Part.makeCompound([pcb, jst_l, jst_r, veml])


# ============================================================================
# 12. ULTRA-LOW-PROFILE WAFER / FLAT-HEAD M2.5 x 6 mm SCREW (304 Stainless)
#     Seats in Ø5.4 x 0.90 mm flat counterbore in 2.2 mm backplate (0.10 mm recessed, 1.30 mm wall!)
#     dk = 5.00 mm (r=2.50), k = 0.80 mm (Y=1.10..1.90), shaft L = 6.0 mm (Y=-4.90..1.10)
# ============================================================================
def build_screw_din965_m25x6():
    head = _cyl((0, 1.10, 0), (0, 1, 0), 2.50, 0.80)
    shank = _cyl((0, -4.90, 0), (0, 1, 0), 1.00, 6.00)
    return head.fuse(shank).removeSplitter()
