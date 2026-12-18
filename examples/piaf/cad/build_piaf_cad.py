#!/usr/bin/env python3
"""Piaf V13 prototype. Generate mechanical parts and a preview assembly in FreeCAD."""

import os
import sys
import math
import json
import FreeCAD as App
import Part

CAD_FEATURES = []

def record_feature(name, part_id, shape_or_bbox, desc=""):
    """Record a named CAD sub-feature's exact world bounding box for PLM 3D Explorer search."""
    if hasattr(shape_or_bbox, "BoundBox"):
        bb = shape_or_bbox.BoundBox
        xmin, xmax = bb.XMin, bb.XMax
        ymin, ymax = bb.YMin, bb.YMax
        zmin, zmax = bb.ZMin, bb.ZMax
    else:
        xmin, xmax, ymin, ymax, zmin, zmax = shape_or_bbox
    CAD_FEATURES.append({
        "name": name,
        "part_id": part_id,
        "desc": desc,
        "center": [round(0.5 * (xmin + xmax), 2), round(0.5 * (ymin + ymax), 2), round(0.5 * (zmin + zmax), 2)],
        "size": [round(max(0.4, xmax - xmin), 2), round(max(0.4, ymax - ymin), 2), round(max(0.4, zmax - zmin), 2)],
        "bbox": [round(xmin, 2), round(xmax, 2), round(ymin, 2), round(ymax, 2), round(zmin, 2), round(zmax, 2)],
    })

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
from parts import components as comp

REV = "V13"
REV_LABEL = f"PIAF {REV}"
FONT_PATH = os.environ.get("PIAF_FONT", "/System/Library/Fonts/Supplemental/Arial Bold.ttf")

OUT_DIR = os.path.join(BASE_DIR, "exports", REV)
COMP_DIR = os.path.join(BASE_DIR, "exports", "components")
os.makedirs(OUT_DIR, exist_ok=True)
os.makedirs(COMP_DIR, exist_ok=True)

# ============================================================================
# MASTER DIMENSIONS (mm) — V9 SLIM SIDE BEZELS (ZERO SIDE SCREW BOSSES!)
# ============================================================================
CASE_W     = 123.5    # +2.0 mm max (+1.0 mm/side) -> inner cavity ±59.25 mm -> 1.77 mm clear of LEFT FPC bend!
CASE_H     = 80.0
CASE_D_BOT = 44.5     # Deeper base (+6.5 mm) -> crisp 14.04 deg desk tilt while keeping 24.5 mm top!
CASE_D_TOP = 24.5     # Unchanged top depth for the 3 CNC buttons
TILT_DY    = CASE_D_BOT - CASE_D_TOP  # 20.0 mm -> 14.04 deg ergonomic desk tilt
TILT_RAD   = math.atan2(TILT_DY, CASE_H)
TILT_DEG   = math.degrees(TILT_RAD)
CORNER_R   = 6.5      # R5.0 mm internal cavity corners / R4.0 mm top-boss fillets (JLCCNC compliant)
WALL_T     = 2.75     # Solid 2.75 mm CNC aluminum side walls (1.25 mm flat rear rim after 0.30 mm chamfer)
ROOF_T     = 3.0      # Solid 3.0 mm top wall
FLOOR_T    = 8.0      # Solid 8.0 mm weighted aluminum base (1.25 mm wall above M2.5 major / 1.475 mm above drill)
FRONT_T    = 1.8

def y_front(z):
    return TILT_DY * (z / CASE_H)

# Front Anti-Glare (AG) Cover Glass (0.7 mm matte AG glass overlapping 91.8x54.6 mm window: 5.1 mm L/R, 3.7 mm T/B!)
GLASS_T     = 0.70
GLASS_W     = 102.0
GLASS_H     = 62.0

# E-Ink 4.26" Panel (Active Area = 92.80 x 55.68 mm; Front Window = 91.8 x 54.6 mm -> ±0.5 mm centering forgiveness!)
EINK_OUT_W  = 100.0
EINK_OUT_H  = 62.0
EINK_THK    = 0.93
EINK_ACT_W  = 91.8
EINK_ACT_H  = 54.6
EINK_Z_CTR  = 41.7    # +1.3 mm higher window -> hides bottom screen border with 100% flat CNC floor!
EINK_X_OFF  = 0.0     # True asymmetric glass X=[-55.48..+49.85], LEFT FPC bend -> -57.48 (0.77 mm clear of -58.25!)

# Single Integrated Motherboard Glued Behind E-Ink
MB_Y_LOCAL  = FRONT_T + GLASS_T + EINK_THK + 0.27  # 3.70 mm front, 5.30 mm rear
MB_T        = 1.60
MB_Z_BOT    = 11.2
MB_Z_TOP    = 78.8    # 7.4 mm top strip -> fits 90°-rotated SK6812MINI-E (6.8 mm tall) inside PCB!
MB_X_MIN    = -50.0
MB_X_MAX    = 50.0

# LED Bar (20x SK6812MINI-E Reverse-Mount LEDs rotated 90° @ 4.5 mm pitch — aligned with 94 mm screen!)
LED_SLOT_W  = 94.0
LED_SLOT_H  = 3.4
LED_Z_CTR   = 75.7
DIFF_THK    = 1.8
DIFF_FLANGE = 1.0

# Top 3 CNC Buttons (same relative position on the 24.5 mm top face!)
BTN_XS      = [-2.0, 15.0, 34.0]
BTN_Y_CTR   = CASE_D_BOT - 10.5
BTN_CAP_D   = 11.4
BTN_BORE_D  = 11.9
BTN_FLNG_D  = 13.0   # Trimmed from 13.8 -> 13.0 mm -> 0.00 mm overlap with B_J1 JST-SH on piaf_buttons!
BTN_PROTR   = 1.25   # Sleek low-profile 1.25 mm protrusion matching Dieter Rams / TE reference aesthetic!

# Top Button Daughterboard (supported by Removable Mid-Frame towers!)
BTN_PCB_X0  = -12.0
BTN_PCB_W   = 56.0
BTN_PCB_D   = 9.0
BTN_PCB_T   = 1.6
BTN_PCB_Z0  = CASE_H - ROOF_T - 6.25  # 70.75 mm -> 0.45 mm safety gap below flange (0.95 mm to recess: shim with Poron, never stuck!)

# Bottom Silicone Feet (2x 26x38x1.5 mm full-depth 3M pads spanning Y=[4.0..42.0] -> buttons @ Y=34.0 sit 8 mm INSIDE support!)
FOOT_XS     = [-32.0, 32.0]
FOOT_Y_CTR  = 23.0
FOOT_W      = 26.0
FOOT_D      = 38.0
FOOT_R      = 3.8
FOOT_THK    = 1.5

# Sensirion SEN66 (55.2 x 21.3 x 25.6 mm, official PS_CD_SEN6x_D1.STEP) + 1.5 mm Silicone Sealing Gasket
SEN66_W        = 55.2
SEN66_D        = 21.3
SEN66_H        = 25.6
SEN66_GASK     = 0.9
SEN66_SEAL_GAP = 1.50   # 1.5 mm soft silicone/Poron gasket compressed between SEN66 port face & Backplate
SEN66_X_CTR    = 4.0
SEN66_Z_BOT    = 8.5
SEN66_Z_CTR    = SEN66_Z_BOT + SEN66_H / 2.0  # 21.3 mm
BAFFLE_Z       = SEN66_Z_BOT + SEN66_H + 1.0  # 35.1 mm

# Exact SEN66 Port Coordinates (from official Sensirion PS_CD_SEN6x_D1.STEP Face 81 @ Y=+21.30)
SEN66_IN_X     = SEN66_X_CTR - 20.90  # -16.90 mm (left side: circular top + square bottom inlets)
SEN66_IN1_Z    = SEN66_Z_CTR + 5.40   #  26.70 mm (Ø6.04 mm circular inlet)
SEN66_IN2_Z    = SEN66_Z_CTR - 6.50   #  14.80 mm (7.04 x 7.04 mm rounded-square inlet)
SEN66_OUT_X    = SEN66_X_CTR + 14.80  # +18.80 mm (Ø20.54 mm circular fan outlet)
SEN66_OUT_Z    = SEN66_Z_CTR          #  21.30 mm

# Supercapacitor CDA CHP5R5L255R-TW (20.0x10.0x22.0 nom / 21.5x11.0x23.5 max seated, P=15.5 mm DA leads)
SCAP_X_CTR  = -40.0
SCAP_Y_CTR  = CASE_D_BOT - 16.0
SCAP_Z_CTR  = 23.3    # Raised +0.4 mm -> 1.2 mm insulating PC/ABS floor cup clears trimmed 15.5 mm radial leads!

# Rear PC/ABS RF-Transparent Backplate (100% Zero-Undercut CNC: 2 Top Corner + 2 Bottom Floor M2.5!)
BACK_THK    = 2.2
BACK_INSET  = 1.1
BACK_W      = CASE_W - 2 * WALL_T + 2 * BACK_INSET
BACK_H      = CASE_H - 2 * ROOF_T + 2 * BACK_INSET
BACK_Z_CTR  = CASE_H / 2.0
BACK_R      = CORNER_R - WALL_T + BACK_INSET

# Mini Flat BOX Speaker 2520-8R-1W (25.0 x 20.0 x 4.0 mm + 0.5 mm rear acoustic foam gasket)
SPK_X_CTR   = -39.5
SPK_Y_CTR   = CASE_D_BOT - BACK_THK - 2.50  # 39.80 mm -> body Y=[37.8..41.8], gasket Y=[41.8..42.3]
SPK_Z_CTR   = 48.0    # Upper-left bay above baffle (Z=[38..58]), clear of FPC antenna (Z=[61..71])

# 2.4 GHz FPC Adhesive Antenna (37.0 x 10.0 x 0.25 mm + 1.65 mm coax solder bulge on backplate inner face)
ANT_X_CTR   = -11.0   # X=[-29.5..+7.5] -> >=22 mm from Alu top-left boss, 3.8 mm clear of ALS, inside tower_l relief!
ANT_Z_CTR   = 65.0    # Z=[60.0..70.0] -> >=7.0 mm from Alu top wall & clear above speaker magnet!

# 4x Zero-Undercut M2.5 Bosses (2 Bottom-Floor Z=5.5 + 2 Top-Corner X=±54.5, Z=74.0 -> 0 undercuts, slim 123.5 mm!)
BOT_BOSS_XS = [-49.0, 49.0]
BOT_BOSS_Z  = 5.5
TOP_BOSS_XS = [-54.5, 54.5]
TOP_BOSS_Z  = 74.0

# USB-C Rear Port & Tilt-Compensated Qwiic VEML7700 (Adafruit PID 4162: 25.4x17.78 mm) Rear Aperture
USBC_X      = 45.0
USBC_Z      = 16.0
USBC_Y_SHIFT = 0.40   # Shift USB-C PCB +0.4 mm toward backplate so receptacle mouth sits flush with counterbore
ALS_X       = 24.0    # X=[11.3..36.7] -> clears right tower (X=40.5) & leaves 19.8 mm left-side JST-SH cable room!
ALS_Z       = 55.1
ALS_Z_LOCAL = 64.0
ALS_BORE_D  = 2.2


# ============================================================================
# GEOMETRY HELPERS
# ============================================================================
def make_rounded_rect_xz(w, h, r, cx=0.0, cz=0.0, y0=0.0, length=10.0):
    r = min(r, w / 2.0 - 0.01, h / 2.0 - 0.01)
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


def make_rounded_rect_xy(w, d, r, cx=0.0, cy=0.0, z0=0.0, height=1.0):
    r = min(r, w / 2.0 - 0.01, d / 2.0 - 0.01)
    x0, x1 = cx - w / 2.0, cx + w / 2.0
    y0, y1 = cy - d / 2.0, cy + d / 2.0
    p1, p2 = App.Vector(x0 + r, y0, z0), App.Vector(x1 - r, y0, z0)
    p3, p4 = App.Vector(x1, y0 + r, z0), App.Vector(x1, y1 - r, z0)
    p5, p6 = App.Vector(x1 - r, y1, z0), App.Vector(x0 + r, y1, z0)
    p7, p8 = App.Vector(x0, y1 - r, z0), App.Vector(x0, y0 + r, z0)
    c = r * (1.0 - math.sqrt(2.0) / 2.0)
    edges = [
        Part.LineSegment(p1, p2).toShape(),
        Part.Arc(p2, App.Vector(x1 - c, y0 + c, z0), p3).toShape(),
        Part.LineSegment(p3, p4).toShape(),
        Part.Arc(p4, App.Vector(x1 - c, y1 - c, z0), p5).toShape(),
        Part.LineSegment(p5, p6).toShape(),
        Part.Arc(p6, App.Vector(x0 + c, y1 - c, z0), p7).toShape(),
        Part.LineSegment(p7, p8).toShape(),
        Part.Arc(p8, App.Vector(x0 + c, y0 + c, z0), p1).toShape(),
    ]
    return Part.Face(Part.Wire(edges)).extrude(App.Vector(0, 0, height))


def make_stadium_xz(w, h, cx=0.0, cz=0.0, y0=0.0, length=10.0):
    r = min(w, h) / 2.0 - 0.001
    return make_rounded_rect_xz(w, h, r, cx=cx, cz=cz, y0=y0, length=length)


def make_box(x0, y0, z0, w, d, h):
    return Part.makeBox(w, d, h, App.Vector(x0, y0, z0))


def make_cyl_y(cx, y0, cz, r, length):
    return Part.makeCylinder(r, length, App.Vector(cx, y0, cz), App.Vector(0, 1, 0))


def make_cyl_z(cx, cy, z0, r, height):
    return Part.makeCylinder(r, height, App.Vector(cx, cy, z0), App.Vector(0, 0, 1))


def tilt_to_front(shape, z_pivot=0.0):
    shp = shape.copy()
    shp.rotate(App.Vector(0, 0, z_pivot), App.Vector(1, 0, 0), -TILT_DEG)
    return shp


def make_front_wedge_cut_plane():
    cutter = make_box(-100.0, -40.0, -20.0, 200.0, 40.0, 140.0)
    return tilt_to_front(cutter, 0.0)


def make_text_solid_xy(text, size_mm=5.5, depth_mm=0.6):
    wire_lists = Part.makeWireString(text, FONT_PATH, size_mm, 0.35)
    solids = []
    for wl in wire_lists:
        if not wl:
            continue
        wl_sorted = sorted(wl, key=lambda w: w.BoundBox.XLength * w.BoundBox.YLength, reverse=True)
        face = Part.Face(wl_sorted)
        solids.append(face.extrude(App.Vector(0, 0, depth_mm)))
    comp_txt = Part.makeCompound(solids)
    bb = comp_txt.BoundBox
    comp_txt.translate(App.Vector(-(bb.XMin + bb.XMax) / 2.0, -(bb.YMin + bb.YMax) / 2.0, 0.0))
    return comp_txt


# ============================================================================
# 1. SLIM 3-AXIS CNC ALUMINUM UNIBODY (Single Source of Truth: Print = CNC + bottom REV text)
# ============================================================================
def build_aluminum_body():
    body = make_rounded_rect_xz(CASE_W, CASE_H, CORNER_R, cx=0.0, cz=CASE_H / 2.0, y0=0.0, length=CASE_D_BOT)
    body = body.cut(make_front_wedge_cut_plane())

    front_edges, rear_edges = [], []
    for e in body.Edges:
        v0, v1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
        mp = e.valueAt((e.FirstParameter + e.LastParameter) / 2.0)
        if abs(v0.y - y_front(v0.z)) < 0.08 and abs(v1.y - y_front(v1.z)) < 0.08 and abs(mp.y - y_front(mp.z)) < 0.08:
            front_edges.append(e)
        elif abs(v0.y - CASE_D_BOT) < 0.08 and abs(v1.y - CASE_D_BOT) < 0.08 and abs(mp.y - CASE_D_BOT) < 0.08:
            rear_edges.append(e)
    if front_edges:
        body = body.makeChamfer(2.0, front_edges)
    if rear_edges:
        body = body.makeChamfer(0.30, rear_edges)

    # Clean, 100% UNIFORM CNC cavity (flat Z = 8.0..77.0 mm floor, uniform R5.4 mm corners front-to-back -> stiffer Ø10 mm endmill!)
    cav_h  = CASE_H - FLOOR_T - ROOF_T
    cav_cz = FLOOR_T + cav_h / 2.0
    cavity = make_rounded_rect_xz(CASE_W - 2 * WALL_T, cav_h, 5.4,
                                  cx=0.0, cz=cav_cz, y0=-5.0, length=CASE_D_BOT + 10.0)
    front_wall_keep = make_box(-100.0, -40.0, -20.0, 200.0, 40.0 + FRONT_T, 140.0)
    cavity = cavity.cut(tilt_to_front(front_wall_keep, 0.0))
    body = body.cut(cavity)

    # Rear flush backplate seat (uniform 1.8 mm rim all around, 0 undercuts!)
    rear_seat = make_rounded_rect_xz(BACK_W + 0.2, BACK_H + 0.2, BACK_R,
                                     cx=0.0, cz=BACK_Z_CTR, y0=CASE_D_BOT - BACK_THK, length=BACK_THK + 2.0)
    body = body.cut(rear_seat)

    # Front tilted cutouts (E-Ink visible window with 0.8 mm 45° front bezel chamfer + flush LED diffuser slot)
    eink_win = make_rounded_rect_xz(EINK_ACT_W, EINK_ACT_H, 2.2,
                                    cx=0.0, cz=EINK_Z_CTR, y0=-2.0, length=FRONT_T + 5.0)
    led_slot = make_stadium_xz(LED_SLOT_W, LED_SLOT_H, cx=0.0, cz=LED_Z_CTR,
                               y0=-2.0, length=FRONT_T + 5.0)
    body = body.cut(tilt_to_front(eink_win, 0.0)).cut(tilt_to_front(led_slot, 0.0))

    # 0.8 mm x 45° light-catching chamfer on the outer front edge of the E-Ink window (fast 2.5D pass in Front setup!)
    body = body.removeSplitter()
    eink_front_edges = []
    for e in body.Edges:
        v0, v1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
        mp = e.valueAt((e.FirstParameter + e.LastParameter) / 2.0)
        if abs(v0.y - y_front(v0.z)) < 0.08 and abs(v1.y - y_front(v1.z)) < 0.08 and abs(mp.y - y_front(mp.z)) < 0.08:
            # Select only the E-Ink window perimeter (inside X=[-48..+48], Z=[10..70], excludes outer perimeter & LED slot!)
            if abs(mp.x) < 48.0 and 10.0 < mp.z < 70.0:
                eink_front_edges.append(e)
    if eink_front_edges:
        body = body.makeChamfer(0.8, eink_front_edges)

    # Top 3 button bores + crisp 0.65 mm x 45° recessed shadow-gap wells on top face (fast 3-axis chamfer pass!)
    for bx in BTN_XS:
        body = body.cut(make_cyl_z(bx, BTN_Y_CTR, CASE_H - ROOF_T - 2.0, BTN_BORE_D / 2.0, ROOF_T + 4.0))
        body = body.cut(Part.makeCone(BTN_BORE_D / 2.0, BTN_BORE_D / 2.0 + 0.65, 0.65,
                                      App.Vector(bx, BTN_Y_CTR, CASE_H - 0.65), App.Vector(0, 0, 1)))

    # Flat bottom face (no silicone pad pockets -> eliminates Bottom -Z CNC setup on both CNC & Print!)

    # 2x Bottom M2.5 Tapped Holes directly into the solid 8.0 mm aluminum floor (7.0 mm blind drill -> 5.5 mm usable thread, no tap bottoming!)
    front_inner_trim = tilt_to_front(make_box(-100.0, -40.0, -20.0, 200.0, 40.0 + FRONT_T, 140.0), 0.0)
    for bx in BOT_BOSS_XS:
        tap = make_cyl_y(bx, CASE_D_BOT - BACK_THK - 7.0, BOT_BOSS_Z, 1.025, 8.0)
        body = body.cut(tap)

    # 2x Top-Corner M2.5 Bosses (X = ±54.5, Z = 71.5..78.5 -> OUTSIDE ±50 mm E-Ink/PCB, 0 undercuts, R3.0 CNC fillets!)
    outer_keep = make_rounded_rect_xz(CASE_W - 0.6, CASE_H - 0.6, CORNER_R - 0.3,
                                      cx=0.0, cz=CASE_H / 2.0, y0=0.0, length=CASE_D_BOT - BACK_THK)
    for bx in TOP_BOSS_XS:
        x0_b = bx - 3.0 if bx > 0 else -(CASE_W / 2.0 - WALL_T + 0.5)
        w_b  = (CASE_W / 2.0 - WALL_T + 0.5) - (abs(bx) - 3.0)
        raw_tboss = make_box(x0_b, 0.0, 71.5, w_b, CASE_D_BOT - BACK_THK, 7.0)
        tboss = raw_tboss.common(outer_keep).cut(front_inner_trim)
        ttap  = make_cyl_y(bx, CASE_D_BOT - BACK_THK - 7.0, TOP_BOSS_Z, 1.025, 8.0)
        body = body.fuse(tboss).cut(ttap)

    # Add R3.0 mm CNC internal vertical fillets at the 4 concave tboss-to-cavity corners
    # (rigid Ø6 mm endmill on ~22 mm depth + >=0.84 mm clearance to the already-ordered V11 motherboard!)
    body = body.removeSplitter()
    tboss_inner_edges = []
    for e in body.Edges:
        v0, v1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
        if abs(v0.x - v1.x) < 0.05 and abs(v0.z - v1.z) < 0.05 and abs(v1.y - v0.y) > 5.0:
            ax, az = abs(v0.x), v0.z
            if (abs(ax - (abs(TOP_BOSS_XS[0]) - 3.0)) < 0.15 and abs(az - (CASE_H - ROOF_T)) < 0.15) or \
               (abs(ax - (CASE_W / 2.0 - WALL_T)) < 0.15 and abs(az - 71.5) < 0.15):
                tboss_inner_edges.append(e)
    if tboss_inner_edges:
        body = body.makeFillet(3.0, tboss_inner_edges)

    # Note: bottom-front internal corner left un-filleted in CNC STEP (instructions specify R <= 2.0 mm natural
    # bull-nose tool radius -> +0.445 mm clear of Cover Glass & +0.606 mm clear of E-Ink; avoids FreeCAD B-spline propagation!)
    record_feature("top_boss_l", "enclosure_body_cnc_v13", (-59.0, -51.5, 22.0, 42.3, 71.5, 78.5), "Top-left CNC M2.5 boss + R3.0 fillet")
    record_feature("top_boss_r", "enclosure_body_cnc_v13", (51.5, 59.0, 22.0, 42.3, 71.5, 78.5), "Top-right CNC M2.5 boss + R3.0 fillet")
    record_feature("eink_window", "enclosure_body_cnc_v13", (-47.0, 47.0, 2.0, 17.0, 11.0, 68.0), "Front CNC E-Ink viewing aperture")
    record_feature("led_slot", "enclosure_body_cnc_v13", (-45.5, 45.5, 16.5, 20.5, 70.0, 74.0), "Front CNC LED diffuser slot")
    record_feature("button_wells", "enclosure_body_cnc_v13", (-7.5, 39.5, 29.0, 40.0, 77.5, 80.5), "Top CNC recessed shadow-gap button bores")
    record_feature("foot_pockets", "enclosure_body_cnc_v13", (-50.0, 50.0, 4.0, 42.0, 0.0, 0.6), "Bottom CNC 0.5 mm recessed silicone foot pockets")

    return body.removeSplitter()


def add_print_rev_text(body_cnc):
    """Return 3D-print prototype body: identical to body_cnc + engraved 'PIAF Vxx' on bottom + simulated R2.0 CNC bottom-front fillet."""
    txt_bot = make_text_solid_xy(REV_LABEL, size_mm=5.5, depth_mm=0.9)
    txt_bot.rotate(App.Vector(0, 0, 0), App.Vector(0, 1, 0), 180.0)
    txt_bot.translate(App.Vector(0.0, FOOT_Y_CTR, 0.45))

    # Model exact worst-case R2.0 mm CNC bull-nose fillet at the 75.96° bottom-front interior corner
    # so the 3D-printed prototype physically verifies real-world CNC clearance with Glass, E-Ink, Poron & PCB!
    R_sim = 2.0
    cos_t, sin_t, tan_t = math.cos(TILT_RAD), math.sin(TILT_RAD), math.tan(TILT_RAD)
    theta = math.pi / 2.0 - TILT_RAD
    d = R_sim / math.tan(theta / 2.0)
    y_crease = FRONT_T / cos_t + FLOOR_T * tan_t
    z_c = FLOOR_T + R_sim
    y_c = FRONT_T / cos_t + z_c * tan_t + R_sim / cos_t
    # Extend wedge 0.3 mm into floor/front wall so boolean fuse is watertight
    p0 = App.Vector(-60.0, y_crease - 0.3, FLOOR_T - 0.3)
    p1 = App.Vector(-60.0, y_crease + d, FLOOR_T - 0.3)
    p2 = App.Vector(-60.0, y_crease + d, FLOOR_T)
    p3 = App.Vector(-60.0, y_crease + d * sin_t, FLOOR_T + d * cos_t)
    p4 = App.Vector(-60.0, y_crease + d * sin_t - 0.3, FLOOR_T + d * cos_t)
    wedge = Part.Face(Part.makePolygon([p0, p1, p2, p3, p4, p0])).extrude(App.Vector(120.0, 0, 0))
    cyl = Part.makeCylinder(R_sim, 122.0, App.Vector(-61.0, y_c, z_c), App.Vector(1, 0, 0))
    cav_clip = make_rounded_rect_xz(CASE_W - 2 * WALL_T + 0.4, CASE_H - FLOOR_T - ROOF_T + 0.6, 5.4,
                                    cx=0.0, cz=(FLOOR_T + CASE_H - ROOF_T) / 2.0 - 0.15, y0=-2.0, length=CASE_D_BOT)
    r2_fillet = wedge.cut(cyl).common(cav_clip)

    return body_cnc.copy().fuse(r2_fillet).cut(txt_bot).removeSplitter()


# ============================================================================
# 2. REMOVABLE INTERNAL MID-FRAME (V2 — Tilted, Tape-Free Monobloc Exoskeleton!)
#    Industrial-grade MJF PA12 / PC-ABS chassis:
#      - 6-DOF positive lock inside CNC body: full-height ±58.85 mm side rails (0.15 mm/side),
#        top Z-shoulders under Z=71.5 CNC bosses (clearing R3.0 fillets), bottom feet on Z=8.0 floor,
#        4x rear backplate datum pads (Y=42.20) + closed upper tie-beam (torsional rigidity)
#      - ZERO tape / ZERO foam / ZERO glue on PCB: 4x 14.04°-tilted compliant cantilever flexure
#        springs landing flat & parallel on verified bare-FR4 zones + 2x 14.04°-tilted X-locating rails
#        + 2x molded bottom-edge Z-cradle tongues (replaces bottom EVA strip!)
#      - Full cable architecture: baffle horizontal wire trough + 3x C-clips, right vertical raceway,
#        lower-left supercap J2 wire window, lower-right USB-C slack bay, unobstructed U.FL coax arc
#      - Captive pockets: 4-sided USB-C cradle (+0.4 mm flush), 4-sided Button PCB pocket w/ top
#        retention clips, 2520BOX speaker pocket, Adafruit PID 4162 Qwiic ALS bracket w/ M2.5 pins,
#        insulated CDA supercap floor cup, 100% clear upper-left 37x10 mm FPC antenna keep-out
# ============================================================================
def build_internal_midframe():
    y_rear   = CASE_D_BOT - BACK_THK - 0.5  # 41.80 mm
    y_baffle = y_front(BAFFLE_Z) + MB_Y_LOCAL + MB_T + 4.7  # 18.77 mm

    # --- A. CLOSED PERIMETER EXOSKELETON (6-DOF POSITIVE LOCK IN CNC CASE) ---
    # 1. Main horizontal baffle spine (1.8 mm thick, front edge trimmed parallel to 14.04° tilted PCB!)
    baffle = make_box(-58.85, y_baffle - 0.5, BAFFLE_Z, 117.7, y_rear - (y_baffle - 0.5), 1.8)
    baffle_front_trim = tilt_to_front(make_box(-70.0, -20.0, -10.0, 140.0, 20.0 + MB_Y_LOCAL + MB_T + 4.4, 120.0), 0.0)
    baffle = baffle.cut(baffle_front_trim)
    # Cable pass-through notch (right vertical raceway X=45.5..53.5) + J6 FPC ZIF clearance notch (X=-47..-37)
    # (Rear finger-pull notch removed so the 57 mm SEN66 bay bridge stays continuous for support-free FDM!)
    baffle = baffle.cut(make_box(45.5, 28.5, BAFFLE_Z - 0.5, 8.0, 8.5, 2.8))
    baffle = baffle.cut(make_box(-47.0, y_baffle - 1.5, BAFFLE_Z - 0.5, 10.0, 4.5, 2.8))

    # 2. Full-height Left & Right Perimeter Side Rails (X = ±58.85 -> 0.15 mm/side slip fit inside ±59.0 CNC cavity!)
    #    Span Z=[13.8..68.0] (clears bottom R5.4 corner fillet & top R3.0 boss fillet!)
    rail_l = make_box(-58.85, 31.0, 13.8, 2.2, y_rear - 31.0, 68.0 - 13.8)
    rail_r = make_box( 56.65, 31.0, 13.8, 2.2, y_rear - 31.0, 68.0 - 13.8)
    #    Upper Closed Tie-Beam (stops at X=±55.6 to clear CNC R3.0 boss fillet @ ±56..±59, Z=68.5..71.5,
    #    with lower corner bridge Z=65.4..67.9 tying cleanly into ±58.85 perimeter side rails -> 0.00 mm3 interference!)
    tie_l  = make_box(-55.6, 31.0, BTN_PCB_Z0 - 2.6, (BTN_PCB_X0 - 1.6) - (-55.6) + 0.5, 6.2, 2.55)
    tie_l  = tie_l.fuse(make_box(-58.85, 31.0, 65.4, 5.2, 6.2, 2.5)).fuse(make_box(-55.6, 31.0, 65.4, 2.4, 6.2, BTN_PCB_Z0 - 65.4))
    #    Hourglass flared support post from spk_top (Z=59.2) up to tie_l (Z=68.3) at X=-39.5, Y=35.9..37.2 (clears antenna Y>=40.4!)
    tie_post_z0 = SPK_Z_CTR + 20.4 / 2.0 + 1.0
    tie_post_z1 = BTN_PCB_Z0 - 2.45
    tie_post_zm = 0.5 * (tie_post_z0 + tie_post_z1) - 0.5
    tie_post_pts = [
        App.Vector(-45.0, 35.9, tie_post_z0),
        App.Vector(-34.0, 35.9, tie_post_z0),
        App.Vector(-36.5, 35.9, tie_post_zm),
        App.Vector(-31.5, 35.9, tie_post_z1),
        App.Vector(-47.5, 35.9, tie_post_z1),
        App.Vector(-42.5, 35.9, tie_post_zm),
        App.Vector(-45.0, 35.9, tie_post_z0),
    ]
    tie_l  = tie_l.fuse(Part.Face(Part.makePolygon(tie_post_pts)).extrude(App.Vector(0, 4.5, 0)))
    tie_r  = make_box(BTN_PCB_X0 + BTN_PCB_W + 1.0, 31.0, BTN_PCB_Z0 - 2.6, 55.6 - (BTN_PCB_X0 + BTN_PCB_W + 1.0), 6.2, 2.55)
    tie_r  = tie_r.fuse(make_box(53.65, 31.0, 65.4, 5.2, 6.2, 2.5)).fuse(make_box(53.2, 31.0, 65.4, 2.4, 6.2, BTN_PCB_Z0 - 65.4))
    #    Clean Top Z-locating shoulders sitting directly on top of tie-beam (X=±55.6..±52.2 -> 0.25 mm beneath Z=71.5 CNC bosses!)
    shld_l = make_box(-55.6, 31.0, BTN_PCB_Z0 - 2.6, 3.4, 6.2, 71.25 - (BTN_PCB_Z0 - 2.6))
    shld_r = make_box( 52.2, 31.0, BTN_PCB_Z0 - 2.6, 3.4, 6.2, 71.25 - (BTN_PCB_Z0 - 2.6))
    #    4x Rear Backplate Datum Pads (Y=41.8..42.20 -> 0.10 mm clear of backplate inner face Y=42.30, aligned to rail width for 0 overhang!)
    reg_bl = make_box(-58.6, y_rear - 0.2, 15.0, 2.0, 0.60, 10.0)
    reg_br = make_box( 53.4, y_rear - 0.2, 15.0, 5.2, 0.60, 10.0)
    reg_tl = make_box(-58.6, y_rear - 0.2, 55.0, 2.0, 0.60, 12.0)  # X=[-58.6..-56.6], aligned on rail_l!
    reg_tr = make_box( 56.6, y_rear - 0.2, 55.0, 2.0, 0.60, 12.0)  # X=[+56.6..+58.6], aligned on rail_r!
    #    45° self-supporting corner ramps tying bottom feet (scap_floor / usbc_ped) up to rail_l / rail_r (clears CNC R5.4 corner!)
    ramp_l_pts = [
        App.Vector(-52.0, 31.0, FLOOR_T + 0.08),
        App.Vector(-52.0, 31.0, 14.5),
        App.Vector(-58.85, 31.0, 14.5),
        App.Vector(-58.85, 31.0, 13.8),
        App.Vector(-53.4, 31.0, FLOOR_T + 0.08),
        App.Vector(-52.0, 31.0, FLOOR_T + 0.08),
    ]
    ramp_l = Part.Face(Part.makePolygon(ramp_l_pts)).extrude(App.Vector(0, y_rear - 31.0, 0))
    ramp_r_pts = [
        App.Vector(52.65, 31.0, FLOOR_T + 0.08),
        App.Vector(52.65, 31.0, 14.5),
        App.Vector(58.85, 31.0, 14.5),
        App.Vector(58.85, 31.0, 13.8),
        App.Vector(53.4, 31.0, FLOOR_T + 0.08),
        App.Vector(52.65, 31.0, FLOOR_T + 0.08),
    ]
    ramp_r = Part.Face(Part.makePolygon(ramp_r_pts)).extrude(App.Vector(0, y_rear - 31.0, 0))
    #    Slim 2.2 mm rear webs tying lower rails cleanly to supercap/USB-C cradles (replaces bulky corner bricks!)
    gus_l  = make_box(-58.85, 31.0, 13.8, 7.5, 2.2, 22.0).fuse(ramp_l)
    gus_r  = make_box( 52.65, y_rear - 2.2, 13.8, 6.2, 2.2, 22.0).fuse(ramp_r)

    # --- B. 14.04°-TILTED MOTHERBOARD BACK SUPPORTS + L-SHAPED CUSHIONED EDGE CLAMPS ---
    #    3 interior bare-FR4 back supports (Center-Mid, Upper-Right, Upper-Left) PLUS L-shaped lateral+back
    #    cushioned lips on both Left & Right tilted side cheeks (all 0.75 mm gap for 1.0 mm single-sided EVA!).
    def make_tilted_flexure(x0, w, z_loc_bot, z_loc_top, y_anchor, arm_t=1.6, gap=0.75, root_gusset=False):
        pad_loc = make_box(x0, MB_Y_LOCAL + MB_T + gap, z_loc_bot, w, 1.4, z_loc_top - z_loc_bot)
        pad = tilt_to_front(pad_loc, 0.0)
        # Align arm bottom flush with pad's lowest world Z so pad NEVER starts in mid-air during upright FDM!
        y_pad_back = MB_Y_LOCAL + MB_T + gap + 1.4
        z_bot_w = z_loc_bot * math.cos(TILT_RAD) - y_pad_back * math.sin(TILT_RAD)
        y_bot_w = z_loc_bot * math.sin(TILT_RAD) + (MB_Y_LOCAL + MB_T + gap + 0.8) * math.cos(TILT_RAD)
        arm_len = max(1.0, y_anchor - y_bot_w)
        arm = make_box(x0 + 0.4, y_bot_w, z_bot_w, w - 0.8, arm_len, arm_t)
        res = pad.fuse(arm)
        if root_gusset:
            # Full-length ~45° self-supporting triangular underside rib from y_anchor up to arm front!
            z_root = max(BAFFLE_Z + 1.0, z_bot_w - arm_len)
            pts = [
                App.Vector(x0 + 0.8, y_anchor, z_root),
                App.Vector(x0 + 0.8, y_anchor, z_bot_w + arm_t),
                App.Vector(x0 + 0.8, y_bot_w,  z_bot_w + arm_t),
                App.Vector(x0 + 0.8, y_bot_w,  z_bot_w),
                App.Vector(x0 + 0.8, y_anchor, z_root),
            ]
            gus = Part.Face(Part.makePolygon(pts)).extrude(App.Vector(w - 1.6, 0, 0))
            res = res.fuse(gus)
        return res

    # 1. Center-Mid Continuous Tilted Pedestal (X=[-6..+6], Z_loc=[38.0..42.5] -> 100% planar & flush with 1mm EVA pad!)
    flex_mid_pts = [
        App.Vector(-6.0, y_front(BAFFLE_Z) + 3.0, BAFFLE_Z),
        App.Vector(-6.0, y_front(43.0) + 3.0, 43.0),
        App.Vector(-6.0, y_baffle + 2.5, 43.0),
        App.Vector(-6.0, y_baffle + 2.5, BAFFLE_Z),
        App.Vector(-6.0, y_front(BAFFLE_Z) + 3.0, BAFFLE_Z),
    ]
    flex_mid = Part.Face(Part.makePolygon(flex_mid_pts)).extrude(App.Vector(12.0, 0, 0))
    flex_mid = flex_mid.cut(tilt_to_front(make_box(-10.0, -10.0, 0.0, 20.0, 10.0 + MB_Y_LOCAL + MB_T + 0.75, 90.0), 0.0))

    # 2. Upper-Right Back Support (flush w/ right tower X=[40.5..44.5], z_loc=[62.5..67.0], 45° self-supporting gusset)
    flex_ur  = make_tilted_flexure(40.5, 4.0, 62.5, 67.0, BTN_Y_CTR - 4.3 + 1.5, arm_t=1.6, gap=0.75, root_gusset=True)

    # 3. Upper-Left Back Support (X=[-46.5..-37.5], z_loc=[53.5..59.0], gusseted into speaker pocket)
    spk_w_in, spk_h_in = 25.4, 20.4
    spk_y0 = SPK_Y_CTR - 2.0 - 1.9  # 35.90 mm (+0.30 mm Y assembly clearance for 2520BOX + 0.5 mm foam gasket!)
    flex_ul  = make_tilted_flexure(-46.5, 9.0, 53.5, 59.0, spk_y0 + 1.0, arm_t=1.6, gap=0.75, root_gusset=True)

    # 4. Sculpted Continuous 14.04°-Tilted L-Shaped Side Edge Clamps (Lateral ±X Stop + Rear 1mm EVA Clamp!)
    def make_tilted_cheek_yz(x0, thickness, z_bot, z_top, y_back, y_front_offset=4.6):
        p_fb = App.Vector(x0, y_front(z_bot) + y_front_offset, z_bot)
        p_ft = App.Vector(x0, y_front(z_top) + y_front_offset, z_top)
        p_rt = App.Vector(x0, y_back, z_top)
        p_rb = App.Vector(x0, y_back, z_bot)
        return Part.Face(Part.makePolygon([p_fb, p_ft, p_rt, p_rb, p_fb])).extrude(App.Vector(thickness, 0, 0))

    # Right L-Cheek: lateral wall X=[50.45..52.35] + 45°-roofed J7/J10 plug cutout + split rear clamp lips
    # (lip_r_lo z_loc=39.8..44.0 & lip_r_hi z_loc=62.2..66.7 -> zero floating islands, 100% support-free FDM!)
    xrail_r = make_tilted_cheek_yz(50.45, 1.9, BAFFLE_Z + 1.0, 64.0, 33.0, y_front_offset=4.6)
    xrail_r_cut_pts = [
        App.Vector(49.5, 16.5, 42.5),
        App.Vector(49.5, 31.0, 42.5),
        App.Vector(49.5, 31.0, 48.0),
        App.Vector(49.5, 21.0, 58.0),
        App.Vector(49.5, 16.5, 58.0),
        App.Vector(49.5, 16.5, 42.5),
    ]
    xrail_r = xrail_r.cut(Part.Face(Part.makePolygon(xrail_r_cut_pts)).extrude(App.Vector(4.0, 0, 0)))
    lip_r_lo = tilt_to_front(make_box(47.6, MB_Y_LOCAL + MB_T + 0.75, 39.8, 3.0, 2.0, 4.2), 0.0)
    lip_r_hi = tilt_to_front(make_box(47.6, MB_Y_LOCAL + MB_T + 0.75, 62.2, 3.0, 2.0, 4.5), 0.0)
    lip_r   = lip_r_lo.fuse(lip_r_hi)
    xrail_r = xrail_r.fuse(lip_r)
    xrail_r_arm = make_box(52.0, 31.0, BAFFLE_Z + 1.0, 5.0, 2.2, 64.0 - (BAFFLE_Z + 1.0))

    # Left L-Cheek: lateral wall X=[-56.5..-54.7] + 45° self-supporting underside gusset + raised lip_l (z_loc=54.5..64.5)
    xrail_l = make_tilted_cheek_yz(-56.5, 1.8, 50.5, 64.5, 33.0, y_front_offset=4.6)
    xrail_l_gus_pts = [
        App.Vector(-56.5, 31.0, 36.8),
        App.Vector(-56.5, 33.0, 36.8),
        App.Vector(-56.5, 33.0, 50.6),
        App.Vector(-56.5, 17.23, 50.6),
        App.Vector(-56.5, 31.0, 36.8),
    ]
    xrail_l = xrail_l.fuse(Part.Face(Part.makePolygon(xrail_l_gus_pts)).extrude(App.Vector(1.8, 0, 0)))
    lip_l   = tilt_to_front(make_box(-54.9, MB_Y_LOCAL + MB_T + 0.75, 54.5, 3.4, 2.0, 10.0), 0.0)
    xrail_l = xrail_l.fuse(lip_l)
    xrail_l_arm = make_box(-58.85, 31.0, 36.8, 4.0, 2.2, 64.5 - 36.8)

    # 6. Wide Continuous Bottom-Edge Front Skid (X=-30..+38 -> overlaps solidly into scap_floor & usbc_ped, zero weak necks!)
    y_sen_f = CASE_D_BOT - BACK_THK - SEN66_SEAL_GAP - SEN66_D - 0.10
    bot_skid  = make_box(-30.0, 7.0, FLOOR_T + 0.08, 68.0, (y_sen_f - 1.6) - 7.0 + 1.4, 1.35)
    # Subtle rear-edge PCB catch steps (Y=8.4..9.9, Z=9.4..10.1) behind MB bottom edge so PCB can't slide backward!
    bot_catch_l = make_box(-14.0, 8.4, FLOOR_T + 0.08, 7.0, 1.5, 2.0)
    bot_catch_r = make_box(  7.0, 8.4, FLOOR_T + 0.08, 7.0, 1.5, 2.0)
    bot_lip_l = bot_skid.fuse(bot_catch_l)
    bot_lip_r = bot_catch_r

    # --- C. LOWER COMPARTMENT (SEN66, INSULATED SUPERCAP, CAPTIVE USB-C + CABLE TUNNELS) ---
    sen_l = make_box(SEN66_X_CTR - SEN66_W / 2.0 - SEN66_GASK - 1.8, y_sen_f, FLOOR_T + 0.08,
                     1.8, y_rear - y_sen_f, BAFFLE_Z + 0.6 - (FLOOR_T + 0.08))
    sen_r = make_box(SEN66_X_CTR + SEN66_W / 2.0 + SEN66_GASK, y_sen_f, FLOOR_T + 0.08,
                     1.8, y_rear - y_sen_f, BAFFLE_Z + 0.6 - (FLOOR_T + 0.08))
    # SEN66 front wall with wide chamfered JST-GH cable tunnel + V11 MB component relief notches
    sen_front = make_box(SEN66_X_CTR - SEN66_W / 2.0 - SEN66_GASK - 1.8, y_sen_f - 1.6, FLOOR_T + 0.08,
                         SEN66_W + 2 * SEN66_GASK + 3.6, 1.6, BAFFLE_Z + 0.6 - (FLOOR_T + 0.08))
    sen_front = sen_front.cut(make_box(SEN66_X_CTR - 18.0, y_sen_f - 2.2, 11.2, 42.0, 2.8, 20.8))
    sen_front = sen_front.cut(make_box(-27.5, y_sen_f - 2.2, 27.5, 7.0, 2.8, 9.0))
    sen_front = sen_front.cut(make_box(28.5, y_sen_f - 2.2, 33.5, 6.5, 2.8, 3.0))

    # Captive 4-sided USB-C cradle (+0.40 mm flush port, paired w/ backplate top clamp ribs + lower-right slack bay!)
    y_usbc_f  = CASE_D_BOT - BACK_THK - 19.0 + USBC_Y_SHIFT  # 23.70 mm
    z_usbc_p  = USBC_Z - 1.68 - 1.6 - 0.12                   # 12.60 mm
    usbc_ped  = make_box(34.0, y_usbc_f - 0.5, FLOOR_T + 0.08, 20.3, y_rear - (y_usbc_f - 0.5), z_usbc_p - (FLOOR_T + 0.08))
    # Front-right bed-adhesion foot extension (Y=18.0..23.5, Z=8.08..9.43 -> +100 mm2 flat plate contact!)
    usbc_ped  = usbc_ped.fuse(make_box(34.0, 18.0, FLOOR_T + 0.08, 19.0, 5.8, 1.35))
    usbc_stop = make_box(35.7, y_usbc_f - 1.6, FLOOR_T + 0.08, 18.6, 1.5, 14.6 - (FLOOR_T + 0.08))
    usbc_wl   = make_box(35.7, y_usbc_f, FLOOR_T + 0.08, 1.65, y_rear - y_usbc_f, 15.2 - (FLOOR_T + 0.08))
    usbc_wr   = make_box(52.65, y_usbc_f, FLOOR_T + 0.08, 1.65, y_rear - y_usbc_f, 15.2 - (FLOOR_T + 0.08))

    # Supercap insulated floor cup (CDA CHP5R5L255R-TW) — extended rearward to y_rear for maximum FDM build-plate adhesion!
    # Low 0.8 mm floor bead (Z=9.28..10.1, below body Z=11.8) + 0.7 mm top baffle click-detent (Z=34.4..35.5).
    scap_y0    = SCAP_Y_CTR - 5.25 - 2.35
    scap_floor = make_box(-52.0, 18.0, FLOOR_T + 0.08, 27.0, y_rear - 18.0, 1.2)
    scap_front = make_box(-52.0, SCAP_Y_CTR - 5.25 - 2.35, FLOOR_T + 0.08, 27.0, 2.0, BAFFLE_Z + 0.6 - (FLOOR_T + 0.08))
    # Smooth wire-exit slot in scap_front facing MB J2 (X=[-50..-41], Z=[10..19]) so 15.5 mm leads route cleanly!
    scap_front = scap_front.cut(make_box(-50.0, SCAP_Y_CTR - 5.25 - 3.0, 10.0, 9.0, 3.5, 9.0))
    scap_rear_lip  = make_box(-52.0, SCAP_Y_CTR + 5.25 + 0.35, FLOOR_T + 0.08, 27.0, 1.8, 2.0)  # Z=8.08..10.08 (clears body Z=11.8!)
    scap_rear  = scap_rear_lip  # Clean flat baffle ceiling above supercap (no floating downward detent -> 100% support-free FDM!)
    scap_left  = make_box(-52.0, SCAP_Y_CTR - 5.25 - 2.35, FLOOR_T + 0.08, 1.6, 15.2, BAFFLE_Z + 0.6 - (FLOOR_T + 0.08))

    # --- D. UPPER COMPARTMENT (BUTTON POCKET, SPEAKER POCKET, ALS QWIIC, CABLE HIGHWAY, ANTENNA KEEP-OUT) ---
    # Button PCB slides straight in from the REAR (+Y -> -Y) under twin top Z-rails (clear of switches & B_J1)!
    y_tower_f = BTN_Y_CTR - 4.3
    towers = []
    for idx_t, tx in enumerate((BTN_PCB_X0, BTN_PCB_X0 + BTN_PCB_W - 3.5)):
        col = make_box(tx, y_tower_f, BAFFLE_Z + 0.5, 3.5, y_rear - y_tower_f, (BTN_PCB_Z0 - 0.05) - (BAFFLE_Z + 0.5))
        if idx_t == 0:
            # Rear relief notch on left tower for 37x10 mm FPC antenna & coax solder bulge
            col = col.cut(make_box(tx - 0.5, 39.8, 59.5, 4.5, 2.5, 13.0))
        else:
            # Right tower rear registration boss to backplate
            col = col.fuse(make_box(tx, y_rear - 0.2, 42.0, 3.5, 0.60, 18.0))
        towers.append(col)

    # Rear-entry slot-in Button PCB pocket: open rear (+Y) with 0.5 mm rear click-detent, twin top Z-guide rails!
    btn_shelf = make_box(BTN_PCB_X0 - 1.6, BTN_Y_CTR - BTN_PCB_D / 2.0 - 1.5, BTN_PCB_Z0 - 2.6,
                         BTN_PCB_W + 3.2, BTN_PCB_D + 2.3, 2.55)
    btn_fstop = make_box(BTN_PCB_X0 - 1.6, BTN_Y_CTR - BTN_PCB_D / 2.0 - 1.5, BTN_PCB_Z0 - 0.5,
                         BTN_PCB_W + 3.2, 1.3, 1.9)
    # Subtle 0.35 mm rear click-detent at center of btn_shelf rear edge (smooth slide-in retention)
    btn_rdetent = make_box(12.0, BTN_Y_CTR + BTN_PCB_D / 2.0 + 0.15, BTN_PCB_Z0 - 0.5, 8.0, 0.65, 0.85)
    btn_shelf = btn_shelf.fuse(btn_rdetent)
    btn_wl = make_box(BTN_PCB_X0 - 1.6, BTN_Y_CTR - BTN_PCB_D / 2.0 - 1.5, BTN_PCB_Z0 - 0.5,
                      1.45, BTN_PCB_D + 1.75, 3.6)
    btn_wr = make_box(BTN_PCB_X0 + BTN_PCB_W + 0.15, BTN_Y_CTR - BTN_PCB_D / 2.0 - 1.5, BTN_PCB_Z0 - 0.5,
                      1.45, BTN_PCB_D + 1.75, 3.6)
    # Top Z-hold-down slide rails (1.35 mm thick for rugged retention, overhanging bare PCB edges, 4.4 mm clear of switches!)
    btn_clip_l = make_box(BTN_PCB_X0 - 1.6, BTN_Y_CTR - BTN_PCB_D / 2.0 - 0.5, BTN_PCB_Z0 + BTN_PCB_T + 0.12, 3.2, 6.5, 1.35)
    btn_clip_r = make_box(BTN_PCB_X0 + BTN_PCB_W - 1.6, BTN_Y_CTR - BTN_PCB_D / 2.0 - 0.5, BTN_PCB_Z0 + BTN_PCB_T + 0.12, 3.2, 6.5, 1.35)

    # Dedicated 2520BOX Speaker Pocket (25.0 x 20.0 x 4.0 mm @ [-39.5, 39.8, 48.0]) + side wire-exit slot
    spk_back = make_box(SPK_X_CTR - spk_w_in / 2.0 - 1.5, spk_y0, BAFFLE_Z + 0.5,
                        spk_w_in + 3.0, 1.6, (SPK_Z_CTR + spk_h_in / 2.0 + 1.5) - (BAFFLE_Z + 0.5))
    spk_wl   = make_box(SPK_X_CTR - spk_w_in / 2.0 - 1.5, spk_y0, BAFFLE_Z + 0.5,
                        1.5, y_rear - spk_y0, (SPK_Z_CTR + spk_h_in / 2.0 + 1.5) - (BAFFLE_Z + 0.5))
    spk_wr   = make_box(SPK_X_CTR + spk_w_in / 2.0, spk_y0, BAFFLE_Z + 0.5,
                        1.5, y_rear - spk_y0, (SPK_Z_CTR + spk_h_in / 2.0 + 1.5) - (BAFFLE_Z + 0.5))
    spk_wr_cut_pts = [
        App.Vector(SPK_X_CTR + spk_w_in / 2.0 - 0.5, spk_y0 + 0.8, SPK_Z_CTR - 4.0),
        App.Vector(SPK_X_CTR + spk_w_in / 2.0 - 0.5, y_rear + 0.5, SPK_Z_CTR - 4.0),
        App.Vector(SPK_X_CTR + spk_w_in / 2.0 - 0.5, y_rear + 0.5, SPK_Z_CTR + 7.5),
        App.Vector(SPK_X_CTR + spk_w_in / 2.0 - 0.5, spk_y0 + 0.8, SPK_Z_CTR + 3.0),
        App.Vector(SPK_X_CTR + spk_w_in / 2.0 - 0.5, spk_y0 + 0.8, SPK_Z_CTR - 4.0),
    ]
    spk_wr   = spk_wr.cut(Part.Face(Part.makePolygon(spk_wr_cut_pts)).extrude(App.Vector(2.5, 0, 0)))
    spk_top  = make_box(SPK_X_CTR - spk_w_in / 2.0 - 1.5, spk_y0, SPK_Z_CTR + spk_h_in / 2.0,
                        spk_w_in + 3.0, y_rear - spk_y0, 1.5)
    spk_bot  = make_box(SPK_X_CTR - spk_w_in / 2.0 - 1.5, spk_y0, BAFFLE_Z + 0.5,
                        spk_w_in + 3.0, y_rear - spk_y0, (SPK_Z_CTR - spk_h_in / 2.0) - (BAFFLE_Z + 0.5))
    # Bridge speaker pocket left wall cleanly into left perimeter rail!
    spk_rail_bridge = make_box(-58.85, spk_y0, 42.0, (SPK_X_CTR - spk_w_in / 2.0 - 1.5) - (-58.85) + 0.5, y_rear - spk_y0, 12.0)
    spk_pocket = spk_back.fuse(spk_wl).fuse(spk_wr).fuse(spk_top).fuse(spk_bot).fuse(spk_rail_bridge)

    # Resized Qwiic / STEMMA QT ALS Bracket (Adafruit PID 4162: 25.40 x 17.78 x 4.6 mm @ ALS_X=24.0, ALS_Z=55.1)
    # Cantilevered cleanly off right button tower (18.4 mm tall weld -> no vertical stilt blocking center cable bay!)
    als_y_pcb = 37.40
    als_back = make_box(ALS_X - 13.0, als_y_pcb - 1.6, ALS_Z - 10.30,
                        (BTN_PCB_X0 + BTN_PCB_W - 3.0) - (ALS_X - 13.0), 1.6, 19.5)
    als_top  = make_box(ALS_X - 13.0, als_y_pcb - 0.5, ALS_Z + 9.05, 26.0, 2.3, 1.25)
    als_bot  = make_box(ALS_X - 13.0, als_y_pcb - 0.5, ALS_Z - 10.30, 26.0, 2.3, 1.25)
    als_pin1 = make_cyl_y(ALS_X - 10.16, als_y_pcb - 0.2, ALS_Z + 6.35, 1.10, 1.70)
    als_pin2 = make_cyl_y(ALS_X + 10.16, als_y_pcb - 0.2, ALS_Z - 6.35, 1.10, 1.70)
    # 45° self-supporting brace from baffle up to als_back bottom (Z=44.80, slope=45.3° -> 100% support-free!)
    als_brace_pts = [
        App.Vector(ALS_X - 13.0, als_y_pcb - 1.6, ALS_Z - 10.30),
        App.Vector(ALS_X - 3.0,  als_y_pcb - 1.6, ALS_Z - 10.30),
        App.Vector(ALS_X + 5.0,  als_y_pcb - 1.6, BAFFLE_Z + 1.2),
        App.Vector(ALS_X - 3.5,  als_y_pcb - 1.6, BAFFLE_Z + 1.2),
        App.Vector(ALS_X - 13.0, als_y_pcb - 1.6, ALS_Z - 10.30),
    ]
    als_brace = Part.Face(Part.makePolygon(als_brace_pts)).extrude(App.Vector(0, 1.6, 0))
    # Flared hourglass tie-post from top of als_back (Z=64.1) up to underside of btn_shelf (Z=68.3) -> supports full btn_shelf depth!
    als_p_z0 = ALS_Z + 9.0
    als_p_z1 = BTN_PCB_Z0 - 2.45
    als_p_zm = 0.5 * (als_p_z0 + als_p_z1) - 0.3
    als_top_pts = [
        App.Vector(11.0, als_y_pcb - 1.6, als_p_z0),
        App.Vector(19.0, als_y_pcb - 1.6, als_p_z0),
        App.Vector(17.4, als_y_pcb - 1.6, als_p_zm),
        App.Vector(20.5, als_y_pcb - 1.6, als_p_z1),
        App.Vector( 9.5, als_y_pcb - 1.6, als_p_z1),
        App.Vector(12.6, als_y_pcb - 1.6, als_p_zm),
        App.Vector(11.0, als_y_pcb - 1.6, als_p_z0),
    ]
    als_top_post = Part.Face(Part.makePolygon(als_top_pts)).extrude(App.Vector(0, 1.6, 0))
    als_holder = als_back.fuse(als_top).fuse(als_bot).fuse(als_pin1).fuse(als_pin2).fuse(als_brace).fuse(als_top_post)

    # Dedicated Horizontal Cable Trough on Top of Baffle (3x low-profile C-clips guiding Speaker, Button & ALS harnesses!)
    cbl_clips = []
    for cx in (-20.0, 2.0, 26.0):
        post = make_box(cx - 3.5, 29.5, BAFFLE_Z + 1.0, 7.0, 1.5, 4.2)
        hook = make_box(cx - 3.5, 29.5, BAFFLE_Z + 4.0, 7.0, 4.5, 1.2)
        cbl_clips.append(post.fuse(hook))

    mf = (baffle.fuse(rail_l).fuse(rail_r).fuse(shld_l).fuse(shld_r)
          .fuse(reg_bl).fuse(reg_br).fuse(reg_tl).fuse(reg_tr).fuse(tie_l).fuse(tie_r).fuse(gus_l).fuse(gus_r)
          .fuse(flex_mid).fuse(flex_ur).fuse(flex_ul)
          .fuse(xrail_r).fuse(xrail_r_arm).fuse(xrail_l).fuse(xrail_l_arm)
          .fuse(bot_lip_l).fuse(bot_lip_r)
          .fuse(sen_l).fuse(sen_r).fuse(sen_front)
          .fuse(usbc_ped).fuse(usbc_stop).fuse(usbc_wl).fuse(usbc_wr)
          .fuse(scap_floor).fuse(scap_front).fuse(scap_rear).fuse(scap_left)
          .fuse(towers[0]).fuse(towers[1]).fuse(btn_shelf).fuse(btn_fstop).fuse(btn_wl).fuse(btn_wr)
          .fuse(btn_clip_l).fuse(btn_clip_r)
          .fuse(spk_pocket).fuse(als_holder)
          .fuse(cbl_clips[0]).fuse(cbl_clips[1]).fuse(cbl_clips[2]))
    for fname, fshp, fdesc in [
        ("baffle", baffle, "Main horizontal thermal & cable divider spine"),
        ("rail_l", rail_l, "Left perimeter 6-DOF side rail (X=-58.85)"),
        ("rail_r", rail_r, "Right perimeter 6-DOF side rail (X=+58.85)"),
        ("tie_l", tie_l, "Left upper closed tie-beam"),
        ("tie_r", tie_r, "Right upper closed tie-beam"),
        ("shld_l", shld_l, "Left top Z-locating shoulder under CNC boss"),
        ("shld_r", shld_r, "Right top Z-locating shoulder under CNC boss"),
        ("flex_mid", flex_mid, "Center-Mid 14.04° tilted MB back support pedestal"),
        ("flex_ur", flex_ur, "Upper-Right 14.04° tilted MB back support"),
        ("flex_ul", flex_ul, "Upper-Left 14.04° tilted MB back support (gusseted)"),
        ("xrail_r", xrail_r, "Right 14.04° tilted L-cheek (lateral + rear lip)"),
        ("lip_r", lip_r, "Right inward 14.04° rear clamp lip (X=47.6..50.6)"),
        ("xrail_l", xrail_l, "Left 14.04° tilted L-cheek (lateral + rear lip)"),
        ("lip_l", lip_l, "Left inward 14.04° rear clamp lip (X=-54.9..-51.5)"),
        ("bot_lip_l", bot_lip_l, "Left bottom-edge PCB Z-cradle tongue + rear catch"),
        ("bot_lip_r", bot_lip_r, "Right bottom-edge PCB Z-cradle tongue + rear catch"),
        ("sen_front", sen_front, "SEN66 front divider wall w/ JST-GH cable tunnel"),
        ("sen_l", sen_l, "SEN66 left chamber wall"),
        ("sen_r", sen_r, "SEN66 right chamber wall"),
        ("usbc_ped", usbc_ped, "USB-C daughterboard support pedestal"),
        ("usbc_stop", usbc_stop, "USB-C front insertion-force stop wall"),
        ("usbc_wl", usbc_wl, "USB-C left side guide wall"),
        ("usbc_wr", usbc_wr, "USB-C right side guide wall"),
        ("scap_floor", scap_floor, "Supercap insulated floor cup"),
        ("scap_front", scap_front, "Supercap front wall w/ J2 lead exit slot"),
        ("scap_rear_lip", scap_rear_lip, "Supercap bottom-rear retention lip"),
        ("tower_l", towers[0], "Left Button PCB tower (w/ antenna relief notch)"),
        ("tower_r", towers[1], "Right Button PCB tower (w/ rear registration boss)"),
        ("btn_shelf", btn_shelf, "Button PCB rear-entry support shelf"),
        ("btn_fstop", btn_fstop, "Button PCB front stop wall"),
        ("btn_rdetent", btn_rdetent, "Button PCB rear click-detent nub"),
        ("btn_wl", btn_wl, "Button PCB left guide wall"),
        ("btn_wr", btn_wr, "Button PCB right guide wall"),
        ("btn_clip_l", btn_clip_l, "Left Button PCB top Z-hold-down rail (0.85 mm)"),
        ("btn_clip_r", btn_clip_r, "Right Button PCB top Z-hold-down rail (0.85 mm)"),
        ("spk_pocket", spk_pocket, "2520BOX speaker pocket & side wire exit"),
        ("als_holder", als_holder, "Adafruit PID 4162 VEML7700 ALS cantilevered bracket"),
        ("cbl_clips", Part.makeCompound(cbl_clips), "3x horizontal baffle cable C-clips"),
    ]:
        record_feature(fname, "midframe_pcabs_v13", fshp, fdesc)
    txt_mf = make_text_solid_xy(REV, size_mm=5.0, depth_mm=0.7)
    txt_mf.translate(App.Vector(-20.0, 24.5, BAFFLE_Z + 1.35))
    mf = mf.cut(txt_mf)
    return mf.removeSplitter()


# ============================================================================
# 3. REAR PC/ABS RF-TRANSPARENT BACKPLATE (4x True 90° DIN 965 M2.5, Upgraded SEN66 Grille)
# ============================================================================
def build_backplate():
    y0 = CASE_D_BOT - BACK_THK
    plate = make_rounded_rect_xz(BACK_W - 0.2, BACK_H - 0.2, BACK_R - 0.1,
                                 cx=0.0, cz=BACK_Z_CTR, y0=y0, length=BACK_THK)

    # Upgraded SEN66 Vent Grille (1:1 aligned with official Sensirion PS_CD_SEN6x_D1.STEP!):
    # - 2 stacked left inlets @ X=-16.90 (Z=26.40 circular + Z=14.50 square -> 71.8 mm² >= 56 mm² spec)
    # - Massive 22.8 mm solid divider wall pressing on the silicone gasket (X=-12.9..+9.9)
    # - 5 vertical stadium slots over Ø20.5 mm circular fan outlet @ X=+18.80, Z=21.0 (211.1 mm² >= 148 mm² spec)
    for dz in (-1.8, +1.8):
        plate = plate.cut(make_stadium_xz(6.8, 2.6, cx=SEN66_IN_X, cz=SEN66_IN1_Z + dz, y0=y0 - 1.0, length=BACK_THK + 2.0))
    for dz in (-2.0, +2.0):
        plate = plate.cut(make_stadium_xz(7.2, 3.0, cx=SEN66_IN_X, cz=SEN66_IN2_Z + dz, y0=y0 - 1.0, length=BACK_THK + 2.0))
    for dx, sh in [(-7.6, 13.4), (-3.8, 18.6), (0.0, 20.0), (3.8, 18.6), (7.6, 13.4)]:
        plate = plate.cut(make_stadium_xz(2.6, sh, cx=SEN66_OUT_X + dx, cz=SEN66_OUT_Z, y0=y0 - 1.0, length=BACK_THK + 2.0))

    # USB-C port (9.8x4.0 -> clears ±0.33 mm RSS stackup!) + wide rear overmold counterbore (13.8x8.2 -> fits braided plugs!)
    plate = plate.cut(make_stadium_xz(9.8, 4.0, cx=USBC_X, cz=USBC_Z, y0=y0 - 1.0, length=BACK_THK + 2.0))
    plate = plate.cut(make_stadium_xz(13.8, 8.2, cx=USBC_X, cz=USBC_Z, y0=y0 + 1.0, length=BACK_THK))
    usbc_clamp_l = make_box(37.8, y0 - 2.6, 14.42, 1.6, 2.8, 1.8)
    usbc_clamp_r = make_box(50.6, y0 - 2.6, 14.42, 1.6, 2.8, 1.8)
    plate = plate.fuse(usbc_clamp_l).fuse(usbc_clamp_r)
    record_feature("usbc_clamp_l", "backplate_pcabs_v13", usbc_clamp_l, "Backplate left USB-C top clamp rib")
    record_feature("usbc_clamp_r", "backplate_pcabs_v13", usbc_clamp_r, "Backplate right USB-C top clamp rib")
    record_feature("usbc_cutout", "backplate_pcabs_v13", (USBC_X - 6.9, USBC_X + 6.9, y0, CASE_D_BOT, USBC_Z - 4.1, USBC_Z + 4.1), "Backplate USB-C slot (9.8x4.0) + counterbore (13.8x8.2)")
    record_feature("als_bore", "backplate_pcabs_v13", (ALS_X - 2.5, ALS_X + 2.5, y0, CASE_D_BOT, ALS_Z - 2.5, ALS_Z + 2.5), "Backplate Ø2.2 mm VEML7700 aperture + 45° exterior optical cone")
    record_feature("spk_grille", "backplate_pcabs_v13", (SPK_X_CTR - 6.0, SPK_X_CTR + 6.0, y0, CASE_D_BOT, SPK_Z_CTR - 5.0, SPK_Z_CTR + 5.0), "Backplate 3-slot speaker acoustic micro-grille")
    record_feature("sen66_grille", "backplate_pcabs_v13", (SEN66_IN_X - 4.0, SEN66_OUT_X + 9.0, y0, CASE_D_BOT, 10.0, 32.0), "Backplate SEN66 inlet & fan outlet vent grille")

    # Discreet 3-slot acoustic micro-grille over 2520BOX speaker pocket (X=-39.5, Z=48.0 -> ~52 mm² open area)
    for dx in (-4.5, 0.0, 4.5):
        plate = plate.cut(make_stadium_xz(1.8, 10.0, cx=SPK_X_CTR + dx, cz=SPK_Z_CTR, y0=y0 - 1.0, length=BACK_THK + 2.0))

    # Discreet Ø2.2 mm VEML7700 optical aperture + 45° exterior optical cone (recovers wide-angle ambient lux cone!)
    plate = plate.cut(make_cyl_y(ALS_X, y0 - 1.0, ALS_Z, ALS_BORE_D / 2.0, BACK_THK + 2.0))
    plate = plate.cut(Part.makeCone(ALS_BORE_D / 2.0, ALS_BORE_D / 2.0 + 1.40, 1.40,
                                    App.Vector(ALS_X, CASE_D_BOT - 1.40, ALS_Z), App.Vector(0, 1, 0)))

    # 4x Flat Counterbored M2.5 holes (Ø5.20 x 0.90 mm -> seats ultra-low-profile wafer M2.5x6 k=0.80 mm 0.10 mm recessed w/ 0.90+ mm radial rim & 1.30 mm wall!)
    for bx, bz in [(x, BOT_BOSS_Z) for x in BOT_BOSS_XS] + [(x, TOP_BOSS_Z) for x in TOP_BOSS_XS]:
        plate = plate.cut(make_cyl_y(bx, y0 - 1.0, bz, 1.35, BACK_THK + 2.0))
        plate = plate.cut(make_cyl_y(bx, CASE_D_BOT - 0.90, bz, 2.60, 1.40))

    # Engrave "PIAF V9" on upper-left of rear outer face
    txt_rear = make_text_solid_xy(REV_LABEL, size_mm=6.0, depth_mm=0.9)
    txt_rear.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 90.0)
    txt_rear.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 180.0)
    txt_rear.translate(App.Vector(-26.0, CASE_D_BOT - 0.45, 58.0))
    plate = plate.cut(txt_rear)

    return plate.removeSplitter()


# ============================================================================
# 4. OPAL PMMA / SLA RESIN LED DIFFUSER BAR
# ============================================================================
def build_diffuser():
    front = make_stadium_xz(LED_SLOT_W - 0.50, LED_SLOT_H - 0.36,
                            cx=0.0, cz=LED_Z_CTR, y0=0.0, length=DIFF_THK)
    flange = make_stadium_xz(LED_SLOT_W + 2 * DIFF_FLANGE - 0.50, LED_SLOT_H + 2 * DIFF_FLANGE - 0.36,
                             cx=0.0, cz=LED_Z_CTR, y0=DIFF_THK, length=0.9)
    return tilt_to_front(front.fuse(flange).removeSplitter(), 0.0)


# ============================================================================
# 5. CNC ANODIZED BUTTON CAP (Low-Profile 1.25 mm Disc w/ Soft R0.65 mm Top Edge Fillet)
# ============================================================================
def build_button_cap(bx=0.0):
    z_wall_bot = CASE_H - ROOF_T
    flange = make_cyl_z(bx, BTN_Y_CTR, z_wall_bot - 1.1, BTN_FLNG_D / 2.0, 1.1)
    barrel = make_cyl_z(bx, BTN_Y_CTR, z_wall_bot, BTN_CAP_D / 2.0, ROOF_T + BTN_PROTR)
    cap = flange.fuse(barrel).removeSplitter()
    # Soft R0.65 mm fillet on the top outer rim (matches the brushed/anodized disc profile in reference!)
    top_rim = [e for e in cap.Edges if abs(e.BoundBox.ZMin - (CASE_H + BTN_PROTR)) < 0.05 and abs(e.BoundBox.ZMax - (CASE_H + BTN_PROTR)) < 0.05]
    if top_rim:
        cap = cap.makeFillet(0.65, top_rim)
    pad_recess = make_cyl_z(bx, BTN_Y_CTR, z_wall_bot - 1.15, 2.5, 0.50)
    return cap.cut(pad_recess).removeSplitter()


# ============================================================================
# 5B. DIE-CUT SILICONE / PORON SEALING GASKET FOR SEN66 (Sensirion Fig. 11!)
#     1.5 mm nominal soft silicone (modeled 1.40 mm with 0.05 mm CAD clearance)
#     Hermetically isolates the 2 left inlets from the right circular fan outlet
#     and decouples 4000 RPM fan vibrations from the Backplate.
# ============================================================================
def build_sen66_gasket():
    y0 = CASE_D_BOT - BACK_THK - SEN66_SEAL_GAP + 0.05  # 40.85..42.25 mm
    thk = SEN66_SEAL_GAP - 0.10                         # 1.40 mm (1.5 mm nominal)
    gask = make_rounded_rect_xz(SEN66_W, SEN66_H, 3.0,
                                cx=SEN66_X_CTR, cz=SEN66_Z_CTR, y0=y0, length=thk)
    # 1. Top-left circular inlet cutout (Ø7.2 mm over Ø6.04 mm port)
    gask = gask.cut(make_cyl_y(SEN66_IN_X, y0 - 0.5, SEN66_IN1_Z, 3.6, thk + 1.0))
    # 2. Bottom-left rounded-square inlet cutout (8.0 x 8.0 mm over 7.04 x 7.04 mm port)
    gask = gask.cut(make_rounded_rect_xz(8.0, 8.0, 1.5, cx=SEN66_IN_X, cz=SEN66_IN2_Z, y0=y0 - 0.5, length=thk + 1.0))
    # 3. Right circular fan outlet cutout (Ø21.0 mm over Ø20.54 mm fan)
    gask = gask.cut(make_cyl_y(SEN66_OUT_X, y0 - 0.5, SEN66_OUT_Z, 10.5, thk + 1.0))
    return gask.removeSplitter()


# ============================================================================
# 6. INTERNAL ELECTRONICS, AG COVER GLASS & 20x SK6812MINI-E REVERSE-MOUNT LEDs
# ============================================================================
def build_internals():
    parts = {}

    ag_glass = make_box(-GLASS_W / 2.0, FRONT_T + 0.05, EINK_Z_CTR - GLASS_H / 2.0, GLASS_W, GLASS_T, GLASS_H)
    parts["Cover_Glass_AG_0_7mm"] = tilt_to_front(ag_glass, 0.0)

    eink_raw = comp.build_eink_gdey0426t82()
    eink_raw.exportStep(os.path.join(COMP_DIR, "gdey0426t82_eink.step"))
    eink = eink_raw.copy()
    eink.translate(App.Vector(EINK_X_OFF, FRONT_T + GLASS_T + 0.12, EINK_Z_CTR))
    parts["EInk_4_26_GDEQ0426T82"] = tilt_to_front(eink, 0.0)

    # Integrated Motherboard matching E-Ink width on LEFT (-54.5..+50.0) with top-left corner notch clearing TOP_BOSS!
    main_pcb = make_box(-54.5, MB_Y_LOCAL, MB_Z_BOT, 104.5, MB_T, MB_Z_TOP - MB_Z_BOT)
    top_left_notch = make_box(-55.5, MB_Y_LOCAL - 1.0, 71.0, 5.5, MB_T + 2.0, 10.0)
    main_pcb = main_pcb.cut(top_left_notch)
    parts["Integrated_Motherboard_PCB"] = tilt_to_front(main_pcb, 0.0)

    esp_raw = comp.build_esp32_s3_wroom1()
    esp_raw.exportStep(os.path.join(COMP_DIR, "esp32_s3_wroom1.step"))
    esp = esp_raw.copy()
    esp.translate(App.Vector(0.0, MB_Y_LOCAL + MB_T, 54.0))
    parts["ESP32_S3_WROOM_1_N8R2"] = tilt_to_front(esp, 0.0)

    # 20x SK6812MINI-E Reverse-Mount LEDs (3.2 x 2.8 x 1.78 mm @ 4.5 mm pitch -> ~0.35 W ambient!)
    sk_leds = []
    for i in range(20):
        lx = -42.75 + i * 4.5
        sk_leds.append(make_box(lx - 1.6, MB_Y_LOCAL + MB_T - 0.5, LED_Z_CTR - 1.4, 3.2, 1.78, 2.8))
    parts["LED_Array_20x_SK6812MINIE"] = tilt_to_front(Part.makeCompound(sk_leds), 0.0)

    # Resized Qwiic/STEMMA QT VEML7700 ALS (Adafruit PID 4162: 25.40 x 17.78 x 4.6 mm @ ALS_X=24.0, ALS_Z=55.1)
    als_raw = comp.build_als_qwiic_4162()
    als_raw.exportStep(os.path.join(COMP_DIR, "adafruit_4162_veml7700_qwiic.step"))
    als = als_raw.copy()
    als.translate(App.Vector(ALS_X, 37.40, ALS_Z))
    parts["VEML7700_ALS"] = als

    # Mini Flat BOX Speaker 2520-8R-1W (25.0 x 20.0 x 4.0 mm + 0.5 mm acoustic foam gasket)
    spk_raw = comp.build_speaker_2520box()
    spk_raw.exportStep(os.path.join(COMP_DIR, "speaker_2520box.step"))
    spk = spk_raw.copy()
    spk.translate(App.Vector(SPK_X_CTR, SPK_Y_CTR, SPK_Z_CTR))
    parts["Speaker_2520BOX_8R_1W"] = spk

    # 2.4 GHz FPC Adhesive Antenna (37.0 x 10.0 x 0.25 mm + 1.65 mm feedpoint solder bulge)
    ant_raw = comp.build_antenna_fpc_37x10()
    ant_raw.exportStep(os.path.join(COMP_DIR, "antenna_fpc_37x10.step"))
    ant = ant_raw.copy()
    ant.translate(App.Vector(ANT_X_CTR, CASE_D_BOT - BACK_THK - 0.25, ANT_Z_CTR))
    parts["Antenna_FPC_24G_37x10"] = ant

    # DIN 965 / ISO 7046-1 M2.5 x 6 mm Countersunk Screw (single reference component export for PLM)
    screw_raw = comp.build_screw_din965_m25x6()
    screw_raw.exportStep(os.path.join(COMP_DIR, "din965_m25x6.step"))
    screw_raw.exportStl(os.path.join(COMP_DIR, "din965_m25x6.stl"), 0.05)

    sen66_raw = comp.build_sen66()
    sen66_raw.exportStep(os.path.join(COMP_DIR, "sen66.step"))
    sen66 = sen66_raw.copy()
    sen66.translate(App.Vector(SEN66_X_CTR, CASE_D_BOT - BACK_THK - SEN66_SEAL_GAP - SEN66_D, SEN66_Z_CTR))
    parts["Sensirion_SEN66"] = sen66

    scap_raw = comp.build_supercap_phv5r4()
    scap_raw.exportStep(os.path.join(COMP_DIR, "eaton_phv5r4_supercap.step"))
    scap = scap_raw.copy()
    scap.translate(App.Vector(SCAP_X_CTR, SCAP_Y_CTR, SCAP_Z_CTR))
    parts["Supercap_Eaton_PHV5R4_2_5F"] = scap

    btn_pcb = make_box(BTN_PCB_X0, BTN_Y_CTR - BTN_PCB_D / 2.0, BTN_PCB_Z0, BTN_PCB_W, BTN_PCB_D, BTN_PCB_T)
    parts["Button_Daughterboard_PCB"] = btn_pcb
    sw_raw = comp.build_omron_b3fs()
    sw_raw.exportStep(os.path.join(COMP_DIR, "omron_b3fs_switch.step"))
    switches = []
    for bx in BTN_XS:
        s = sw_raw.copy()
        s.translate(App.Vector(bx, BTN_Y_CTR, BTN_PCB_Z0 + BTN_PCB_T))
        switches.append(s)
    parts["Tact_Switches_3x_Omron_B3FS"] = Part.makeCompound(switches)

    usbc_pcb = make_box(USBC_X - 7.5, CASE_D_BOT - BACK_THK - 19.0 + USBC_Y_SHIFT, USBC_Z - 1.68 - 1.6, 15.0, 18.5, 1.6)
    usbc_raw = comp.build_usbc_usb4105()
    usbc_raw.exportStep(os.path.join(COMP_DIR, "gct_usb4105_usbc.step"))
    usbc = usbc_raw.copy()
    usbc.translate(App.Vector(USBC_X, CASE_D_BOT - BACK_THK - 7.35 + USBC_Y_SHIFT, USBC_Z - 1.68))
    parts["USBC_Receptacle_GCT_USB4105"] = Part.makeCompound([usbc_pcb, usbc])

    feet = [
        make_rounded_rect_xy(FOOT_W, FOOT_D, FOOT_R, cx=fx, cy=FOOT_Y_CTR,
                             z0=-FOOT_THK, height=FOOT_THK - 0.02)
        for fx in FOOT_XS
    ]
    parts["Silicone_Feet_2x"] = Part.makeCompound(feet)

    # Bottom 1.5 mm compressible Poron/silicone cushion strip (modeled 1.25 mm compressed under MB bottom @ Z=8.02..9.27)
    bot_poron = make_box(-48.0, 7.2, FLOOR_T + 0.02, 96.0, 7.0, 1.25)
    parts["Bottom_Poron_Cushion"] = bot_poron

    return parts


def main():
    doc = App.newDocument(f"Piaf_Assembly_{REV}")
    print(f"Building Piaf {REV} ({CASE_W}x{CASE_H} mm, Slim Sides, Solid 7.2mm Base, 4x M2.5 0-Undercut CNC)...")

    body_cnc     = build_aluminum_body()
    body_print   = add_print_rev_text(body_cnc)
    body         = body_cnc
    midframe     = build_internal_midframe()
    backplate    = build_backplate()
    diffuser     = build_diffuser()
    sen66_gasket = build_sen66_gasket()
    btn_caps     = [build_button_cap(bx) for bx in BTN_XS]
    btn_single   = build_button_cap(0.0)
    internals    = build_internals()

    for name, shp in [("Body_CNC", body_cnc), ("Body_Print", body_print),
                      ("Midframe", midframe), ("Backplate", backplate),
                      ("Diffuser", diffuser), ("SEN66Gasket", sen66_gasket)]:
        n_sol = len(shp.Solids)
        print(f"  {name:12s}: valid={shp.isValid()}  solids={n_sol}  vol={shp.Volume/1000:.2f} cm3")
        assert shp.isValid(), f"{name} invalid!"
        assert n_sol == 1, f"{name} has {n_sol} disconnected solids!"

    checks = [
        ("CoverGlass vs Body",     internals["Cover_Glass_AG_0_7mm"], body),
        ("CoverGlass vs EInk",     internals["Cover_Glass_AG_0_7mm"], internals["EInk_4_26_GDEQ0426T82"]),
        ("EInk vs Diffuser",       internals["EInk_4_26_GDEQ0426T82"], diffuser),
        ("EInk vs Body",           internals["EInk_4_26_GDEQ0426T82"], body),
        ("EInk vs Midframe",       internals["EInk_4_26_GDEQ0426T82"], midframe),
        ("Motherboard vs Body",    internals["Integrated_Motherboard_PCB"], body),
        ("Motherboard vs Midframe",internals["Integrated_Motherboard_PCB"], midframe),
        ("Motherboard vs BtnPCB",  internals["Integrated_Motherboard_PCB"], internals["Button_Daughterboard_PCB"]),
        ("LEDs vs Diffuser",       internals["LED_Array_20x_SK6812MINIE"], diffuser),
        ("ESP32 vs Backplate",     internals["ESP32_S3_WROOM_1_N8R2"], backplate),
        ("Midframe vs Body",       midframe, body),
        ("SEN66 vs Body",          internals["Sensirion_SEN66"], body),
        ("SEN66 vs Midframe",      internals["Sensirion_SEN66"], midframe),
        ("SEN66 vs Gasket",        internals["Sensirion_SEN66"], sen66_gasket),
        ("Gasket vs Backplate",    sen66_gasket, backplate),
        ("Gasket vs Midframe",     sen66_gasket, midframe),
        ("Supercap vs Body",       internals["Supercap_Eaton_PHV5R4_2_5F"], body),
        ("Supercap vs Midframe",   internals["Supercap_Eaton_PHV5R4_2_5F"], midframe),
        ("USBC vs Body",           internals["USBC_Receptacle_GCT_USB4105"], body),
        ("USBC vs Midframe",       internals["USBC_Receptacle_GCT_USB4105"], midframe),
        ("USBC vs Backplate",      internals["USBC_Receptacle_GCT_USB4105"], backplate),
        ("VEML7700 vs Midframe",   internals["VEML7700_ALS"], midframe),
        ("VEML7700 vs Backplate",  internals["VEML7700_ALS"], backplate),
        ("Speaker vs Midframe",    internals["Speaker_2520BOX_8R_1W"], midframe),
        ("Speaker vs Backplate",   internals["Speaker_2520BOX_8R_1W"], backplate),
        ("Speaker vs Antenna",     internals["Speaker_2520BOX_8R_1W"], internals["Antenna_FPC_24G_37x10"]),
        ("Antenna vs Midframe",    internals["Antenna_FPC_24G_37x10"], midframe),
        ("Antenna vs Backplate",   internals["Antenna_FPC_24G_37x10"], backplate),
        ("Diffuser vs Body",       diffuser, body),
        ("Feet vs Body",           internals["Silicone_Feet_2x"], body),
        ("ButtonPCB vs Midframe",  internals["Button_Daughterboard_PCB"], midframe),
        ("ButtonPCB vs Backplate", internals["Button_Daughterboard_PCB"], backplate),
        ("Backplate vs Body",      backplate, body),
        ("Backplate vs Midframe",  backplate, midframe),
        ("Backplate vs Btn VIEW",  backplate, btn_caps[0]),
        ("Backplate vs Btn LIGHT", backplate, btn_caps[1]),
        ("Backplate vs Btn ACTION",backplate, btn_caps[2]),
    ]
    print(f"\n--- {REV} {len(checks)}-Pair B-Rep Interference Audit ---")
    for label, s1, s2 in checks:
        vol = s1.common(s2).Volume
        status = "OK (0.00 mm3)" if vol < 0.05 else f"INTERFERENCE ({vol:.2f} mm3)"
        print(f"  {label:25s}: {status}")

    all_objs = []
    def add_obj(name, shape):
        obj = doc.addObject("Part::Feature", name)
        obj.Shape = shape
        all_objs.append(obj)
        return obj

    add_obj("01_Body_Aluminum_CNC", body)
    add_obj("02_Backplate_PCABS_RF", backplate)
    add_obj("03_LED_Diffuser_PMMA", diffuser)
    add_obj("04_Button_VIEW_Silver", btn_caps[0])
    add_obj("05_Button_LIGHT_Silver", btn_caps[1])
    add_obj("06_Button_ACTION_Orange", btn_caps[2])
    add_obj("07_Internal_Midframe_PCABS", midframe)
    add_obj("08_SEN66_Gasket_Silicone", sen66_gasket)
    for name, shp in internals.items():
        add_obj(f"Int_{name}", shp)

    # Embed the ACTUAL KiCad 3D STEP PCBs (production V11 boards) in exact world coordinates for visual inspection
    pcb_exp_dir = os.path.join(os.path.dirname(BASE_DIR), "pcb", "exports")
    mb_step = os.path.join(pcb_exp_dir, "piaf_motherboard_3d.step")
    if os.path.exists(mb_step):
        real_mb = Part.read(mb_step)
        real_mb.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 90.0)
        real_mb.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 180.0)
        real_mb.translate(App.Vector(MB_X_MAX, MB_Y_LOCAL, MB_Z_TOP))
        real_mb.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), -TILT_DEG)
        add_obj("09_Real_KiCad_Motherboard", real_mb)
        mb_body_v = real_mb.common(body_cnc).Volume
        mb_mf_v = real_mb.common(midframe).Volume
        mb_body_d = real_mb.distToShape(body_cnc)[0] if mb_body_v < 0.001 else 0.0
        mb_mf_d = real_mb.distToShape(midframe)[0] if mb_mf_v < 0.001 else 0.0
        print(f"  Real_KiCad_MB vs Body    : {'OK' if mb_body_v < 0.05 else 'INTERFERENCE'} ({mb_body_v:.2f} mm3, gap={mb_body_d:.3f} mm)")
        print(f"  Real_KiCad_MB vs Midframe: {'OK' if mb_mf_v < 0.05 else 'INTERFERENCE'} ({mb_mf_v:.2f} mm3, gap={mb_mf_d:.3f} mm)")
    btn_step = os.path.join(pcb_exp_dir, "piaf_buttons_3d.step")
    if os.path.exists(btn_step):
        real_btn = Part.read(btn_step)
        real_btn.translate(App.Vector(BTN_PCB_X0, BTN_Y_CTR + BTN_PCB_D / 2.0, BTN_PCB_Z0))
        add_obj("10_Real_KiCad_Buttons_PCB", real_btn)
    usbc_step = os.path.join(pcb_exp_dir, "piaf_usbc_3d.step")
    if os.path.exists(usbc_step):
        real_usbc = Part.read(usbc_step)
        real_usbc.translate(App.Vector(USBC_X - 7.5, CASE_D_BOT - BACK_THK - 0.5 + USBC_Y_SHIFT, USBC_Z - 1.68 - 1.6))
        add_obj("11_Real_KiCad_USBC_PCB", real_usbc)

    doc.recompute()

    tag = f"piaf_{REV}"
    doc.saveAs(os.path.join(OUT_DIR, f"{tag}_assembly.FCStd"))
    doc.saveAs(os.path.join(BASE_DIR, "exports", "piaf_assembly.FCStd"))
    Part.export(all_objs, os.path.join(OUT_DIR, f"{tag}_full_assembly.step"))
    for stem, shp in [
        (f"{tag}_body_cnc", body_cnc),
        (f"{tag}_body_print", body_print),
        (f"{tag}_midframe_pcabs", midframe),
        (f"{tag}_backplate_pcabs", backplate),
        (f"{tag}_diffuser_pmma", diffuser),
        (f"{tag}_button_cap", btn_single),
        (f"{tag}_sen66_gasket_silicone", sen66_gasket),
    ]:
        shp.exportStep(os.path.join(OUT_DIR, f"{stem}.step"))
        shp.exportStl(os.path.join(OUT_DIR, f"{stem}.stl"), 0.05)

    # Export printable 3D Mock Components (for physical test-fitting inside the printed V11 case!)
    mock_dir = os.path.join(OUT_DIR, "mocks")
    os.makedirs(mock_dir, exist_ok=True)
    mock_mb = Part.makeCompound([
        internals["Integrated_Motherboard_PCB"],
        internals["ESP32_S3_WROOM_1_N8R2"],
        internals["LED_Array_20x_SK6812MINIE"],
    ])
    mock_btn = Part.makeCompound([
        internals["Button_Daughterboard_PCB"],
        internals["Tact_Switches_3x_Omron_B3FS"],
    ])
    for mstem, mshp in [
        (f"{tag}_mock_motherboard", mock_mb),
        (f"{tag}_mock_button_board", mock_btn),
        (f"{tag}_mock_supercap", internals["Supercap_Eaton_PHV5R4_2_5F"]),
        (f"{tag}_mock_usbc_board", internals["USBC_Receptacle_GCT_USB4105"]),
        (f"{tag}_mock_als_board", internals["VEML7700_ALS"]),
        (f"{tag}_mock_speaker", internals["Speaker_2520BOX_8R_1W"]),
        (f"{tag}_mock_antenna", internals["Antenna_FPC_24G_37x10"]),
    ]:
        mshp.exportStl(os.path.join(mock_dir, f"{mstem}.stl"), 0.05)

    feat_path = os.path.join(OUT_DIR, "features.json")
    with open(feat_path, "w", encoding="utf-8") as f:
        json.dump({"rev": REV, "features": CAD_FEATURES}, f, indent=2)
    print(f"  Exported {len(CAD_FEATURES)} named CAD features -> {feat_path}")

    # Single-source CAD transforms for PLM (buttons, M2.5 screws, silicone feet)
    import hashlib
    with open(os.path.abspath(__file__), "rb") as sf:
        script_sha256 = hashlib.sha256(sf.read()).hexdigest()
    screw_y = round(CASE_D_BOT - BACK_THK + 0.2, 3)
    foot_z  = round(-FOOT_THK / 2.0, 3)
    cad_transforms = {
        "rev": REV,
        "source": "cad/build_piaf_cad.py",
        "script_sha256": script_sha256,
        "instances": {
            "btn_cap_view":   {"position": [BTN_XS[0], 0.0, 0.0], "rotation": [0.0, 0.0, 0.0]},
            "btn_cap_light":  {"position": [BTN_XS[1], 0.0, 0.0], "rotation": [0.0, 0.0, 0.0]},
            "btn_cap_action": {"position": [BTN_XS[2], 0.0, 0.0], "rotation": [0.0, 0.0, 0.0]},
            "screw_bl":       {"position": [BOT_BOSS_XS[0], screw_y, BOT_BOSS_Z], "rotation": [0.0, 0.0, 0.0]},
            "screw_br":       {"position": [BOT_BOSS_XS[1], screw_y, BOT_BOSS_Z], "rotation": [0.0, 0.0, 0.0]},
            "screw_tl":       {"position": [TOP_BOSS_XS[0], screw_y, TOP_BOSS_Z], "rotation": [0.0, 0.0, 0.0]},
            "screw_tr":       {"position": [TOP_BOSS_XS[1], screw_y, TOP_BOSS_Z], "rotation": [0.0, 0.0, 0.0]},
            "foot_left":      {"position": [FOOT_XS[0], FOOT_Y_CTR, foot_z], "rotation": [0.0, 0.0, 0.0]},
            "foot_right":     {"position": [FOOT_XS[1], FOOT_Y_CTR, foot_z], "rotation": [0.0, 0.0, 0.0]},
        },
        "gaps": {
            "front_glass_bond":        0.15,
            "eink_to_pcb_bond":        round(MB_Y_LOCAL - (FRONT_T + GLASS_T + EINK_THK), 3),
            "sen66_backplate_seal":    round(SEN66_SEAL_GAP, 3),
            "pcb_to_midframe_eva":     0.75,
            "diffuser_light_seal_eva": 1.00,
        },
    }
    tf_path = os.path.join(OUT_DIR, "transforms.json")
    with open(tf_path, "w", encoding="utf-8") as f:
        json.dump(cad_transforms, f, indent=2)
    print(f"  Exported {len(cad_transforms['instances'])} single-source CAD transforms -> {tf_path}")

    print(f"\nALL {REV} VERSIONED CAD EXPORTS COMPLETED IN: {OUT_DIR}")


main()
