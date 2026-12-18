#!/usr/bin/env python3
"""
Piaf V11 — Unified 4-Layer JLCPCB Panel Builder (design review only)
==================================================================================
Combines the 3 routed 4-layer Piaf V11 boards onto ONE single 4-layer 1.6 mm FR-4
JLCPCB panel (JLC04161H-7628, ENIG, 100% single-sided F.Cu SMT):
  1. piaf_motherboard (104.5 x 67.6 mm, 4-layer, 5.5 x 7.8 mm top-right notch,
     20x SK6812MINI-E reverse-mount Edge.Cuts cutouts) — original RefDes
  2. piaf_buttons     (56.0 x  9.0 mm, 4-layer) — RefDes prefixed with B_
  3. piaf_usbc        (15.0 x 18.5 mm, 4-layer, rotated 90 deg CCW -> 18.5 x 15.0 mm) — prefixed U_

Panel dimensions: 104.5 x 104.6 mm
  - 8.0 mm top and bottom SMT carrier rails (Y = 0..8.0 and Y = 96.6..104.6)
  - 3.6 mm left/right vertical rail struts in the daughterboard row (flush with 3.6 mm tabs, zero CNC step jogs)
  - 4x Ø1.152 mm NPTH JLCPCB SMT tooling holes (4.0 mm from rail outer edges)
  - 3x asymmetrical optical fiducials (1.0 mm F.Cu pad + 2.0 mm mask opening, 4.0 mm >= 3.85 mm from edge)
  - >= 2.0 mm CNC routing slots + 3.6 mm breakaway mouse-bite tabs
    (4x Ø0.50 mm NPTH holes at 0.80 mm pitch -> 2.90 mm span, 0.30 mm drill wall, 0.35 mm margin inside tabs)

Run with KiCad 10 bundled Python:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 pcb/build_jlc_panel.py
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pcbnew

ROOT_DIR = Path(__file__).resolve().parent
PANEL_DIR = ROOT_DIR / "piaf_panel"
PANEL_PCB = PANEL_DIR / "piaf_panel.kicad_pcb"
PANEL_PRO = PANEL_DIR / "piaf_panel.kicad_pro"
PANEL_W = 104.5
RAIL_H = 8.0       # >= 7.0 mm so fiducials sit at 4.0 mm (>= 3.85 mm JLCPCB SMT min)
SLOT_W = 2.0
STRUT_W = 3.6      # Matches TAB_W = 3.6 mm exactly -> zero <1 mm CNC step jog!

MB_W = 104.5
MB_H = 67.6
MB_NOTCH_W = 5.5
MB_NOTCH_H = 7.8

DB_ROW_H = 15.0    # piaf_usbc rotated 90 deg CCW -> 18.5 x 15.0 mm

Y_TOP_RAIL_END = RAIL_H                              # 8.0
Y_MB_TOP = Y_TOP_RAIL_END + SLOT_W                   # 10.0
Y_MB_BOT = Y_MB_TOP + MB_H                           # 77.6
Y_DB_TOP = Y_MB_BOT + SLOT_W                         # 79.6
Y_DB_BOT = Y_DB_TOP + DB_ROW_H                       # 94.6
Y_BOT_RAIL_TOP = Y_DB_BOT + SLOT_W                   # 96.6
PANEL_H = round(Y_BOT_RAIL_TOP + RAIL_H, 4)          # 104.6

# Daughterboard placements (bottom-aligned to Y_DB_BOT = 94.6)
# Left strut: X = 0.0 .. 3.6, Right strut: X = 100.9 .. 104.5
# Slot left of buttons = 6.0 - 3.6 = 2.4 mm; slot right of als = 100.9 - 98.5 = 2.4 mm
BTNS_X, BTNS_Y, BTNS_W, BTNS_H = 6.0,  round(Y_DB_BOT - 9.0, 4),  56.0, 9.0   # Y = 85.6..94.6
USBC_X, USBC_Y, USBC_W, USBC_H = 64.0, Y_DB_TOP,                  18.5, 15.0  # Y = 79.6..94.6 (rotated +90 CCW)
ALS_X,  ALS_Y,  ALS_W,  ALS_H  = 84.5, round(Y_DB_BOT - 12.0, 4), 14.0, 12.0  # Y = 82.6..94.6

# Breakaway tab width & mouse-bite parameters (JLCPCB strict >= 0.30 mm drill-to-drill wall)
# 4x Ø0.50 mm @ 0.80 mm pitch -> centers span 2.40 mm, outer span 2.90 mm, 0.35 mm margin inside 3.60 mm tabs!
TAB_W = 3.6
MB_DRILL_DIA = 0.50
MB_PITCH = 0.80
MB_COUNT = 4

def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def pt(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm(x), mm(y))


def write_panel_project():
    PANEL_DIR.mkdir(parents=True, exist_ok=True)
    if any(PANEL_DIR.glob("*.lck")):
        raise RuntimeError("Close the KiCad project before regenerating it.")
    mb_pro = json.loads((ROOT_DIR / "piaf_motherboard" / "piaf_motherboard.kicad_pro").read_text("utf-8"))
    mb_pro["meta"]["filename"] = "piaf_panel.kicad_pro"
    mb_pro["board"]["design_settings"] = {
        "defaults": {
            "board_outline_line_width": 0.1,
            "copper_line_width": 0.2,
            "copper_text_size_h": 1.0,
            "copper_text_size_v": 1.0,
            "copper_text_thickness": 0.15,
            "silk_line_width": 0.15,
            "silk_text_size_h": 0.8,
            "silk_text_size_v": 0.8,
            "silk_text_thickness": 0.15,
        },
        "rules": {
            "min_clearance": 0.127,
            "min_copper_edge_clearance": 0.30,
            "min_hole_clearance": 0.20,
            "min_hole_to_hole": 0.30,
            "min_silk_clearance": 0.10,
            "min_through_hole_diameter": 0.20,
            "min_track_width": 0.127,
            "min_via_annular_width": 0.10,
            "min_via_diameter": 0.45,
            "solder_mask_clearance": 0.0,
            "solder_mask_min_width": 0.10,
        },
        "rule_severities": {
            "silk_over_copper": "warning",
            "silk_overlap": "warning",
            "silk_edge_clearance": "warning",
            "solder_mask_bridge": "error",
            "courtyards_overlap": "error",
            "missing_courtyard": "warning",
        },
        "drc_exclusions": [],
    }
    PANEL_PRO.write_text(json.dumps(mb_pro, indent=2) + "\n", encoding="utf-8")

    fp_lib_table = (
        "(fp_lib_table\n"
        "  (version 7)\n"
        '  (lib (name "Piaf_Custom")(type "KiCad")(uri "${KIPRJMOD}/../piaf_motherboard/libs/Piaf_Custom.pretty")(options "")(descr "Piaf custom LCSC footprints"))\n'
        '  (lib (name "Piaf_USBC")(type "KiCad")(uri "${KIPRJMOD}/../piaf_usbc/libs/Piaf_USBC.pretty")(options "")(descr "Piaf USB-C edge-trimmed HRO footprint"))\n'
        ")\n"
    )
    (PANEL_DIR / "fp-lib-table").write_text(fp_lib_table, encoding="utf-8")


def add_edge_polygon(board: pcbnew.BOARD, pts: List[Tuple[float, float]]):
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
            continue
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetWidth(mm(0.10))
        seg.SetStart(pt(x1, y1))
        seg.SetEnd(pt(x2, y2))
        board.Add(seg)


def add_edge_rect(board: pcbnew.BOARD, x1: float, y1: float, x2: float, y2: float):
    add_edge_polygon(board, [(x1, y1), (x2, y1), (x2, y2), (x1, y2)])


def make_mech_footprint(board: pcbnew.BOARD, ref: str, val: str, x: float, y: float) -> pcbnew.FOOTPRINT:
    fp = pcbnew.FOOTPRINT(board)
    fp.SetReference(ref)
    fp.SetValue(val)
    fp.Reference().SetVisible(False)
    fp.Value().SetVisible(False)
    fp.SetAttributes(pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_BOARD_ONLY)
    fp.SetPosition(pt(x, y))
    board.Add(fp)
    return fp


def add_courtyard_rect(fp: pcbnew.FOOTPRINT, cx: float, cy: float, hw: float, hh: float):
    """Add an F.CrtYd bounding rectangle to a panel mechanical footprint so strict DRC passes cleanly."""
    rect = pcbnew.PCB_SHAPE(fp)
    rect.SetShape(pcbnew.SHAPE_T_RECT)
    rect.SetLayer(pcbnew.F_CrtYd)
    rect.SetWidth(mm(0.05))
    rect.SetStart(pt(cx - hw, cy - hh))
    rect.SetEnd(pt(cx + hw, cy + hh))
    fp.Add(rect)


def add_npth_hole(board: pcbnew.BOARD, ref: str, x: float, y: float, drill_mm: float):
    fp = make_mech_footprint(board, ref, f"NPTH_{drill_mm:.3f}mm", x, y)
    pad = pcbnew.PAD(fp)
    pad.SetNumber("")
    pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.VECTOR2I(mm(drill_mm), mm(drill_mm)))
    pad.SetDrillSize(pcbnew.VECTOR2I(mm(drill_mm), mm(drill_mm)))
    pad.SetLayerSet(pad.UnplatedHoleMask())
    pad.SetPosition(pt(x, y))
    fp.Add(pad)
    r = drill_mm / 2.0 + 0.25
    add_courtyard_rect(fp, x, y, r, r)


def add_fiducial(board: pcbnew.BOARD, ref: str, x: float, y: float):
    """Standard JLCPCB optical fiducial: 1.0 mm F.Cu copper pad + 2.0 mm solder mask opening."""
    fp = make_mech_footprint(board, ref, "Fiducial_1mm_Mask2mm", x, y)
    pad = pcbnew.PAD(fp)
    pad.SetNumber("1")
    pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.VECTOR2I(mm(1.0), mm(1.0)))
    pad.SetLocalSolderMaskMargin(mm(0.5))  # 1.0 + 2*0.5 = 2.0 mm mask opening
    ls = pcbnew.LSET()
    ls.AddLayer(pcbnew.F_Cu)
    ls.AddLayer(pcbnew.F_Mask)
    pad.SetLayerSet(ls)
    pad.SetPosition(pt(x, y))
    fp.Add(pad)
    add_courtyard_rect(fp, x, y, 1.0, 1.0)


def add_mouse_bite_row(
    board: pcbnew.BOARD,
    tag: str,
    cx: float,
    cy: float,
    horizontal: bool = True,
    count: int = MB_COUNT,
    pitch: float = MB_PITCH,
    drill_mm: float = MB_DRILL_DIA,
):
    """Place a row of NPTH mouse-bite drills centered at (cx, cy)."""
    fp = make_mech_footprint(board, tag, f"MouseBite_{count}x{drill_mm:.2f}mm", cx, cy)
    half = (count - 1) / 2.0
    for i in range(count):
        off = (i - half) * pitch
        px = cx + off if horizontal else cx
        py = cy if horizontal else cy + off
        pad = pcbnew.PAD(fp)
        pad.SetNumber("")
        pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(pcbnew.VECTOR2I(mm(drill_mm), mm(drill_mm)))
        pad.SetDrillSize(pcbnew.VECTOR2I(mm(drill_mm), mm(drill_mm)))
        pad.SetLayerSet(pad.UnplatedHoleMask())
        pad.SetPosition(pt(px, py))
        fp.Add(pad)
    span_half = half * pitch + drill_mm / 2.0
    r_half = drill_mm / 2.0
    if horizontal:
        add_courtyard_rect(fp, cx, cy, span_half, r_half)
    else:
        add_courtyard_rect(fp, cx, cy, r_half, span_half)


def add_silk_label(board: pcbnew.BOARD, text: str, x: float, y: float, size: float = 1.2):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(pt(x, y))
    t.SetLayer(pcbnew.F_SilkS)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(0.18))
    board.Add(t)


def merge_subboard(
    panel: pcbnew.BOARD,
    panel_nets: Dict[str, pcbnew.NETINFO_ITEM],
    src_path: Path,
    ref_prefix: str,
    net_prefix: str,
    dx: float,
    dy: float,
    rot_ccw_deg: float = 0.0,
) -> int:
    """
    Merge all footprints, tracks, vias, zones (all 4 copper layers!), and non-Edge.Cuts
    drawings from src_path into panel, applying optional CCW rotation about (0,0)
    followed by translation (dx, dy).
    """
    src = pcbnew.LoadBoard(str(src_path))
    angle = pcbnew.EDA_ANGLE(rot_ccw_deg, pcbnew.DEGREES_T)
    origin = pcbnew.VECTOR2I(0, 0)
    offset = pt(dx, dy)

    def get_panel_net(src_netname: str) -> Optional[pcbnew.NETINFO_ITEM]:
        if not src_netname:
            return None
        new_name = f"{net_prefix}{src_netname}"
        if new_name not in panel_nets:
            ni = pcbnew.NETINFO_ITEM(panel, new_name)
            panel.Add(ni)
            panel_nets[new_name] = ni
        return panel_nets[new_name]

    def xform(item):
        if abs(rot_ccw_deg) > 1e-6:
            item.Rotate(origin, angle)
        item.Move(offset)

    # 1. Footprints
    fps = list(src.GetFootprints())
    for fp in fps:
        pad_net_names = [pad.GetNetname() for pad in fp.Pads()]
        src.Remove(fp)
        panel.Add(fp)
        xform(fp)
        if ref_prefix:
            fp.SetReference(f"{ref_prefix}{fp.GetReference()}")
        for pad, nname in zip(fp.Pads(), pad_net_names):
            ni = get_panel_net(nname)
            if ni is not None:
                pad.SetNet(ni)
            else:
                pad.SetNetCode(0)

    # 2. Tracks & Vias
    tracks = list(src.GetTracks())
    for tr in tracks:
        nname = tr.GetNetname()
        src.Remove(tr)
        panel.Add(tr)
        xform(tr)
        ni = get_panel_net(nname)
        if ni is not None:
            tr.SetNet(ni)

    # 3. Copper Zones (F.Cu, In1.Cu, In2.Cu, B.Cu)
    zones = list(src.Zones())
    for z in zones:
        nname = z.GetNetname()
        src.Remove(z)
        panel.Add(z)
        xform(z)
        ni = get_panel_net(nname)
        if ni is not None:
            z.SetNet(ni)

    # 4. Drawings (keep silkscreen/fab/etc., skip board-level Edge.Cuts since panel draws unified slots)
    drawings = list(src.GetDrawings())
    for d in drawings:
        if d.GetLayer() == pcbnew.Edge_Cuts:
            continue
        src.Remove(d)
        panel.Add(d)
        xform(d)

    return len(fps)


def build_panel_edge_cuts_and_mousebites(panel: pcbnew.BOARD):
    """
    Draw unified, 100% closed, CNC-routable (>= 2.0 mm channel, zero <1 mm step jogs)
    Edge.Cuts geometry and place 4x Ø0.50 mm @ 0.80 mm NPTH mouse-bite rows strictly
    inside every 3.60 mm breakaway tab (>= 0.35 mm margin on both sides, >= 0.30 mm drill wall,
    >= 2.0 mm from all LEDs/caps and >= 1.5 mm from all connectors).
    """
    # 1. Outer panel perimeter (single continuous closed polygon, 104.5 x 104.6 mm, TOP-RIGHT notch!)
    #    Top-right tab sits at X = [95.4 .. 99.0] (flush with notch X=99.0, width 3.60 mm)
    outer = [
        (0.0, 0.0),
        (PANEL_W, 0.0),
        (PANEL_W, Y_TOP_RAIL_END),                        # (104.5, 8.0)
        (PANEL_W - MB_NOTCH_W, Y_TOP_RAIL_END),           # (99.0, 8.0)  — flush with MB notch!
        (PANEL_W - MB_NOTCH_W, Y_MB_TOP + MB_NOTCH_H),    # (99.0, 17.8) — motherboard top-right notch
        (PANEL_W, Y_MB_TOP + MB_NOTCH_H),                 # (104.5, 17.8)
        (PANEL_W, PANEL_H),                               # (104.5, 104.6)
        (0.0, PANEL_H),                                   # (0.0, 104.6)
    ]
    add_edge_polygon(panel, outer)

    # 2. Top routing slot (between top rail Y=8.0 and motherboard Y=10.0)
    #    Tabs: X = [0.0..3.6] (MB_T1) and X = [95.4..99.0] (MB_T2).
    #    NO center tab in the LED1..LED20 row -> >= 1.75 mm to LED1, >= 2.70 mm to LED20, zero depanel stress on LEDs!
    add_edge_rect(panel, 3.6, Y_TOP_RAIL_END, 95.4, Y_MB_TOP)

    # 3. Daughterboard row interior routing slots (every channel >= 2.0 mm wide, ZERO <1 mm step jogs!)
    #    Left strut:  X = [0.0 .. 3.6] (flush with MB_M1 tab X = [0.0..3.6]!)
    #    Right strut: X = [100.9 .. 104.5] (flush with MB_M4 tab X = [100.9..104.5]!)
    #
    #    Tabs along MB bottom (Y=77.6):
    #      MB_M1: X = [0.0 .. 3.6]      (connects MB to left strut)
    #      MB_M2: X = [65.6 .. 69.2]    (connects MB to piaf_usbc top-left)
    #      MB_M3: X = [77.3 .. 80.9]    (connects MB to piaf_usbc top-right)
    #      MB_M4: X = [84.5 .. 88.1]    (connects MB to piaf_als top-left — 5.0 mm bridge, >3.2 mm from A_U1/A_C1/A_J1!)
    #      MB_M5: X = [100.9 .. 104.5]  (connects MB to right strut)
    #
    #    Tabs on piaf_buttons (X=6.0..62.0, Y=85.6..94.6):
    #      MB_B1: left edge X=6.0, Y=[88.3..91.9] (connects to left strut X=3.6, slot=2.4 mm)
    #      MB_B2: bottom edge Y=94.6, X=[22.7..26.3] (between B_SW1 & B_SW2, >2.5 mm clearance)
    #      MB_B3: bottom edge Y=94.6, X=[56.4..60.0] (supports right end near B_SW3, eliminates cantilever!)
    #
    #    Tabs on piaf_usbc (X=64.0..82.5, Y=79.6..94.6):
    #      MB_U1/U2: top edge Y=79.6, X=[65.6..69.2] & [77.3..80.9]
    #      MB_U3/U4: bottom edge Y=94.6, X=[65.6..69.2] & [77.3..80.9]
    #
    #    Tabs on piaf_als (X=84.5..98.5, Y=82.6..94.6):
    #      MB_A3: top edge Y=82.6, X=[84.5..88.1] (connects up to MB bottom Y=77.6 — >3.2 mm from A_U1/A_C1/A_J1!)
    #      MB_A1: bottom edge Y=94.6, X=[85.0..88.6] (>4.0 mm below A_C1/A_U1/A_J1!)
    #      MB_A2: bottom edge Y=94.6, X=[94.4..98.0] (>4.0 mm below A_J1!)

    # Slot C1: above piaf_buttons + upper-left of piaf_buttons (above MB_B1) + between buttons & usbc
    slot_c1 = [
        (3.6,  Y_MB_BOT),       # (3.6, 77.6) — straight vertical line down from left strut!
        (65.6, Y_MB_BOT),       # (65.6, 77.6)
        (65.6, Y_DB_TOP),       # (65.6, 79.6)
        (64.0, Y_DB_TOP),       # (64.0, 79.6)
        (64.0, Y_DB_BOT),       # (64.0, 94.6)
        (65.6, Y_DB_BOT),       # (65.6, 94.6)
        (65.6, Y_BOT_RAIL_TOP), # (65.6, 96.6)
        (60.0, Y_BOT_RAIL_TOP), # (60.0, 96.6) — right edge of MB_B3
        (60.0, Y_DB_BOT),       # (60.0, 94.6)
        (62.0, Y_DB_BOT),       # (62.0, 94.6)
        (62.0, BTNS_Y),         # (62.0, 85.6)
        (6.0,  BTNS_Y),         # (6.0, 85.6)
        (6.0,  88.3),           # (6.0, 88.3) — top edge of MB_B1
        (3.6,  88.3),           # (3.6, 88.3) — straight vertical left strut!
    ]
    add_edge_polygon(panel, slot_c1)

    # Slot C2: lower-left of piaf_buttons (below MB_B1 to MB_B2)
    slot_c2 = [
        (3.6,  91.9),           # (3.6, 91.9) — bottom edge of MB_B1
        (6.0,  91.9),           # (6.0, 91.9)
        (6.0,  Y_DB_BOT),       # (6.0, 94.6)
        (22.7, Y_DB_BOT),       # (22.7, 94.6) — left edge of MB_B2
        (22.7, Y_BOT_RAIL_TOP), # (22.7, 96.6)
        (3.6,  Y_BOT_RAIL_TOP), # (3.6, 96.6) — straight vertical left strut!
    ]
    add_edge_polygon(panel, slot_c2)

    # Slot C3: below piaf_buttons between MB_B2 and MB_B3
    add_edge_rect(panel, 26.3, Y_DB_BOT, 56.4, Y_BOT_RAIL_TOP)

    # Slot D1 & D2: above and below piaf_usbc between its two top/bottom tabs
    add_edge_rect(panel, 69.2, Y_MB_BOT, 77.3, Y_DB_TOP)
    add_edge_rect(panel, 69.2, Y_DB_BOT, 77.3, Y_BOT_RAIL_TOP)

    # Slot E1: open routing cavity right of piaf_usbc up to straight vertical right strut (3-design panel: no piaf_als!)
    slot_e1 = [
        (80.9,  Y_MB_BOT),       # (80.9, 77.6) — right edge of MB_M3
        (100.9, Y_MB_BOT),       # (100.9, 77.6) — straight vertical right strut!
        (100.9, Y_BOT_RAIL_TOP), # (100.9, 96.6)
        (80.9,  Y_BOT_RAIL_TOP), # (80.9, 96.6) — right edge of MB_U4
        (80.9,  Y_DB_BOT),       # (80.9, 94.6)
        (82.5,  Y_DB_BOT),       # (82.5, 94.6) — right edge of piaf_usbc
        (82.5,  Y_DB_TOP),       # (82.5, 79.6)
        (80.9,  Y_DB_TOP),       # (80.9, 79.6)
    ]
    add_edge_polygon(panel, slot_e1)

    # 4. Mouse-bite drill rows (4x Ø0.50 mm NPTH @ 0.80 mm pitch -> 2.90 mm outer span inside 3.60 mm tabs!)
    #    Placed 0.15 mm into the tab (outside the board copper edge) so boards snap cleanly flush!
    mb_specs = [
        # Motherboard top edge (Y=10.0 -> holes at Y=9.85)
        ("MB_T1", 1.80,   round(Y_MB_TOP - 0.15, 4), True),
        ("MB_T2", 97.20,  round(Y_MB_TOP - 0.15, 4), True),
        # Motherboard bottom edge (Y=77.6 -> holes at Y=77.75)
        ("MB_M1", 1.80,   round(Y_MB_BOT + 0.15, 4), True),
        ("MB_M2", 67.40,  round(Y_MB_BOT + 0.15, 4), True),
        ("MB_M3", 79.10,  round(Y_MB_BOT + 0.15, 4), True),
        ("MB_M5", 102.70, round(Y_MB_BOT + 0.15, 4), True),
        # piaf_usbc top edge (Y=79.6 -> 79.45) & bottom edge (Y=94.6 -> 94.75)
        ("MB_U1", 67.40,  round(Y_DB_TOP - 0.15, 4), True),
        ("MB_U2", 79.10,  round(Y_DB_TOP - 0.15, 4), True),
        ("MB_U3", 67.40,  round(Y_DB_BOT + 0.15, 4), True),
        ("MB_U4", 79.10,  round(Y_DB_BOT + 0.15, 4), True),
        # piaf_buttons left edge (X=6.0 -> 5.85) & bottom edge (Y=94.6 -> 94.75)
        ("MB_B1", 5.85,   90.10,                     False),
        ("MB_B2", 24.50,  round(Y_DB_BOT + 0.15, 4), True),
        ("MB_B3", 58.20,  round(Y_DB_BOT + 0.15, 4), True),
    ]
    for tag, cx, cy, horiz in mb_specs:
        add_mouse_bite_row(panel, tag, cx, cy, horizontal=horiz)

    # 5. 4x Ø1.152 mm NPTH JLCPCB standard SMT tooling holes (4.0 mm from outer rail edges)
    for idx, (tx, ty) in enumerate([
        (4.0, 4.0),
        (PANEL_W - 4.0, 4.0),
        (4.0, PANEL_H - 4.0),
        (PANEL_W - 4.0, PANEL_H - 4.0),
    ], start=1):
        add_npth_hole(panel, f"H_TOOL{idx}", tx, ty, 1.152)

    # 6. 3x Asymmetrical optical fiducials (1.0 mm F.Cu pad + 2.0 mm mask opening, 4.0 mm >= 3.85 mm from edge!)
    for idx, (fx, fy) in enumerate([
        (12.0, 4.0),
        (PANEL_W - 12.0, 4.0),
        (15.0, PANEL_H - 4.0),  # asymmetrical X!
    ], start=1):
        add_fiducial(panel, f"FID{idx}", fx, fy)

    # 7. Rail identification silkscreen
    add_silk_label(
        panel,
        f"PIAF V11 4-LAYER SMT PANEL ({PANEL_W:.1f} x {PANEL_H:.1f} mm) - SINGLE-SIDED F.Cu",
        52.25, 4.0, size=1.1,
    )
    add_silk_label(
        panel,
        "JLC04161H-7628 1.6mm FR4 ENIG | MB + BTNS(B_) + USBC(U_) (3 DESIGNS)",
        56.0, PANEL_H - 4.0, size=1.1,
    )


def inject_stackup_and_title_block(pcb_path: Path):
    """
    Inject real JLC04161H-7628 4-layer stackup (0.2104 / 1.065 / 0.2104 mm, 0.5 oz inner, ENIG)
    and (title_block (rev "V11") ...) into piaf_panel.kicad_pcb so piaf_panel-job.gbrjob
    is 100% accurate (no 'rev?', no 'Finish: None', no '-0.0').
    """
    txt = pcb_path.read_text("utf-8")

    # 1. Insert title_block right after (paper "...")
    title_block = (
        '\t(title_block\n'
        '\t\t(title "Piaf V11 Unified 4-Layer JLCPCB Panel (JLC04161H-7628)")\n'
        '\t\t(date "2026-12-04")\n'
        '\t\t(rev "V11")\n'
        '\t\t(company "Parakeet Labs")\n'
        '\t)\n'
    )
    if "(title_block" not in txt:
        txt = re.sub(r'(\(paper "[^"]*"\)\n)', r'\1' + title_block, txt, count=1)

    # 2. Insert JLC04161H-7628 stackup + mask/tenting settings inside (setup ...)
    stackup_block = (
        '\t\t(stackup\n'
        '\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))\n'
        '\t\t\t(layer "F.Paste" (type "Top Solder Paste"))\n'
        '\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))\n'
        '\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))\n'
        '\t\t\t(layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))\n'
        '\t\t\t(layer "In1.Cu" (type "copper") (thickness 0.0152))\n'
        '\t\t\t(layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))\n'
        '\t\t\t(layer "In2.Cu" (type "copper") (thickness 0.0152))\n'
        '\t\t\t(layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))\n'
        '\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))\n'
        '\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))\n'
        '\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))\n'
        '\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))\n'
        '\t\t\t(copper_finish "ENIG")\n'
        '\t\t\t(dielectric_constraints yes)\n'
        '\t\t)\n'
    )
    if "(stackup" not in txt:
        txt = txt.replace("\t(setup\n", "\t(setup\n" + stackup_block, 1)

    # Ensure pad_to_mask_clearance = 0, solder_mask_min_width = 0.1, tenting = yes
    txt = re.sub(r'\(pad_to_mask_clearance [0-9.\-]+\)', '(pad_to_mask_clearance 0)', txt)
    if "(solder_mask_min_width " in txt:
        txt = re.sub(r'\(solder_mask_min_width [0-9.\-]+\)', '(solder_mask_min_width 0.1)', txt)
    else:
        txt = txt.replace("(pad_to_mask_clearance 0)", "(pad_to_mask_clearance 0)\n\t\t(solder_mask_min_width 0.1)", 1)
    txt = re.sub(
        r'\(tenting\s*\(front [a-z]+\)\s*\(back [a-z]+\)\s*\)',
        '(tenting\n\t\t\t(front yes)\n\t\t\t(back yes)\n\t\t)',
        txt,
    )

    pcb_path.write_text(txt, encoding="utf-8")


# ============================================================================
# Assemble the three review boards
# ============================================================================

def main():
    write_panel_project()

    # Create fresh 4-layer 1.6 mm panel board
    panel = pcbnew.NewBoard(str(PANEL_PCB))
    ds = panel.GetDesignSettings()
    ds.SetCopperLayerCount(4)
    ds.SetBoardThickness(mm(1.6))
    # Set Aux / Drill-Place origin to bottom-left corner of panel (0, PANEL_H)
    ds.SetAuxOrigin(pt(0.0, PANEL_H))

    panel_nets: Dict[str, pcbnew.NETINFO_ITEM] = {}

    # 1. Merge piaf_motherboard (104.5 x 67.6 mm at X=0.0, Y=10.0, rot=0)
    n_mb = merge_subboard(
        panel, panel_nets,
        ROOT_DIR / "piaf_motherboard" / "piaf_motherboard.kicad_pcb",
        ref_prefix="", net_prefix="",
        dx=0.0, dy=Y_MB_TOP, rot_ccw_deg=0.0,
    )
    # 2. Merge piaf_buttons (56.0 x 9.0 mm at X=6.0, Y=85.6, rot=0)
    n_btn = merge_subboard(
        panel, panel_nets,
        ROOT_DIR / "piaf_buttons" / "piaf_buttons.kicad_pcb",
        ref_prefix="B_", net_prefix="B_",
        dx=BTNS_X, dy=BTNS_Y, rot_ccw_deg=0.0,
    )
    # 3. Merge piaf_usbc (15.0 x 18.5 mm rotated +90 deg CCW -> 18.5 x 15.0 mm at X=64.0, Y=79.6)
    n_usbc = merge_subboard(
        panel, panel_nets,
        ROOT_DIR / "piaf_usbc" / "piaf_usbc.kicad_pcb",
        ref_prefix="U_", net_prefix="U_",
        dx=USBC_X, dy=USBC_Y + USBC_H, rot_ccw_deg=90.0,
    )
    n_als = 0

    # 5. Add unified Edge.Cuts, mouse-bites, tooling holes, fiducials, rail silkscreen
    build_panel_edge_cuts_and_mousebites(panel)

    # 6. Save -> Inject JLC04161H-7628 stackup + title_block -> Reload -> Refill ALL zones -> Save
    pcbnew.SaveBoard(str(PANEL_PCB), panel)
    inject_stackup_and_title_block(PANEL_PCB)
    panel = pcbnew.LoadBoard(str(PANEL_PCB))
    pcbnew.ZONE_FILLER(panel).Fill(panel.Zones())
    pcbnew.SaveBoard(str(PANEL_PCB), panel)
    inject_stackup_and_title_block(PANEL_PCB)

    print(f"Built unified 4-layer panel -> {PANEL_PCB}")
    print(f"Panel size: {PANEL_W:.1f} x {PANEL_H:.1f} mm")
    print(f"Merged footprints: MB={n_mb}, BTNS={n_btn}, USBC={n_usbc}, ALS={n_als} (total={n_mb+n_btn+n_usbc+n_als})")


if __name__ == "__main__":
    main()
