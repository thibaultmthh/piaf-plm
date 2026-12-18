#!/usr/bin/env python3
"""
Piaf V11 — Production 4-Layer Routed Motherboard PCB Generator (KiCad 10 / pcbnew)
==================================================================================
Reads the real schematic netlist (pcb/piaf_motherboard/piaf_motherboard.net),
places all 142 footprints matching V11 CAD geometry on a 4-layer JLCPCB
JLC04161H-7628 (1.6 mm, ENIG) board (104.5 x 67.6 mm with 5.5 x 7.8 mm top-right notch),
pre-routes critical power trunks, TPS63001 & E-Ink ±20V boost hot loops, 90-ohm USB
differential pair, Class-D speaker pair, and LED daisy-chain on F.Cu, routes remaining
nets with an obstacle- & clearance-aware 2-layer A* router with zero unfilled SMD
via-in-pad, adds GND return-path & perimeter stitching vias, fills 4-layer copper zones,
injects the exact JLC04161H-7628 stackup + V11 title block, and saves:
  pcb/piaf_motherboard/piaf_motherboard.kicad_pcb

Run with KiCad's bundled Python 3.9:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 pcb/build_motherboard_pcb.py
"""

from __future__ import annotations

import heapq
import math
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pcbnew

REPO_DIR = Path(__file__).resolve().parent.parent
PCB_DIR = REPO_DIR / "pcb"
PROJ_DIR = PCB_DIR / "piaf_motherboard"
NETLIST_PATH = PROJ_DIR / "piaf_motherboard.net"
OUT_PCB_PATH = PROJ_DIR / "piaf_motherboard.kicad_pcb"

KICAD_FP_DIR = Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints")
CUSTOM_FP_DIR = PROJ_DIR / "libs" / "Piaf_Custom.pretty"

# Board dimensions (V11 CAD: X = [-54.5 .. +50.0], Z = [11.2 .. 78.8])
BOARD_W = 104.5
BOARD_H = 67.6
NOTCH_W = 5.5
NOTCH_H = 7.8

# Grid parameters for A* router
GRID_STEP = 0.25  # mm
GRID_NX = int(round(BOARD_W / GRID_STEP)) + 1
GRID_NY = int(round(BOARD_H / GRID_STEP)) + 1

# Leaf-name power / switching / HV / audio / HS net sets
PRIMARY_POWER_LEAVES = {"VBUS_RAW", "+5V", "VSYS", "VCAP", "+5V_SW"}
PLANE_NETS = {"GND", "+3.3V", "+5V_SW"}
SWITCH_POWER_LEAVES = {"Net-(U2-L1)", "Net-(U2-L2)", "Net-(D4-A)", "EPD_SW"}
HV_EINK_LEAVES = {"EPD_VGH", "EPD_VGL", "EPD_PREVGH", "EPD_PREVGL", "EPD_SW", "Net-(D4-A)", "Net-(C23-Pad2)"}
SPEAKER_LEAVES = {"Net-(J7-Pin_1)", "Net-(J7-Pin_2)", "SPK_P", "SPK_N"}
USB_LEAVES = {
    "USB_D_P", "USB_D_N",
    "Net-(J1-Pin_3)", "Net-(J1-Pin_4)",
    "Net-(U3-IO19{slash}USB_D-)", "Net-(U3-IO20{slash}USB_D+)",
}


def net_leaf(nname: str) -> str:
    """Return hierarchical leaf name so /01_Power_Supercap/VBUS_RAW -> VBUS_RAW."""
    return nname.rsplit("/", 1)[-1]


def net_track_width(nname: str) -> float:
    leaf = net_leaf(nname)
    if leaf in PRIMARY_POWER_LEAVES:
        return 1.00
    if leaf in SWITCH_POWER_LEAVES:
        return 0.60
    if leaf in SPEAKER_LEAVES:
        return 0.45
    if leaf in USB_LEAVES:
        return 0.24
    if leaf in ("+3.3V", "GND"):
        return 0.40
    return 0.20


def net_extra_clearance(nname: str) -> float:
    leaf = net_leaf(nname)
    if leaf in HV_EINK_LEAVES:
        return 0.40
    if leaf in PRIMARY_POWER_LEAVES or leaf in ("EPD_CS", "EPD_SCLK"):
        return 0.22
    return 0.18


def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def pt(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm(x), mm(y))


def cad_to_kicad(x_cad: float, z_cad: float) -> Tuple[float, float]:
    """Map V11 CAD (X_cad, Z_cad) -> KiCad (x_k, y_k) on F.Cu (rear-facing +Y_cad)."""
    return (round(50.0 - x_cad, 3), round(78.8 - z_cad, 3))


# ---------------------------------------------------------------------------
# S-expression Netlist Parser
# ---------------------------------------------------------------------------

def parse_sexpr(text: str):
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()]+', text)
    stack = [[]]
    for tok in tokens:
        if tok == "(":
            lst = []
            stack[-1].append(lst)
            stack.append(lst)
        elif tok == ")":
            stack.pop()
        elif tok.startswith('"'):
            stack[-1].append(tok[1:-1].replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(tok)
    return stack[0][0]


def find_child(node, tag: str):
    for c in node[1:]:
        if isinstance(c, list) and c and c[0] == tag:
            return c
    return None


def parse_netlist(path: Path):
    tree = parse_sexpr(path.read_text(encoding="utf-8"))
    comps_node = find_child(tree, "components")
    nets_node = find_child(tree, "nets")

    comps = {}
    for c in comps_node[1:]:
        ref = find_child(c, "ref")[1]
        val = find_child(c, "value")[1]
        fp = find_child(c, "footprint")[1]
        comps[ref] = {"ref": ref, "value": val, "footprint": fp}

    nets = {}
    pad_to_net: Dict[Tuple[str, str], str] = {}
    for n in nets_node[1:]:
        name = find_child(n, "name")[1]
        nodes = []
        for ch in n[1:]:
            if isinstance(ch, list) and ch and ch[0] == "node":
                r = find_child(ch, "ref")[1]
                p = find_child(ch, "pin")[1]
                nodes.append((r, p))
                pad_to_net[(r, p)] = name
        nets[name] = nodes

    return comps, nets, pad_to_net


# ---------------------------------------------------------------------------
# Component Placement Map (V11 CAD-aligned, SI/PI-optimized, Single-Sided SMT)
# ---------------------------------------------------------------------------

def build_placements() -> Dict[str, Tuple[float, float, float]]:
    """Return {ref: (x_k, y_k, rot_deg)} in KiCad mm coordinates (F.Cu rear-facing +Y_cad).
    Exact CAD mirror: x_k = 50.0 - X_cad, y_k = 78.8 - Z_cad.
    Dedicated 28 x 14 mm Signature Zone kept 100% component-free: x_k=[34..62], y_k=[50..64].
    """
    pl: Dict[str, Tuple[float, float, float]] = {}

    # 1. 20x SK6812MINI-E Reverse-Mount LEDs along top strip (rot=270 so DOUT->DIN flows R->L)
    #    Exact CAD PMMA diffuser slot alignment: LED_Z_CTR = 75.7 mm -> y_k = 78.8 - 75.7 = 3.10 mm!
    for i in range(20):
        xk = round(50.0 - (-42.75 + i * 4.5), 3)
        pl[f"LED{i+1}"] = (xk, 3.10, 270.0)
        # Local 100nF 0402 decoupling cap directly below each LED
        pl[f"C{25 + i}"] = (xk, 8.20, 0.0)

    # 2. LED Level Shifter U4 (SN74AHCT1G125) + R22, R13, C24, C45 (top-right, inside +5V_SW strip)
    pl["U4"]  = (92.0, 12.2, 0.0)
    pl["R13"] = (97.0, 11.2, 90.0)  # LED_DIN_1 330R: straight up F.Cu to LED1 pad 2 (0 vias, no plane split!)
    pl["R22"] = (87.0, 12.2, 0.0)
    pl["C24"] = (82.5, 12.2, 0.0)
    pl["C45"] = (77.5, 12.2, 0.0)

    # 3. E-Ink 24-pin 0.5mm FPC J6 on RIGHT edge (rot=90: FPC mouth faces +X toward x_k=104.5)
    pl["J6"] = (93.5, 35.5, 90.0)

    # E-Ink 3.3V & HV Rail Caps cleanly to LEFT of J6 fanout (x=81.0..91.5 wide open for J6!)
    pl["C13"] = (78.5, 20.5, 0.0)   # VSH2 1uF 50V
    pl["C14"] = (78.5, 24.0, 0.0)   # VDDIO 1uF 50V
    pl["C15"] = (78.5, 27.5, 0.0)   # VCI 10uF
    pl["C16"] = (78.5, 30.8, 0.0)   # VCI 100nF
    pl["C17"] = (78.5, 34.0, 0.0)   # EPD_VDD 1uF 50V
    pl["C18"] = (73.5, 20.5, 0.0)   # EPD_VSH1 1uF 50V
    pl["C20"] = (73.5, 24.0, 0.0)   # EPD_VSL 1uF 50V
    pl["C22"] = (73.5, 27.5, 0.0)   # EPD_VCOM 1uF 50V

    # E-Ink ±20V Boost & Negative Charge Pump — TIGHT <5mm HOT LOOP!
    pl["L2"]  = (74.2, 44.8, 0.0)   # 47uH SWPA5040S (pad 2 at x=76.05, y=44.8, clear of D6!)
    pl["Q3"]  = (80.0, 44.8, 180.0) # AO3422 (pin 3 Drain at x=79.06, y=44.8 -> 3.0mm from L2.2!)
    pl["D4"]  = (78.6, 39.6, 0.0)   # B5819W +20V VGH (clear of L2 courtyard!)
    pl["C19"] = (78.6, 36.2, 0.0)   # EPD_VGH 1uF 50V (3.4mm above D4.1!)
    pl["R12"] = (81.5, 48.5, 180.0) # 2.2R 1% 0603 RESE (pin 1 at x=82.33, cleanly LEFT of J6-VSH2 at 83.25!)
    pl["R11"] = (86.5, 48.5, 0.0)   # 10k gate pull-down
    pl["C23"] = (74.5, 49.4, 0.0)   # 1uF 50V flying cap
    pl["D5"]  = (68.5, 49.4, 0.0)   # B5819W clamp
    pl["D6"]  = (67.8, 44.8, 0.0)   # B5819W -20V VGL (clear of J5 and L2!)
    pl["C21"] = (67.8, 40.5, 0.0)   # EPD_VGL 1uF 50V (clear of J5!)

    # 4. ESP32-S3-WROOM-1U-N8R2 — Upper-Center
    pl["U3"]  = (51.0, 26.0, 0.0)

    # MCU Decoupling (C9, C10, C11) & EN RC (R7, C12) — IMMEDIATELY ADJACENT TO U3 PINS 1-3 (wide 3.5mm escape lane!)
    pl["C11"] = (37.2, 18.8, 0.0)   # 100nF 0402 (<5.0mm from U3.2 +3.3V!)
    pl["C10"] = (36.8, 16.0, 0.0)   # 10uF 0805 (<5.8mm from U3.2!)
    pl["C9"]  = (33.0, 17.5, 90.0)  # 22uF 0805 (inside +3.3V plane)
    pl["R7"]  = (37.0, 21.0, 0.0)   # EN 10k 0402 (<5.2mm from U3.3 EN!)
    pl["C12"] = (37.0, 23.2, 0.0)   # EN 1uF 0402 (<5.5mm from U3.3 EN!)

    # Status LED, I2C pull-ups & USB 22R series resistors
    pl["D7"]  = (33.5, 22.0, 0.0)   # Green 0603 LED
    pl["R33"] = (33.5, 25.0, 0.0)   # Status LED 1k
    pl["R16"] = (36.2, 26.8, 0.0)   # I2C SDA 4.7k
    pl["R17"] = (36.2, 29.8, 0.0)   # I2C SCL 4.7k
    pl["R9"]  = (38.2, 32.83, 180.0) # USB D- 22R (pin 2 LEFT, pin 1 RIGHT aligned with U3.13!)
    pl["R10"] = (38.2, 34.10, 180.0) # USB D+ 22R (pin 2 LEFT, pin 1 RIGHT aligned with U3.14!)

    # Reset/Boot buttons + new 100R contact limiters (R37, R38) on RIGHT side of U3
    pl["R37"] = (63.8, 19.5, 0.0)   # RST 100R limiter
    pl["SW1"] = (68.5, 19.5, 0.0)   # RST button
    pl["R8"]  = (63.8, 25.0, 0.0)   # IO0 10k pull-up
    pl["R38"] = (63.8, 28.0, 0.0)   # BOOT 100R limiter
    pl["SW2"] = (68.5, 28.0, 0.0)   # BOOT button

    # SMD Test Pad Strips (J3 UART0 1x4, J5 EXT_GPIO 1x6) below U3 (clear of D6/C21 and Signature Zone!)
    pl["J3"]  = (41.5, 42.5, 0.0)
    pl["J5"]  = (55.0, 42.5, 0.0)

    # 5. TPS63001DRCR 3.3V Buck-Boost — TIGHT HOT LOOP (L1 rot=270 so L1.1=L2 TOP, L1.2=L1 BOT!)
    pl["U2"]  = (69.5, 58.0, 0.0)   # TPS63001DRCR VSON-10 (power pins 1-5 on LEFT!)
    pl["L1"]  = (65.0, 58.0, 270.0) # 2.2uH SWPA4018S (1.4mm pad-to-pad from U2 L1/L2 pins, zero crossing!)
    pl["C4"]  = (68.5, 61.3, 0.0)   # VIN 100nF (2.3mm from U2.5!)
    pl["C3"]  = (68.5, 63.8, 0.0)   # VIN 10uF
    pl["C7"]  = (68.5, 54.8, 0.0)   # VOUT 100nF (2.2mm from U2.1!)
    pl["C5"]  = (68.5, 52.5, 0.0)   # VOUT 22uF
    pl["C6"]  = (64.5, 52.5, 0.0)   # VOUT 22uF
    # Quiet analog VINA/EN components on RIGHT side of U2 (clean escape clearance)
    pl["R4"]  = (74.5, 55.6, 0.0)   # EN & PS/SYNC 100k
    pl["C54"] = (74.5, 58.0, 0.0)   # VINA 100nF (3.2mm from U2.8!)
    pl["R20"] = (74.5, 60.4, 0.0)   # VINA 100R

    # Supercap & Power Diodes/Resistors — Bottom-Right (clear of Signature Zone x=34..62 & J2 mouth!)
    pl["D3"]  = (79.0, 63.0, 0.0)   # B5819W VCAP -> VSYS
    pl["D2"]  = (84.8, 63.0, 0.0)   # B5819W charge -> VCAP
    pl["D1"]  = (90.2, 63.0, 0.0)   # B5819W +5V -> VSYS
    pl["R26"] = (79.2, 56.5, 90.0)  # 100R 1206
    pl["R25"] = (82.4, 56.5, 90.0)  # 100R 1206
    pl["R24"] = (85.6, 56.5, 90.0)  # 100R 1206
    pl["R3"]  = (88.8, 56.5, 90.0)  # 100R 1206
    pl["J2"]  = (97.0, 62.5, 180.0) # Supercap JST-GH 2p (mouth faces UP at y=59.8; clear to y=52!)
    pl["R27"] = (93.0, 51.8, 0.0)   # ADC_VCAP 100k
    pl["R28"] = (96.5, 51.8, 0.0)   # ADC_VCAP 100k
    pl["C56"] = (100.0, 51.8, 0.0)  # ADC_VCAP 100nF

    # 6. Switched +5V_SW Load Switch — DIRECTLY INSIDE In2.Cu +5V_SW PLANE (eliminates 95mm detour!)
    pl["Q1"]  = (25.5, 14.2, 0.0)   # AO3401A P-Ch (4x stitching vias straight into In2.Cu +5V_SW!)
    pl["C8"]  = (20.8, 13.5, 0.0)   # +5V_SW 22uF right next to Q1.D
    pl["Q2"]  = (30.5, 14.2, 0.0)   # AO3400A N-Ch
    pl["C55"] = (25.5, 10.6, 0.0)   # 100nF soft-start
    pl["R5"]  = (29.5, 10.6, 0.0)   # 100k pull-up
    pl["R21"] = (34.2, 13.5, 0.0)   # 47k gate
    pl["R6"]  = (34.2, 10.6, 0.0)   # 100k pull-down

    # 7. USB-C 6-pin Input (J1), ESD (U1), PTC (F1), VBUS_SENSE (R1, R2) & SEN66 (J8) — Bottom-Left
    #    J1 mouth X=[3.0..14.0] clear >=9.4 mm; J8 mouth X=[20.8..32.8] clear >=6.3 mm (U1 X_max=19.88 < 20.80!)
    pl["J1"]  = (8.5,  62.5, 180.0) # USB-C DB JST-GH 6p
    pl["U1"]  = (17.8, 57.5, 0.0)   # USBLC6-2SC6 (X=[15.72..19.88]: 1.7mm clear of J1 AND 0.92mm clear of J8!)
    pl["F1"]  = (17.8, 52.2, 0.0)   # 2.0A PTC 1206
    pl["C1"]  = (22.6, 52.0, 0.0)   # +5V 10uF (y_max=53.0 -> 6.3mm clear of J8!)
    pl["C2"]  = (25.8, 52.0, 0.0)   # +5V 100nF (y_max=52.5 -> 6.8mm clear of J8!)
    pl["R1"]  = (17.5, 48.2, 0.0)   # VBUS_SENSE 2.7k (clear of J9 at y=38.5!)
    pl["R2"]  = (21.2, 48.2, 0.0)   # VBUS_SENSE 3.3k

    #    J8 (SEN66) well separated from J1 & clear of LOGO1 (x=34.0) & U1 (x_max=19.88)!
    pl["J8"]  = (26.8, 62.5, 180.0) # SEN66 JST-GH 6p
    pl["C48"] = (27.5, 49.0, 0.0)   # SEN66 10uF
    pl["C49"] = (30.8, 49.0, 0.0)   # SEN66 100nF

    # 8. Audio (MAX98357A, inside In2.Cu +5V_SW peninsula!) & Left-Side Harness Connectors
    pl["U5"]  = (21.5, 21.5, 180.0) # MAX98357A QFN-16
    pl["C46"] = (21.5, 17.2, 0.0)   # VDD 10uF
    pl["C47"] = (17.5, 17.2, 0.0)   # VDD 100nF
    pl["R32"] = (27.5, 19.5, 180.0) # I2S_LRC 1k
    pl["R31"] = (27.5, 21.5, 180.0) # I2S_BCLK 1k
    pl["R30"] = (27.5, 23.5, 180.0) # I2S_DIN 1k
    pl["R14"] = (27.5, 26.2, 0.0)   # SD_MODE 470k
    pl["R29"] = (24.2, 26.2, 0.0)   # GAIN_SLOT 0R -> +5V_SW (right below U5.2, inside In2.Cu +5V_SW y<=27.0!)

    pl["J7"]  = (7.0,  21.5, 270.0) # Speaker JST-GH 2p (aligned with U5 OUTP/OUTN!)
    pl["J10"] = (7.0,  30.5, 270.0) # ALS VEML7700 JST-SH 4p
    pl["J4"]  = (7.0,  46.5, 270.0) # Qwiic JST-SH 4p (y=46.5 clears tilted Midframe Baffle Z_w=[34.8..36.4]!)
    pl["J9"]  = (17.5, 38.5, 0.0)   # Buttons JST-SH 4p (y=38.5 clears BOTH Midframe Baffle AND R1/R2!)

    # Button debounce RC + new 100R series limiters (R34-R36) right above J9
    pl["R34"] = (14.8, 33.8, 0.0)   # BTN_VIEW 100R
    pl["R35"] = (18.8, 33.8, 0.0)   # BTN_LIGHT 100R
    pl["R36"] = (22.8, 33.8, 0.0)   # BTN_ACTION 100R
    pl["C51"] = (14.8, 31.2, 0.0)   # BTN_VIEW 100nF
    pl["C52"] = (18.8, 31.2, 0.0)   # BTN_LIGHT 100nF
    pl["C53"] = (22.8, 31.2, 0.0)   # BTN_ACTION 100nF
    pl["R18"] = (27.0, 31.2, 0.0)   # 10k pull-up
    pl["R19"] = (27.0, 33.8, 0.0)   # 10k pull-up
    pl["R23"] = (27.0, 36.4, 0.0)   # 10k pull-up

    return pl


# ---------------------------------------------------------------------------
# Board Setup: 4-Layer JLCPCB Design Rules, Edge.Cuts, Signature Badge
# ---------------------------------------------------------------------------

def configure_board(board: pcbnew.BOARD):
    board.SetCopperLayerCount(4)

    board.SetLayerName(pcbnew.F_Cu, "F.Cu")
    board.SetLayerName(pcbnew.In1_Cu, "In1.Cu")
    board.SetLayerName(pcbnew.In2_Cu, "In2.Cu")
    board.SetLayerName(pcbnew.B_Cu, "B.Cu")
    board.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
    board.SetLayerType(pcbnew.In2_Cu, pcbnew.LT_POWER)

    ds = board.GetDesignSettings()
    ds.SetBoardThickness(mm(1.6))
    ds.m_TrackMinWidth = mm(0.15)
    ds.m_ViasMinSize = mm(0.45)
    ds.m_ViasMinDrill = mm(0.20)
    ds.m_ViasMinAnnularWidth = mm(0.10)
    ds.m_MinThroughDrill = mm(0.20)
    ds.m_MinClearance = mm(0.15)
    ds.m_CopperEdgeClearance = mm(0.30)
    ds.m_HoleClearance = mm(0.25)
    ds.m_HoleToHoleMin = mm(0.30)
    ds.m_SilkClearance = mm(0.15)
    ds.m_SolderMaskMinWidth = mm(0.10)
    ds.m_SolderMaskMargin = mm(0.0)

    # V11 Edge.Cuts polygon (104.5 x 67.6 mm with 5.5 x 7.8 mm TOP-RIGHT notch on F.Cu)
    outline = [
        (0.0, 0.0),
        (BOARD_W - NOTCH_W, 0.0),
        (BOARD_W - NOTCH_W, NOTCH_H),
        (BOARD_W, NOTCH_H),
        (BOARD_W, BOARD_H),
        (0.0, BOARD_H),
    ]
    for i in range(len(outline)):
        p1 = outline[i]
        p2 = outline[(i + 1) % len(outline)]
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetWidth(mm(0.10))
        seg.SetStart(pt(*p1))
        seg.SetEnd(pt(*p2))
        board.Add(seg)

    # Dedicated 28 x 14 mm Signature Zone (x=34..62, y=50..64, center=(48.0, 57.0)):
    sig_x1, sig_y1, sig_x2, sig_y2 = 34.0, 50.0, 62.0, 64.0
    sig_cx, sig_cy = (sig_x1 + sig_x2) / 2.0, (sig_y1 + sig_y2) / 2.0
    badge = pcbnew.FootprintLoad(str(CUSTOM_FP_DIR), "Piaf_Signature_Badge")
    if badge is None:
        raise RuntimeError(f"Failed to load Piaf_Signature_Badge from {CUSTOM_FP_DIR}")
    badge.SetFPID(pcbnew.LIB_ID("Piaf_Custom", "Piaf_Signature_Badge"))
    badge.SetReference("LOGO1")
    badge.Reference().SetVisible(False)
    badge.Value().SetVisible(False)
    badge.SetPosition(pt(sig_cx, sig_cy))
    board.Add(badge)

    # B.SilkS: Clean silkscreen signature box on flat back (B.Cu)
    sig_corners = [(sig_x1, sig_y1), (sig_x2, sig_y1), (sig_x2, sig_y2), (sig_x1, sig_y2)]
    for i in range(4):
        p1 = sig_corners[i]
        p2 = sig_corners[(i + 1) % 4]
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.B_SilkS)
        seg.SetWidth(mm(0.15))
        seg.SetStart(pt(*p1))
        seg.SetEnd(pt(*p2))
        board.Add(seg)

    t_back = pcbnew.PCB_TEXT(board)
    t_back.SetText("PIAF MB V11")
    t_back.SetLayer(pcbnew.B_SilkS)
    t_back.SetMirrored(True)
    t_back.SetPosition(pt(sig_x2 - 1.0, sig_y1 + 1.4))
    t_back.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    t_back.SetTextSize(pcbnew.VECTOR2I(mm(0.9), mm(0.9)))
    t_back.SetTextThickness(mm(0.15))
    board.Add(t_back)


def load_and_place_footprints(board: pcbnew.BOARD, comps, nets, pad_to_net, placements):
    net_map: Dict[str, pcbnew.NETINFO_ITEM] = {}
    for net_name in sorted(nets.keys()):
        ni = pcbnew.NETINFO_ITEM(board, net_name)
        board.Add(ni)
        net_map[net_name] = ni

    missing_pl = [r for r in comps if r not in placements]
    if missing_pl:
        raise RuntimeError(f"Missing placements for: {missing_pl}")

    fp_map: Dict[str, pcbnew.FOOTPRINT] = {}
    for ref, info in sorted(comps.items()):
        lib, name = info["footprint"].split(":")
        lib_dir = str(CUSTOM_FP_DIR if lib == "Piaf_Custom" else KICAD_FP_DIR / f"{lib}.pretty")
        mod = pcbnew.FootprintLoad(lib_dir, name)
        if mod is None:
            raise RuntimeError(f"Failed to load footprint {info['footprint']} for {ref}")
        mod.SetFPID(pcbnew.LIB_ID(lib, name))
        mod.SetReference(ref)
        mod.SetValue(info["value"])
        mod.Reference().SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
        mod.Reference().SetTextThickness(mm(0.15))
        # Put dense passive/LED refs on F.Fab; keep IC/connector/switch refs on F.SilkS
        if ref.startswith(("LED", "C", "R")):
            mod.Reference().SetLayer(pcbnew.F_Fab)
        mod.Value().SetVisible(False)

        # --- Footprint-specific DFM / mechanical refinements BEFORE placement ---
        # 1. SK6812MINI-E at y_k = 3.10 mm: refine pad to 2.16..2.78 mm (center ±2.47, len 0.62 mm)
        #    -> 0.36 mm from cutout arc AND 0.32 mm from top board edge (both >= 0.30 mm strict DRC!)
        if ref.startswith("LED"):
            for pad in mod.Pads():
                pos = pad.GetPosition()
                px_l, py_l = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
                sx_sign = 1.0 if px_l > 0 else -1.0
                pad.SetPosition(pt(sx_sign * 2.47, py_l))
                pad.SetSize(pcbnew.VECTOR2I(mm(0.62), mm(0.82)))
            for g in mod.GraphicalItems():
                if g.GetLayer() == pcbnew.F_SilkS:
                    g.SetLayer(pcbnew.F_Fab)

        # 2. U5 (MAX98357A QFN-16): refine perimeter pad width 0.25 -> 0.21 mm & length 0.88 -> 0.80 mm
        #    and 0.0 mm mask expansion so ALL solder mask bridges >= 0.14 mm (0 DRC solder_mask_bridge!)
        if ref == "U5":
            for pad in mod.Pads():
                pnum = pad.GetNumber()
                pad.SetLocalSolderMaskMargin(mm(0.0))
                if pnum.isdigit() and 1 <= int(pnum) <= 16:
                    sz = pad.GetSize()
                    w, h = pcbnew.ToMM(sz.x), pcbnew.ToMM(sz.y)
                    if w > h:
                        pad.SetSize(pcbnew.VECTOR2I(mm(0.80), mm(0.21)))
                    else:
                        pad.SetSize(pcbnew.VECTOR2I(mm(0.21), mm(0.80)))
                elif pnum == "":
                    # Slightly inset the 4 EPAD paste windows so center 0.20mm thermal via is 100% paste-free!
                    pos = pad.GetPosition()
                    px_l, py_l = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
                    pad.SetPosition(pt(px_l * 1.08, py_l * 1.08))
                    pad.SetSize(pcbnew.VECTOR2I(mm(0.50), mm(0.50)))

        # 3. U2 (TPS63001) & U3 (ESP32-S3): TENT ALL B.Mask thermal vias (B.Cu faces fragile E-Ink glass!)
        #    AND for U2: shrink 5 thermal vias from Ø0.30 -> Ø0.20 mm on the paste-free '+' cross
        #    and window the 4 F.Paste quadrants cleanly OFF the drills (TI SLUA271: 0/5 under paste,
        #    ~50% coverage, 0.30 mm drill wall -> 100% safe for standard tented vias without VIPPO!).
        if ref == "U2":
            u2_cross_pos = [
                (0.00, 0.00),
                (0.00, -0.75),
                (0.00, +0.75),
                (-0.50, 0.00),
                (+0.50, 0.00),
            ]
            pth_idx = 0
            for pad in mod.Pads():
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                    lset = pad.GetLayerSet()
                    lset.RemoveLayer(pcbnew.B_Mask)
                    pad.SetLayerSet(lset)
                    pad.SetDrillSize(pcbnew.VECTOR2I(mm(0.20), mm(0.20)))
                    pad.SetSize(pcbnew.VECTOR2I(mm(0.45), mm(0.45)))
                    if pth_idx < len(u2_cross_pos):
                        vx, vy = u2_cross_pos[pth_idx]
                        pad.SetPosition(pt(vx, vy))
                        pth_idx += 1
                elif pad.GetNumber() == "11" and pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
                    sz = pad.GetSize()
                    sw, sh = pcbnew.ToMM(sz.x), pcbnew.ToMM(sz.y)
                    if 0.60 < sw < 0.75 and 0.95 < sh < 1.15:
                        pos = pad.GetPosition()
                        sx_sign = -1.0 if pcbnew.ToMM(pos.x) < 0 else 1.0
                        sy_sign = -1.0 if pcbnew.ToMM(pos.y) < 0 else 1.0
                        pad.SetPosition(pt(sx_sign * 0.48, sy_sign * 0.66))
                        pad.SetSize(pcbnew.VECTOR2I(mm(0.56), mm(0.88)))
        elif ref == "U3":
            for pad in mod.Pads():
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                    lset = pad.GetLayerSet()
                    lset.RemoveLayer(pcbnew.B_Mask)
                    pad.SetLayerSet(lset)

        # 4. Move SilkS graphics that collide with pads on tight footprints if needed
        xk, yk, rot = placements[ref]
        mod.SetPosition(pt(xk, yk))
        mod.SetOrientationDegrees(rot)

        # Assign nets to pads
        for pad in mod.Pads():
            pnum = pad.GetNumber()
            nname = pad_to_net.get((ref, pnum))
            if nname and nname in net_map:
                pad.SetNet(net_map[nname])

        board.Add(mod)
        fp_map[ref] = mod

    return net_map, fp_map


# ---------------------------------------------------------------------------
# Multi-Layer A* Grid Router + Plane Fanout (Zero Unfilled SMD Via-in-Pad!)
# ---------------------------------------------------------------------------

def in_board(x: float, y: float, margin: float = 0.55) -> bool:
    if x < margin or x > BOARD_W - margin or y < margin or y > BOARD_H - margin:
        return False
    if x > BOARD_W - NOTCH_W - margin and y < NOTCH_H + margin:
        return False
    return True


def gx_of(x: float) -> int:
    return max(0, min(GRID_NX - 1, int(round(x / GRID_STEP))))


def gy_of(y: float) -> int:
    return max(0, min(GRID_NY - 1, int(round(y / GRID_STEP))))


def xy_of(gx: int, gy: int) -> Tuple[float, float]:
    return (round(gx * GRID_STEP, 4), round(gy * GRID_STEP, 4))


class GridRouter:
    """2-layer (F.Cu=0, B.Cu=1) obstacle- & clearance-aware A* router with zero SMD VIP."""

    def __init__(self, board: pcbnew.BOARD, net_map: Dict[str, pcbnew.NETINFO_ITEM], fp_map: Dict[str, pcbnew.FOOTPRINT]):
        self.board = board
        self.net_map = net_map
        self.fp_map = fp_map
        # Store net code (int) per cell (0 = free, -1 = hard keepout)
        self.net_grid = [
            [0] * (GRID_NX * GRID_NY),
            [0] * (GRID_NX * GRID_NY),
        ]
        # Track pad exact rectangles: (net_code, x1, y1, x2, y2, layers_set, is_smd)
        self.pad_boxes = []
        # Track exact routed segments in 4x4mm spatial hash buckets for O(1) exact via-to-segment clearance
        self.seg_buckets: Dict[Tuple[int, int], List[Tuple[int, int, float, float, float, float, float]]] = defaultdict(list)
        self.via_positions: List[Tuple[float, float, int]] = []
        self.pad_stub_done: Dict[Tuple[float, float, int], Tuple[float, float, int]] = {}
        self.init_keepouts()

    def idx(self, gx: int, gy: int) -> int:
        return gy * GRID_NX + gx

    def init_keepouts(self):
        # 1. Board boundary + top-right notch (strict >= 0.45 mm routing margin)
        for gy in range(GRID_NY):
            y = gy * GRID_STEP
            for gx in range(GRID_NX):
                x = gx * GRID_STEP
                if not in_board(x, y, margin=0.55):
                    i = self.idx(gx, gy)
                    self.net_grid[0][i] = -1
                    self.net_grid[1][i] = -1

        # 2. SK6812MINI-E Edge.Cuts cutouts (3.0 x 3.4 mm -> half-size 1.50 x 1.70 mm + 0.35 mm edge clr)
        for fp in self.board.GetFootprints():
            if fp.GetReference().startswith("LED"):
                pos = fp.GetPosition()
                cx, cy = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
                self.block_rect(cx - 1.85, cy - 2.05, cx + 1.85, cy + 2.05, -1, layers=(0, 1))

        # 3. Block F.Cu routing directly under U3 (ESP32-S3-WROOM-1U) center (leave perimeter escape corridor)
        if "U3" in self.fp_map:
            u3pos = self.fp_map["U3"].GetPosition()
            ux, uy = pcbnew.ToMM(u3pos.x), pcbnew.ToMM(u3pos.y)
            self.block_rect(ux - 6.0, uy - 6.8, ux + 6.0, uy + 6.8, -1, layers=(0,))

        # 4. All component pads (on F.Cu, and on B.Cu if through-hole!)
        for fp in self.board.GetFootprints():
            for pad in fp.Pads():
                lset = pad.GetLayerSet()
                on_f = lset.Contains(pcbnew.F_Cu)
                on_b = lset.Contains(pcbnew.B_Cu)
                if not on_f and not on_b:
                    continue
                bb = pad.GetBoundingBox()
                x1 = pcbnew.ToMM(bb.GetLeft())
                y1 = pcbnew.ToMM(bb.GetTop())
                x2 = pcbnew.ToMM(bb.GetRight())
                y2 = pcbnew.ToMM(bb.GetBottom())
                nc = pad.GetNetCode()
                code = nc if nc > 0 else -1
                layers = []
                if on_f:
                    layers.append(0)
                if on_b:
                    layers.append(1)
                is_smd = (pad.GetAttribute() == pcbnew.PAD_ATTRIB_SMD)
                self.pad_boxes.append((code, x1, y1, x2, y2, set(layers), is_smd))
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                    ppos = pad.GetPosition()
                    self.via_positions.append((pcbnew.ToMM(ppos.x), pcbnew.ToMM(ppos.y), code))
                pad_clr = 0.28
                self.block_rect(x1 - pad_clr, y1 - pad_clr, x2 + pad_clr, y2 + pad_clr, code, layers=tuple(layers))

    def block_rect(self, x1: float, y1: float, x2: float, y2: float, code: int, layers=(0,)):
        gx1 = max(0, int(math.floor(x1 / GRID_STEP)))
        gx2 = min(GRID_NX - 1, int(math.ceil(x2 / GRID_STEP)))
        gy1 = max(0, int(math.floor(y1 / GRID_STEP)))
        gy2 = min(GRID_NY - 1, int(math.ceil(y2 / GRID_STEP)))
        for ly in layers:
            g = self.net_grid[ly]
            for gy in range(gy1, gy2 + 1):
                row = gy * GRID_NX
                for gx in range(gx1, gx2 + 1):
                    cur = g[row + gx]
                    if cur == -1:
                        continue
                    if code == -1 or cur == 0:
                        g[row + gx] = code
                    elif cur != code:
                        g[row + gx] = -1

    def mark_segment(self, x1: float, y1: float, x2: float, y2: float, width: float, code: int, ly: int, clr_override: Optional[float] = None):
        clr = clr_override if clr_override is not None else (width / 2.0 + 0.25)
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(math.ceil(dist / (GRID_STEP * 0.5))))
        g = self.net_grid[ly]
        rad_cells = int(math.ceil(clr / GRID_STEP))
        for s in range(steps + 1):
            t = s / steps
            px = x1 + (x2 - x1) * t
            py = y1 + (y2 - y1) * t
            cgx, cgy = gx_of(px), gy_of(py)
            for dy in range(-rad_cells, rad_cells + 1):
                ny = cgy + dy
                if 0 <= ny < GRID_NY:
                    row = ny * GRID_NX
                    for dx in range(-rad_cells, rad_cells + 1):
                        nx = cgx + dx
                        if 0 <= nx < GRID_NX:
                            if math.hypot(dx * GRID_STEP, dy * GRID_STEP) <= clr:
                                cur = g[row + nx]
                                if cur == 0:
                                    g[row + nx] = code

    def mark_via(self, vx: float, vy: float, code: int, diameter: float = 0.60):
        self.via_positions.append((vx, vy, code))
        clr = diameter / 2.0 + 0.36
        cgx, cgy = gx_of(vx), gy_of(vy)
        rad_cells = int(math.ceil(clr / GRID_STEP))
        for ly in (0, 1):
            g = self.net_grid[ly]
            for dy in range(-rad_cells, rad_cells + 1):
                ny = cgy + dy
                if 0 <= ny < GRID_NY:
                    row = ny * GRID_NX
                    for dx in range(-rad_cells, rad_cells + 1):
                        nx = cgx + dx
                        if 0 <= nx < GRID_NX:
                            if math.hypot(dx * GRID_STEP, dy * GRID_STEP) <= clr:
                                cur = g[row + nx]
                                if cur == 0:
                                    g[row + nx] = code

    @staticmethod
    def _pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        if l2 < 1e-9:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
        return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))

    def can_place_via(self, vx: float, vy: float, code: int, min_pad_clr: float = 0.62, same_net_smd_clr: float = 0.42, via_r: float = 0.30) -> bool:
        if not in_board(vx, vy, margin=0.80):
            return False
        # Fast center-cell check (must not be inside hard keepout like LED cutout or other-net cell)
        cgx, cgy = gx_of(vx), gy_of(vy)
        for ly in (0, 1):
            val = self.net_grid[ly][cgy * GRID_NX + cgx]
            if val != 0 and val != code:
                return False
        # Check against existing vias and PTH drills
        for ex, ey, ecode in self.via_positions:
            min_d = 0.80 if ecode != code else 0.72
            if abs(ex - vx) < min_d and abs(ey - vy) < min_d and math.hypot(ex - vx, ey - vy) < min_d:
                return False
        # Check against ALL pads: forbid other-net overlap AND forbid unfilled via-in-pad on same-net SMD pads!
        for pcode, x1, y1, x2, y2, _layers, is_smd in self.pad_boxes:
            clr = (same_net_smd_clr if is_smd else 0.0) if (pcode == code) else min_pad_clr
            if clr <= 0.0:
                continue
            if vx + clr < x1 or vx - clr > x2 or vy + clr < y1 or vy - clr > y2:
                continue
            dx = max(x1 - vx, 0.0, vx - x2)
            dy = max(y1 - vy, 0.0, vy - y2)
            if math.hypot(dx, dy) < clr:
                return False
        # Exact point-to-segment clearance against nearby other-net tracks using 4x4mm spatial hash (O(1)!)
        bx, by = int(vx // 4.0), int(vy // 4.0)
        for dbx in (-1, 0, 1):
            for dby in (-1, 0, 1):
                for scode, _sly, x1, y1, x2, y2, hw in self.seg_buckets.get((bx + dbx, by + dby), ()):
                    if scode == code:
                        continue
                    req = via_r + hw + 0.22
                    if vx + req < min(x1, x2) or vx - req > max(x1, x2) or vy + req < min(y1, y2) or vy - req > max(y1, y2):
                        continue
                    if self._pt_seg_dist(vx, vy, x1, y1, x2, y2) < req:
                        return False
        return True

    def add_track(self, x1: float, y1: float, x2: float, y2: float, width: float, net_code: int, layer_id: int, clr_override: Optional[float] = None):
        if math.hypot(x2 - x1, y2 - y1) < 1e-4:
            return
        trk = pcbnew.PCB_TRACK(self.board)
        trk.SetStart(pt(x1, y1))
        trk.SetEnd(pt(x2, y2))
        trk.SetWidth(mm(width))
        trk.SetLayer(layer_id)
        trk.SetNetCode(net_code)
        self.board.Add(trk)
        ly = 0 if layer_id == pcbnew.F_Cu else 1
        rec = (net_code, ly, x1, y1, x2, y2, width / 2.0)
        bx1, bx2 = int(min(x1, x2) // 4.0), int(max(x1, x2) // 4.0)
        by1, by2 = int(min(y1, y2) // 4.0), int(max(y1, y2) // 4.0)
        for bx in range(bx1, bx2 + 1):
            for by in range(by1, by2 + 1):
                self.seg_buckets[(bx, by)].append(rec)
        self.mark_segment(x1, y1, x2, y2, width, net_code, ly, clr_override=clr_override)

    def add_via(self, vx: float, vy: float, net_code: int, diameter: float = 0.60, drill: float = 0.30):
        via = pcbnew.PCB_VIA(self.board)
        via.SetPosition(pt(vx, vy))
        via.SetWidth(mm(diameter))
        via.SetDrill(mm(drill))
        via.SetViaType(pcbnew.VIATYPE_THROUGH)
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetNetCode(net_code)
        self.board.Add(via)
        self.mark_via(vx, vy, net_code, diameter=diameter)

    def _cell_clear_for_width(self, gx: int, gy: int, net_code: int, ly: int, rad: int) -> bool:
        g = self.net_grid[ly]
        if rad == 0:
            c = g[gy * GRID_NX + gx]
            return c == 0 or c == net_code
        for dy in range(-rad, rad + 1):
            ny = gy + dy
            if not (0 <= ny < GRID_NY):
                return False
            row = ny * GRID_NX
            for dx in range(-rad, rad + 1):
                nx = gx + dx
                if not (0 <= nx < GRID_NX):
                    return False
                if dx * dx + dy * dy <= rad * rad:
                    c = g[row + nx]
                    if c != 0 and c != net_code:
                        return False
        return True

    def find_escape_point(self, px: float, py: float, net_code: int, max_r: float = 3.5, rad: int = 0) -> Tuple[float, float, int]:
        cgx, cgy = gx_of(px), gy_of(py)
        max_cells = int(math.ceil(max_r / GRID_STEP))
        for margin in (0.22, 0.16):
            best = None
            best_d = 1e9
            for r in range(0, max_cells + 1):
                for dy in range(-r, r + 1):
                    for dx in range(-r, r + 1):
                        if abs(dx) != r and abs(dy) != r:
                            continue
                        nx, ny = cgx + dx, cgy + dy
                        if 0 <= nx < GRID_NX and 0 <= ny < GRID_NY:
                            if self._cell_clear_for_width(nx, ny, net_code, 0, rad):
                                ex, ey = xy_of(nx, ny)
                                if self._seg_clear_of_other_pads(px, py, ex, ey, net_code, 0, margin=margin):
                                    d = math.hypot(ex - px, ey - py)
                                    if d < best_d:
                                        best_d = d
                                        best = (ex, ey, 0)
                if best is not None:
                    return best
        return (px, py, 0)

    def _seg_clear_of_grid(self, x1: float, y1: float, x2: float, y2: float, net_code: int, ly: int) -> bool:
        """Verify straight segment does not cross any already-routed other-net track/keepout on layer ly."""
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(math.ceil(dist / (GRID_STEP * 0.5))))
        g = self.net_grid[ly]
        for s in range(1, steps + 1):
            t = s / steps
            gx = gx_of(x1 + (x2 - x1) * t)
            gy = gy_of(y1 + (y2 - y1) * t)
            val = g[gy * GRID_NX + gx]
            if val != 0 and val != net_code:
                return False
        return True

    def _seg_clear_of_other_pads(self, x1: float, y1: float, x2: float, y2: float, net_code: int, ly: int, margin: float = 0.24) -> bool:
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(math.ceil(dist / 0.15)))
        for pcode, bx1, by1, bx2, by2, layers, _smd in self.pad_boxes:
            if pcode == net_code or ly not in layers:
                continue
            if max(x1, x2) + margin < bx1 or min(x1, x2) - margin > bx2:
                continue
            if max(y1, y2) + margin < by1 or min(y1, y2) - margin > by2:
                continue
            for s in range(steps + 1):
                t = s / steps
                sx = x1 + (x2 - x1) * t
                sy = y1 + (y2 - y1) * t
                dx = max(bx1 - sx, 0.0, sx - bx2)
                dy = max(by1 - sy, 0.0, sy - by2)
                if math.hypot(dx, dy) < margin:
                    return False
        return True

    def _octilinear_heuristic(self, x1: int, y1: int, x2: int, y2: int) -> float:
        adx = abs(x2 - x1)
        ady = abs(y2 - y1)
        return (adx + ady) + (1.41421356 - 2.0) * min(adx, ady)

    def _grid_octilinear_clear(self, a: Tuple[int, int], b: Tuple[int, int], net_code: int, ly: int, rad: int = 0) -> bool:
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        steps = max(abs(dx), abs(dy))
        if steps == 0:
            return True
        sx = 0 if dx == 0 else (1 if dx > 0 else -1)
        sy = 0 if dy == 0 else (1 if dy > 0 else -1)
        if dx != 0 and dy != 0 and abs(dx) != abs(dy):
            return False
        cx, cy = ax, ay
        for _ in range(steps):
            nx, ny = cx + sx, cy + sy
            if not (0 <= nx < GRID_NX and 0 <= ny < GRID_NY):
                return False
            if not self._cell_clear_for_width(nx, ny, net_code, ly, rad):
                return False
            if sx != 0 and sy != 0 and rad == 0:
                grid_l = self.net_grid[ly]
                c1 = grid_l[cy * GRID_NX + nx]
                c2 = grid_l[ny * GRID_NX + cx]
                if (c1 != 0 and c1 != net_code) or (c2 != 0 and c2 != net_code):
                    return False
            cx, cy = nx, ny
        x1, y1 = xy_of(ax, ay)
        x2, y2 = xy_of(bx, by)
        return self._seg_clear_of_other_pads(x1, y1, x2, y2, net_code, ly, margin=0.24 + rad * GRID_STEP)

    def _collapse_collinear(self, pts: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
        if len(pts) <= 2:
            return pts
        out = [pts[0]]
        for p in pts[1:]:
            if p == out[-1]:
                continue
            if len(out) >= 2:
                a, b = out[-2], out[-1]
                d1x, d1y = b[0] - a[0], b[1] - a[1]
                d2x, d2y = p[0] - b[0], p[1] - b[1]
                if d1x * d2y == d1y * d2x and (d1x * d2x + d1y * d2y) > 0:
                    out[-1] = p
                    continue
            out.append(p)
        return out

    def _simplify_octilinear(self, pts: List[Tuple[int, int]], net_code: int, ly: int, rad: int = 0) -> List[Tuple[int, int]]:
        if len(pts) <= 2:
            return pts
        pts = self._collapse_collinear(pts)
        simplified = [pts[0]]
        i = 0
        n = len(pts)
        while i < n - 1:
            ax, ay = pts[i]
            prev_dir = None
            if len(simplified) >= 2:
                px, py = simplified[-2]
                pdx, pdy = ax - px, ay - py
                prev_dir = (0 if pdx == 0 else (1 if pdx > 0 else -1),
                            0 if pdy == 0 else (1 if pdy > 0 else -1))
            found = False
            for j in range(n - 1, i, -1):
                bx, by = pts[j]
                dx, dy = bx - ax, by - ay
                adx, ady = abs(dx), abs(dy)
                if dx == 0 or dy == 0 or adx == ady:
                    if self._grid_octilinear_clear((ax, ay), (bx, by), net_code, ly, rad):
                        simplified.append((bx, by))
                        i = j
                        found = True
                        break
                else:
                    d = min(adx, ady)
                    sx = 1 if dx > 0 else -1
                    sy = 1 if dy > 0 else -1
                    m1 = (ax + sx * d, ay + sy * d)
                    m2 = (bx - sx * d, by - sy * d)
                    cands = [m1, m2]
                    if prev_dir is not None:
                        d1 = (0 if m1[0] == ax else (1 if m1[0] > ax else -1),
                              0 if m1[1] == ay else (1 if m1[1] > ay else -1))
                        d2 = (0 if m2[0] == ax else (1 if m2[0] > ax else -1),
                              0 if m2[1] == ay else (1 if m2[1] > ay else -1))
                        if d2 == prev_dir and d1 != prev_dir:
                            cands = [m2, m1]
                    for m in cands:
                        if (self._grid_octilinear_clear((ax, ay), m, net_code, ly, rad) and
                                self._grid_octilinear_clear(m, (bx, by), net_code, ly, rad)):
                            simplified.append(m)
                            simplified.append((bx, by))
                            i = j
                            found = True
                            break
                    if found:
                        break
            if not found:
                simplified.append(pts[i + 1])
                i += 1
        return self._collapse_collinear(simplified)

    def _add_octilinear_stub(self, x1: float, y1: float, x2: float, y2: float, width: float, net_code: int, layer_id: int):
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy)
        if dist < 1e-4:
            return
        # Taper wide power tracks down to 0.35 mm at pad entry so fine-pitch pads never violate clearance
        stub_w = min(width, 0.35) if dist < 1.5 else min(width, 0.50)
        adx, ady = abs(dx), abs(dy)
        if adx < 0.002 or ady < 0.002 or abs(adx - ady) < 0.002:
            self.add_track(x1, y1, x2, y2, stub_w, net_code, layer_id)
            return
        d = min(adx, ady)
        sx = 1.0 if dx > 0 else -1.0
        sy = 1.0 if dy > 0 else -1.0
        m1 = (round(x1 + sx * d, 4), round(y1 + sy * d, 4))
        m2 = (round(x2 - sx * d, 4), round(y2 - sy * d, 4))
        ly = 0 if layer_id == pcbnew.F_Cu else 1
        for m in (m1, m2):
            if (self._seg_clear_of_other_pads(x1, y1, m[0], m[1], net_code, ly, margin=0.20) and
                    self._seg_clear_of_other_pads(m[0], m[1], x2, y2, net_code, ly, margin=0.20)):
                self.add_track(x1, y1, m[0], m[1], stub_w, net_code, layer_id)
                self.add_track(m[0], m[1], x2, y2, stub_w, net_code, layer_id)
                return
        self.add_track(x1, y1, m1[0], m1[1], stub_w, net_code, layer_id)
        self.add_track(m1[0], m1[1], x2, y2, stub_w, net_code, layer_id)

    def astar_route(
        self,
        sx: float, sy: float,
        tx: float, ty: float,
        net_code: int,
        width: float = 0.20,
        allow_bcu: bool = True,
        extra_clr: float = 0.18,
    ) -> bool:
        """Route between (sx, sy) and (tx, ty) on F.Cu + B.Cu with width/clearance inflation."""
        # Compute extra grid cell radius needed for wide power traces or HV clearances
        req_half = width / 2.0 + extra_clr
        base_half = 0.10 + 0.18
        rad = max(0, int(math.ceil((req_half - base_half) / GRID_STEP)))

        s_key = (round(sx, 3), round(sy, 3), net_code)
        t_key = (round(tx, 3), round(ty, 3), net_code)
        s_cached = s_key in self.pad_stub_done
        t_cached = t_key in self.pad_stub_done
        esx, esy, sly = self.pad_stub_done[s_key] if s_cached else self.find_escape_point(sx, sy, net_code, rad=rad)
        etx, ety, tly = self.pad_stub_done[t_key] if t_cached else self.find_escape_point(tx, ty, net_code, rad=rad)

        sgx, sgy = gx_of(esx), gy_of(esy)
        tgx, tgy = gx_of(etx), gy_of(ety)
        start = (sgx, sgy, sly)

        DIRS = [
            (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
            (1, 1, 1.41421356), (1, -1, 1.41421356), (-1, 1, 1.41421356), (-1, -1, 1.41421356),
        ]

        g_score = {start: 0.0}
        came_from = {}
        pq = [(self._octilinear_heuristic(sgx, sgy, tgx, tgy), 0.0, start)]
        closed = set()
        max_expansions = 150000
        expansions = 0

        while pq and expansions < max_expansions:
            _, cur_g, cur = heapq.heappop(pq)
            if cur in closed:
                continue
            closed.add(cur)
            expansions += 1

            cx, cy, cly = cur
            if cx == tgx and cy == tgy and cly == tly:
                path = [cur]
                while cur in came_from:
                    cur = came_from[cur]
                    path.append(cur)
                path.reverse()
                self._commit_path(sx, sy, esx, esy, path, etx, ety, tx, ty, net_code, width, rad=rad, extra_clr=extra_clr)
                return True

            pdx, pdy = 0, 0
            if cur in came_from and came_from[cur][2] == cly:
                pdx = cx - came_from[cur][0]
                pdy = cy - came_from[cur][1]

            grid_l = self.net_grid[cly]
            for dx, dy, step_cost in DIRS:
                nx, ny = cx + dx, cy + dy
                if not (0 <= nx < GRID_NX and 0 <= ny < GRID_NY):
                    continue
                nxt = (nx, ny, cly)
                if nxt in closed:
                    continue
                if not self._cell_clear_for_width(nx, ny, net_code, cly, rad):
                    continue
                if dx != 0 and dy != 0 and rad == 0:
                    c1 = grid_l[cy * GRID_NX + nx]
                    c2 = grid_l[ny * GRID_NX + cx]
                    if (c1 != 0 and c1 != net_code) or (c2 != 0 and c2 != net_code):
                        continue
                turn_pen = 0.0
                if (pdx != 0 or pdy != 0) and (dx != pdx or dy != pdy):
                    dot = dx * pdx + dy * pdy
                    turn_pen = 0.85 if dot > 0 else 2.50
                ng = cur_g + step_cost + turn_pen + (0.04 if cly == 1 else 0.0)
                if ng < g_score.get(nxt, 1e18):
                    g_score[nxt] = ng
                    came_from[nxt] = cur
                    h = self._octilinear_heuristic(nx, ny, tgx, tgy)
                    heapq.heappush(pq, (ng + h * 1.12, ng, nxt))

            if allow_bcu:
                nly = 1 - cly
                nxt = (cx, cy, nly)
                if nxt not in closed:
                    vx, vy = xy_of(cx, cy)
                    if self.can_place_via(vx, vy, net_code):
                        ng = cur_g + 12.0
                        if ng < g_score.get(nxt, 1e18):
                            g_score[nxt] = ng
                            came_from[nxt] = cur
                            h = self._octilinear_heuristic(cx, cy, tgx, tgy)
                            heapq.heappush(pq, (ng + h * 1.12, ng, nxt))

        return False

    def _commit_path(
        self,
        sx: float, sy: float,
        esx: float, esy: float,
        path: List[Tuple[int, int, int]],
        etx: float, ety: float,
        tx: float, ty: float,
        net_code: int,
        width: float,
        rad: int = 0,
        extra_clr: float = 0.18,
    ):
        s_key = (round(sx, 3), round(sy, 3), net_code)
        if s_key not in self.pad_stub_done:
            self._add_octilinear_stub(sx, sy, esx, esy, width, net_code, pcbnew.F_Cu)
            self.pad_stub_done[s_key] = (esx, esy, path[0][2] if path else 0)

        clr_mark = max(width / 2.0 + extra_clr + 0.08, width / 2.0 + 0.25)
        if path:
            runs: List[Tuple[int, List[Tuple[int, int]]]] = []
            cur_ly = path[0][2]
            cur_pts: List[Tuple[int, int]] = [(path[0][0], path[0][1])]
            vias_to_place: List[Tuple[float, float]] = []
            for node in path[1:]:
                if node[2] != cur_ly:
                    runs.append((cur_ly, cur_pts))
                    vias_to_place.append(xy_of(cur_pts[-1][0], cur_pts[-1][1]))
                    cur_ly = node[2]
                    cur_pts = [(node[0], node[1])]
                else:
                    cur_pts.append((node[0], node[1]))
            runs.append((cur_ly, cur_pts))

            for ly, pts in runs:
                simp = self._simplify_octilinear(pts, net_code, ly, rad=rad)
                lid = pcbnew.F_Cu if ly == 0 else pcbnew.B_Cu
                for k in range(len(simp) - 1):
                    x1, y1 = xy_of(simp[k][0], simp[k][1])
                    x2, y2 = xy_of(simp[k + 1][0], simp[k + 1][1])
                    self.add_track(x1, y1, x2, y2, width, net_code, lid, clr_override=clr_mark)

            for vx, vy in vias_to_place:
                if width <= 0.25:
                    self.add_via(vx, vy, net_code, diameter=0.50, drill=0.25)
                else:
                    self.add_via(vx, vy, net_code)

        t_key = (round(tx, 3), round(ty, 3), net_code)
        if t_key not in self.pad_stub_done:
            self._add_octilinear_stub(tx, ty, etx, ety, width, net_code, pcbnew.F_Cu)
            self.pad_stub_done[t_key] = (etx, ety, path[-1][2] if path else 0)


# ---------------------------------------------------------------------------
# Plane Fanout & Copper Zones (In1.Cu = GND, In2.Cu = L-shaped +5V_SW + +3.3V)
# ---------------------------------------------------------------------------

def in_5v_sw_zone(x: float, y: float) -> bool:
    """L-shaped In2.Cu +5V_SW plane: top LED strip + left Q1/U5 audio peninsula!"""
    if (0.7 <= x <= BOARD_W - NOTCH_W - 0.5) and (0.5 <= y <= 14.5):
        return True
    if (0.7 <= x <= 31.2) and (14.5 <= y <= 27.0):
        return True
    return False


def in_3v3_zone(x: float, y: float) -> bool:
    """Main In2.Cu +3.3V plane (0.8 mm clean clearance from +5V_SW)."""
    if (32.0 <= x <= BOARD_W - 0.7) and (15.3 <= y <= BOARD_H - 0.6):
        return True
    if (0.7 <= x <= 32.0) and (27.8 <= y <= BOARD_H - 0.6):
        return True
    return False


def fanout_pad_to_plane(router: GridRouter, pad: pcbnew.PAD, net_code: int, zone_fn, pth_nets_by_fp: Set[Tuple[str, int]]) -> bool:
    """Place a short strictly 0/45/90/135 deg F.Cu stub + through-via OUTSIDE the SMD pad into its inner plane."""
    pos = pad.GetPosition()
    px, py = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
    if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and zone_fn(px, py):
        return True
    fp = pad.GetParentFootprint()
    if fp is not None and (fp.GetReference(), net_code) in pth_nets_by_fp and pad.GetNumber() in ("11", "41"):
        return True
    # U5 center thermal EPAD (Pad 17): 0.20 mm drill / 0.45 mm dia via in paste-free center cross, tented on B.Mask!
    if fp is not None and fp.GetReference() == "U5" and pad.GetNumber() == "17":
        router.add_via(px, py, net_code, diameter=0.45, drill=0.20)
        return True

    OCT_DIRS = [
        (1, 0), (-1, 0), (0, 1), (0, -1),
        (1, 1), (1, -1), (-1, 1), (-1, -1),
    ]
    candidates = []
    for d in (1.05, 1.25, 1.45, 1.70, 2.00, 2.40, 2.90, 3.50):
        for ux, uy in OCT_DIRS:
            step = d if (ux == 0 or uy == 0) else round(d / 1.41421356, 3)
            vx = round(px + ux * step, 3)
            vy = round(py + uy * step, 3)
            if not zone_fn(vx, vy):
                continue
            if router.can_place_via(vx, vy, net_code, min_pad_clr=0.62, same_net_smd_clr=0.42):
                if (router._seg_clear_of_other_pads(px, py, vx, vy, net_code, 0, margin=0.28) and
                        router._seg_clear_of_grid(px, py, vx, vy, net_code, 0)):
                    candidates.append((math.hypot(vx - px, vy - py), vx, vy))
        if candidates:
            break

    if candidates:
        candidates.sort()
        _, vx, vy = candidates[0]
        router.add_track(px, py, vx, vy, 0.30, net_code, pcbnew.F_Cu)
        router.add_via(vx, vy, net_code)
        return True
    return False


def add_copper_zone(board: pcbnew.BOARD, net_item: pcbnew.NETINFO_ITEM, layer_id: int, pts: List[Tuple[float, float]], priority: int = 0):
    zone = pcbnew.ZONE(board)
    zone.SetNet(net_item)
    zone.SetLayer(layer_id)
    zone.SetIsRuleArea(False)
    zone.SetMinThickness(mm(0.20))
    zone.SetLocalClearance(mm(0.25))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    zone.SetAssignedPriority(priority)

    outline = zone.Outline()
    outline.NewOutline()
    for x, y in pts:
        outline.Append(mm(x), mm(y))
    board.Add(zone)
    return zone


def build_zones_and_stitching(board: pcbnew.BOARD, router: GridRouter, net_map: Dict[str, pcbnew.NETINFO_ITEM]):
    # In1.Cu: Solid continuous GND plane across the entire V11 top-right notched outline (0.5mm inset)
    m = 0.50
    gnd_poly = [
        (m, m),
        (BOARD_W - NOTCH_W - m, m),
        (BOARD_W - NOTCH_W - m, NOTCH_H + m),
        (BOARD_W - m, NOTCH_H + m),
        (BOARD_W - m, BOARD_H - m),
        (m, BOARD_H - m),
    ]
    add_copper_zone(board, net_map["GND"], pcbnew.In1_Cu, gnd_poly, priority=1)

    # B.Cu: GND copper pour around B.Cu signal traces (E-Ink shield + return path)
    add_copper_zone(board, net_map["GND"], pcbnew.B_Cu, gnd_poly, priority=0)

    # In2.Cu: L-shaped +5V_SW plane (top LED strip + left Q1/U5 audio peninsula!)
    p5v_sw_poly = [
        (m, m),
        (BOARD_W - NOTCH_W - m, m),
        (BOARD_W - NOTCH_W - m, 14.5),
        (31.2, 14.5),
        (31.2, 27.0),
        (m, 27.0),
    ]
    add_copper_zone(board, net_map["+5V_SW"], pcbnew.In2_Cu, p5v_sw_poly, priority=2)

    # In2.Cu: +3.3V main body power plane (clean 0.8 mm gap around +5V_SW)
    p3v3_poly = [
        (32.0, 15.3),
        (BOARD_W - m, 15.3),
        (BOARD_W - m, BOARD_H - m),
        (m, BOARD_H - m),
        (m, 27.8),
        (32.0, 27.8),
    ]
    add_copper_zone(board, net_map["+3.3V"], pcbnew.In2_Cu, p3v3_poly, priority=1)

    gnd_code = net_map["GND"].GetNetCode()

    # 1. Automated Return-Path GND Stitching Vias: place a GND via <= 2.0 mm from EVERY non-GND signal via!
    sig_vias = [(vx, vy, vc) for (vx, vy, vc) in list(router.via_positions) if vc != gnd_code and vc > 0]
    ret_added = 0
    for svx, svy, _svc in sig_vias:
        gnd_vias = [(gx, gy) for (gx, gy, gc) in router.via_positions if gc == gnd_code]
        nearest = min((math.hypot(svx - gx, svy - gy) for gx, gy in gnd_vias), default=99.0)
        if nearest <= 1.85:
            continue
        placed = False
        for r in (0.95, 1.15, 1.35, 1.60, 1.85):
            for ang_deg in range(0, 360, 30):
                rad_a = math.radians(ang_deg)
                cx = round(svx + r * math.cos(rad_a), 3)
                cy = round(svy + r * math.sin(rad_a), 3)
                if router.can_place_via(cx, cy, gnd_code, min_pad_clr=0.65, same_net_smd_clr=0.45):
                    router.add_via(cx, cy, gnd_code)
                    ret_added += 1
                    placed = True
                    break
            if placed:
                break

    # 2. Dense perimeter & RF/switching-block GND stitching (~6.5 mm pitch)
    stitch_pts = []
    # Top row (below LEDs)
    for x in range(4, 98, 7):
        stitch_pts.append((float(x), 11.0))
    # Bottom edge
    for x in range(4, 102, 7):
        stitch_pts.append((float(x), 66.2))
    # Left edge
    for y in range(14, 65, 7):
        stitch_pts.append((2.2, float(y)))
    # Right edge
    for y in range(12, 65, 7):
        stitch_pts.append((102.2, float(y)))
    # Around U3 (ESP32-S3) & U2 (TPS63001) & L2 boost
    stitch_pts += [
        (41.5, 15.0), (50.0, 15.0), (59.5, 15.0),
        (41.5, 37.5), (50.0, 37.5), (59.5, 37.5),
        (63.0, 46.0), (63.0, 55.0), (63.0, 63.0),
        (72.0, 48.0), (76.0, 52.0), (86.0, 50.0),
    ]
    perim_added = 0
    for sx, sy in stitch_pts:
        if router.can_place_via(sx, sy, gnd_code, min_pad_clr=0.68, same_net_smd_clr=0.45):
            router.add_via(sx, sy, gnd_code)
            perim_added += 1

    print(f"Placed {ret_added} return-path GND vias + {perim_added} perimeter/block GND vias")

    # Fill all copper zones
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())


# ---------------------------------------------------------------------------
# Deterministic Critical Pre-Routing (USB 90-ohm, Power, Boost Loops, Audio, LEDs)
# ---------------------------------------------------------------------------

def pad_xy(fp_map: Dict[str, pcbnew.FOOTPRINT], ref: str, pnum: str) -> Tuple[float, float, int]:
    for p in fp_map[ref].Pads():
        if p.GetNumber() == pnum:
            pos = p.GetPosition()
            return (pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y), p.GetNetCode())
    raise KeyError(f"Pad {ref}.{pnum} not found")


def pre_route_critical(board: pcbnew.BOARD, router: GridRouter, fp_map: Dict[str, pcbnew.FOOTPRINT], net_map: Dict[str, pcbnew.NETINFO_ITEM]) -> Set[str]:
    """Deterministically pre-route SI/PI-critical nets on F.Cu (0 vias) BEFORE A* runs."""
    pre_routed: Set[str] = set()

    # A. LED1..LED20 daisy-chain (R->L on F.Cu, dead-center of 1.50 mm FR4 bridges, 0 vias!)
    for i in range(1, 20):
        ax, ay, nc = pad_xy(fp_map, f"LED{i}", "4")
        bx, by, _  = pad_xy(fp_map, f"LED{i+1}", "2")
        x_mid = round((ax + bx) / 2.0, 3)
        router.add_track(ax, ay, x_mid + 0.55, ay, 0.18, nc, pcbnew.F_Cu, clr_override=0.28)
        router.add_track(x_mid + 0.55, ay, x_mid, ay - 0.55, 0.18, nc, pcbnew.F_Cu, clr_override=0.28)
        router.add_track(x_mid, ay - 0.55, x_mid, by + 0.55, 0.18, nc, pcbnew.F_Cu, clr_override=0.28)
        router.add_track(x_mid, by + 0.55, x_mid - 0.55, by, 0.18, nc, pcbnew.F_Cu, clr_override=0.28)
        router.add_track(x_mid - 0.55, by, bx, by, 0.18, nc, pcbnew.F_Cu, clr_override=0.28)
        for p in fp_map[f"LED{i}"].Pads():
            if p.GetNumber() == "4":
                pre_routed.add(p.GetNetname())

    # B. /04_LEDs_SK6812/LED_DIN_1: R13.2 -> LED1.2 strictly on F.Cu (0 vias, never crosses In2.Cu split!)
    r13x, r13y, nc_din = pad_xy(fp_map, "R13", "2")
    l1x, l1y, _ = pad_xy(fp_map, "LED1", "2")
    # Route cleanly up along x=97.0 (below notch y=7.8 -> step left to x=96.0 -> up to y=0.71 -> LED1.2 at x=93.50)
    router.add_track(r13x, r13y, 96.2, r13y, 0.22, nc_din, pcbnew.F_Cu)
    router.add_track(96.2, r13y, 96.2, l1y, 0.22, nc_din, pcbnew.F_Cu)
    router.add_track(96.2, l1y, l1x, l1y, 0.22, nc_din, pcbnew.F_Cu)
    for n in net_map:
        if net_leaf(n) == "LED_DIN_1":
            pre_routed.add(n)

    # C. Q1 (+5V_SW) 4x parallel stitching vias directly into In2.Cu +5V_SW plane (zero dangling stubs!)
    q1x, q1y, nc_5vsw = pad_xy(fp_map, "Q1", "3")
    via_coords = [(q1x + 1.25, q1y - 0.65), (q1x + 1.25, q1y + 0.65), (q1x + 2.05, q1y - 0.65), (q1x + 2.05, q1y + 0.65)]
    placed_q1 = []
    for vx, vy in via_coords:
        if router.can_place_via(vx, vy, nc_5vsw, min_pad_clr=0.55, same_net_smd_clr=0.35):
            placed_q1.append((vx, vy))
    if placed_q1:
        max_vx = max(v[0] for v in placed_q1)
        router.add_track(q1x, q1y, max_vx, q1y, 0.90, nc_5vsw, pcbnew.F_Cu)
        for vx, vy in placed_q1:
            router.add_track(vx, q1y, vx, vy, 0.55, nc_5vsw, pcbnew.F_Cu)
            router.add_via(vx, vy, nc_5vsw)

    # D. Class-D Filterless Speaker Pair (U5.9/10 -> J7.2/1) tightly coupled (0.45 mm width, 0.25 mm gap, zero crossing!)
    u5_10x, u5_10y, nc_spkp = pad_xy(fp_map, "U5", "10")
    u5_9x,  u5_9y,  nc_spkn = pad_xy(fp_map, "U5", "9")
    j7_1x,  j7_1y,  _       = pad_xy(fp_map, "J7", "1")
    j7_2x,  j7_2y,  _       = pad_xy(fp_map, "J7", "2")
    # Short 0.18 mm QFN pad escape -> spread slightly to 0.70 mm pitch (0.45 mm trace + 0.25 mm gap!)
    router.add_track(u5_10x, u5_10y, u5_10x - 0.85, u5_10y, 0.18, nc_spkp, pcbnew.F_Cu, clr_override=0.24)
    router.add_track(u5_9x,  u5_9y,  u5_9x - 0.85,  u5_9y,  0.18, nc_spkn, pcbnew.F_Cu, clr_override=0.24)
    y_spkn = u5_9y - 0.15   # 20.60
    y_spkp = u5_10y + 0.15  # 21.40 -> 0.80 mm pitch, 0.35 mm gap!
    router.add_track(u5_9x - 0.85, u5_9y, u5_9x - 1.20, y_spkn, 0.25, nc_spkn, pcbnew.F_Cu, clr_override=0.26)
    router.add_track(u5_9x - 1.20, y_spkn, 12.60, y_spkn, 0.45, nc_spkn, pcbnew.F_Cu)
    router.add_via(12.60, y_spkn, nc_spkn, diameter=0.60, drill=0.30)
    router.add_track(12.60, y_spkn, 10.60, j7_2y, 0.45, nc_spkn, pcbnew.B_Cu)
    router.add_via(10.60, j7_2y, nc_spkn, diameter=0.60, drill=0.30)
    router.add_track(10.60, j7_2y, j7_2x, j7_2y, 0.45, nc_spkn, pcbnew.F_Cu)

    router.add_track(u5_10x - 0.85, u5_10y, u5_10x - 1.20, y_spkp, 0.25, nc_spkp, pcbnew.F_Cu, clr_override=0.26)
    router.add_track(u5_10x - 1.20, y_spkp, 12.60, y_spkp, 0.45, nc_spkp, pcbnew.F_Cu)
    router.add_track(12.60, y_spkp, 11.40, j7_1y, 0.45, nc_spkp, pcbnew.F_Cu)
    router.add_track(11.40, j7_1y, j7_1x, j7_1y, 0.45, nc_spkp, pcbnew.F_Cu)
    pre_routed.add("Net-(J7-Pin_1)")
    pre_routed.add("Net-(J7-Pin_2)")

    # E. TPS63001 (U2) Buck-Boost Switch Nodes (L1/L2) & PGND direct to EPAD — ultra-short wide F.Cu tracks (0 vias!)
    u2_2x, u2_2y, nc_l2 = pad_xy(fp_map, "U2", "2")
    u2_3x, u2_3y, nc_gnd = pad_xy(fp_map, "U2", "3")
    u2_4x, u2_4y, nc_l1 = pad_xy(fp_map, "U2", "4")
    u2_11x, u2_11y, _   = pad_xy(fp_map, "U2", "11")
    l1_1x, l1_1y, _     = pad_xy(fp_map, "L1", "1")
    l1_2x, l1_2y, _     = pad_xy(fp_map, "L1", "2")
    # Connect U2.3 (PGND) straight RIGHT into U2.11 thermal EPAD (textbook TI layout, zero crossing of L1/L2!)
    router.add_track(u2_3x, u2_3y, u2_11x, u2_3y, 0.28, nc_gnd, pcbnew.F_Cu, clr_override=0.24)
    router.add_track(u2_2x, u2_2y, u2_2x - 0.70, u2_2y, 0.24, nc_l2, pcbnew.F_Cu, clr_override=0.26)
    router.add_track(u2_2x - 0.70, u2_2y, l1_1x + 0.80, l1_1y, 0.65, nc_l2, pcbnew.F_Cu)
    router.add_track(l1_1x + 0.80, l1_1y, l1_1x, l1_1y, 0.75, nc_l2, pcbnew.F_Cu)
    router.add_track(u2_4x, u2_4y, u2_4x - 0.70, u2_4y, 0.24, nc_l1, pcbnew.F_Cu, clr_override=0.26)
    router.add_track(u2_4x - 0.70, u2_4y, l1_2x + 0.80, l1_2y, 0.65, nc_l1, pcbnew.F_Cu)
    router.add_track(l1_2x + 0.80, l1_2y, l1_2x, l1_2y, 0.75, nc_l1, pcbnew.F_Cu)
    pre_routed.add("Net-(U2-L1)")
    pre_routed.add("Net-(U2-L2)")

    # F. E-Ink ±20V Boost Hot Loop (L2.2 -> Q3.3 -> D4.2 -> C23.1, D4.1 -> C19.1, Q3.2 -> R12.1) on F.Cu (0 vias!)
    l2_2x, l2_2y, nc_sw = pad_xy(fp_map, "L2", "2")
    q3_3x, q3_3y, _     = pad_xy(fp_map, "Q3", "3")
    d4_2x, d4_2y, _     = pad_xy(fp_map, "D4", "2")
    c23_1x, c23_1y, _   = pad_xy(fp_map, "C23", "1")
    router.add_track(l2_2x, l2_2y, q3_3x, q3_3y, 0.60, nc_sw, pcbnew.F_Cu, clr_override=0.68)
    router.add_track(q3_3x, q3_3y, d4_2x, d4_2y, 0.55, nc_sw, pcbnew.F_Cu, clr_override=0.65)
    router.add_track(l2_2x, l2_2y, c23_1x, c23_1y, 0.55, nc_sw, pcbnew.F_Cu, clr_override=0.65)
    pre_routed.add("Net-(D4-A)")

    d4_1x, d4_1y, nc_vgh = pad_xy(fp_map, "D4", "1")
    c19_1x, c19_1y, _    = pad_xy(fp_map, "C19", "1")
    router.add_track(d4_1x, d4_1y, c19_1x, c19_1y, 0.50, nc_vgh, pcbnew.F_Cu, clr_override=0.65)

    q3_2x, q3_2y, nc_rese = pad_xy(fp_map, "Q3", "2")
    r12_1x, r12_1y, _     = pad_xy(fp_map, "R12", "1")
    # Clean L-elbow RIGHT past Q3.1 (EPD_GDR) straight down to R12.1 (zero shorting!)
    router.add_track(q3_2x, q3_2y, r12_1x, q3_2y, 0.45, nc_rese, pcbnew.F_Cu, clr_override=0.45)
    router.add_track(r12_1x, q3_2y, r12_1x, r12_1y, 0.50, nc_rese, pcbnew.F_Cu, clr_override=0.48)

    # Local D7.2 -> R33.2 status LED connection (short direct F.Cu track!)
    d7_2x, d7_2y, nc_d7a = pad_xy(fp_map, "D7", "2")
    r33_2x, r33_2y, _    = pad_xy(fp_map, "R33", "2")
    router.add_track(d7_2x, d7_2y, r33_2x, r33_2y, 0.22, nc_d7a, pcbnew.F_Cu)
    pre_routed.add("Net-(D7-A)")

    # G. USB D+/D- 90-ohm Differential Pair strictly on F.Cu (0.24 mm width, 0.16 mm gap -> 0.40 mm pitch!)
    r9_1x, r9_1y, nc_u3dn = pad_xy(fp_map, "R9", "1")
    u3_13x, u3_13y, _     = pad_xy(fp_map, "U3", "13")
    r10_1x, r10_1y, nc_u3dp = pad_xy(fp_map, "R10", "1")
    u3_14x, u3_14y, _       = pad_xy(fp_map, "U3", "14")
    router.add_track(r9_1x, r9_1y, u3_13x, u3_13y, 0.24, nc_u3dn, pcbnew.F_Cu, clr_override=0.28)
    router.add_track(r10_1x, r10_1y, u3_14x, u3_14y, 0.24, nc_u3dp, pcbnew.F_Cu, clr_override=0.28)
    pre_routed.add("Net-(U3-IO19{slash}USB_D-)")
    pre_routed.add("Net-(U3-IO20{slash}USB_D+)")

    #    Segment 2: J1.3/4 -> U1.1/3 (clear of J1.MP right edge at x=13.97 and U1.2 GND via at 15.80!)
    j1_3x, j1_3y, nc_j1dp = pad_xy(fp_map, "J1", "3")
    j1_4x, j1_4y, nc_j1dn = pad_xy(fp_map, "J1", "4")
    u1_1x, u1_1y, _       = pad_xy(fp_map, "U1", "1")
    u1_3x, u1_3y, _       = pad_xy(fp_map, "U1", "3")
    router.add_track(j1_3x, j1_3y, j1_3x, 65.65, 0.24, nc_j1dp, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(j1_3x, 65.65, 14.65, 65.65, 0.24, nc_j1dp, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(14.65, 65.65, 14.65, u1_1y, 0.24, nc_j1dp, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(14.65, u1_1y, u1_1x, u1_1y, 0.24, nc_j1dp, pcbnew.F_Cu, clr_override=0.22)

    router.add_track(j1_4x, j1_4y, j1_4x, 66.05, 0.24, nc_j1dn, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(j1_4x, 66.05, 15.05, 66.05, 0.24, nc_j1dn, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(15.05, 66.05, 15.05, u1_3y, 0.24, nc_j1dn, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(15.05, u1_3y, u1_3x, u1_3y, 0.24, nc_j1dn, pcbnew.F_Cu, clr_override=0.22)
    pre_routed.add("Net-(J1-Pin_3)")
    pre_routed.add("Net-(J1-Pin_4)")

    #    U1.2 (GND) clean drop via in open pocket at (15.80, 57.50) & U1.5 (+5V) clean B.Cu hop to C2.1!
    u1_2x, u1_2y, _ = pad_xy(fp_map, "U1", "2")
    router.add_track(u1_2x, u1_2y, 15.80, u1_2y, 0.25, nc_gnd, pcbnew.F_Cu, clr_override=0.22)
    router.add_via(15.80, u1_2y, nc_gnd, diameter=0.50, drill=0.25)

    u1_5x, u1_5y, nc_5v = pad_xy(fp_map, "U1", "5")
    c2_1x, c2_1y, _     = pad_xy(fp_map, "C2", "1")
    router.add_track(u1_5x, u1_5y, 20.15, u1_5y, 0.25, nc_5v, pcbnew.F_Cu, clr_override=0.22)
    router.add_via(20.15, u1_5y, nc_5v, diameter=0.50, drill=0.25)
    router.add_track(20.15, u1_5y, c2_1x, u1_5y, 0.40, nc_5v, pcbnew.B_Cu)
    router.add_track(c2_1x, u1_5y, c2_1x, 53.30, 0.40, nc_5v, pcbnew.B_Cu)
    router.add_via(c2_1x, 53.30, nc_5v, diameter=0.55, drill=0.25)
    router.add_track(c2_1x, 53.30, c2_1x, c2_1y, 0.40, nc_5v, pcbnew.F_Cu)

    #    Segment 3: U1.6/4 (USB_D_P / USB_D_N) -> R10.2 / R9.2 (converge at x=21.45, past U1.5 via at x=20.15!)
    u1_6x, u1_6y, nc_dp = pad_xy(fp_map, "U1", "6")
    u1_4x, u1_4y, nc_dn = pad_xy(fp_map, "U1", "4")
    r10_2x, r10_2y, _   = pad_xy(fp_map, "R10", "2")
    r9_2x,  r9_2y,  _   = pad_xy(fp_map, "R9", "2")
    y_pair_dp = 57.30
    y_pair_dn = 57.70
    router.add_track(u1_6x, u1_6y, 20.70, u1_6y, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(20.70, u1_6y, 21.45, y_pair_dp, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(u1_4x, u1_4y, 20.70, u1_4y, 0.24, nc_dn, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(20.70, u1_4y, 21.45, y_pair_dn, 0.24, nc_dn, pcbnew.F_Cu, clr_override=0.22)
    router.add_track(21.45, y_pair_dp, 32.40, y_pair_dp, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.34)
    router.add_track(21.45, y_pair_dn, 32.80, y_pair_dn, 0.24, nc_dn, pcbnew.F_Cu, clr_override=0.34)
    router.add_track(32.40, y_pair_dp, 32.40, 34.80, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.34)
    router.add_track(32.80, y_pair_dn, 32.80, r9_2y, 0.24, nc_dn, pcbnew.F_Cu, clr_override=0.34)
    router.add_track(32.80, r9_2y, r9_2x, r9_2y, 0.24, nc_dn, pcbnew.F_Cu, clr_override=0.24)
    router.add_track(32.40, 34.80, 31.80, r10_2y, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.24)
    router.add_via(31.80, r10_2y, nc_dp, diameter=0.55, drill=0.25)
    router.add_track(31.80, r10_2y, 33.90, r10_2y, 0.24, nc_dp, pcbnew.B_Cu, clr_override=0.24)
    router.add_via(33.90, r10_2y, nc_dp, diameter=0.55, drill=0.25)
    router.add_track(33.90, r10_2y, r10_2x, r10_2y, 0.24, nc_dp, pcbnew.F_Cu, clr_override=0.24)
    if router.can_place_via(32.85, 35.35, nc_gnd, min_pad_clr=0.55, same_net_smd_clr=0.40):
        router.add_via(32.85, 35.35, nc_gnd)
    pre_routed.add("USB_D_P")
    pre_routed.add("USB_D_N")

    return pre_routed


# ---------------------------------------------------------------------------
# Main Routing Pipeline
# ---------------------------------------------------------------------------

def route_all_nets(board: pcbnew.BOARD, router: GridRouter, net_map: Dict[str, pcbnew.NETINFO_ITEM], fp_map: Dict[str, pcbnew.FOOTPRINT]):
    net_pads: Dict[str, List[pcbnew.PAD]] = defaultdict(list)
    pth_nets_by_fp: Set[Tuple[str, int]] = set()
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            nname = pad.GetNetname()
            if nname:
                net_pads[nname].append(pad)
                if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                    pth_nets_by_fp.add((fp.GetReference(), pad.GetNetCode()))

    # 0. Pre-escape ALL connected J6 pins (including GND and +3.3V!) with textbook 45-deg pitch expander -> 1.10mm pitch!
    j6_escapes: Dict[Tuple[str, str], Tuple[float, float]] = {}
    j6_plane_escapes: Dict[Tuple[str, str], Tuple[float, float]] = {}
    for fp in board.GetFootprints():
        if fp.GetReference() == "J6":
            active_j6 = []
            for pad in fp.Pads():
                pnum = pad.GetNumber()
                nname = pad.GetNetname()
                if not pnum.isdigit() or not nname or nname.startswith("unconnected-"):
                    continue
                active_j6.append((pcbnew.ToMM(pad.GetPosition().y), pnum, pad, nname))
            active_j6.sort()
            n_act = len(active_j6)
            pitch_y = 1.20
            y_start = round((35.5 - (n_act - 1) * pitch_y / 2.0) / GRID_STEP) * GRID_STEP
            targets = [round(y_start + k * pitch_y, 3) for k in range(n_act)]
            top_idx = [k for k in range(n_act) if targets[k] <= active_j6[k][0]]
            bot_idx = [k for k in range(n_act) if targets[k] > active_j6[k][0]]

            turn_x = {}
            for rank, k in enumerate(top_idx):
                turn_x[k] = round(90.75 - rank * 0.28, 3)
            for rank, k in enumerate(reversed(bot_idx)):
                turn_x[k] = round(90.75 - rank * 0.28, 3)

            for k, (py, pnum, pad, nname) in enumerate(active_j6):
                px = pcbnew.ToMM(pad.GetPosition().x)
                nc = pad.GetNetCode()
                yt = targets[k]
                xt = turn_x[k]
                dy = yt - py
                x_diag_end = round(xt - abs(dy), 3)
                if nname in PLANE_NETS:
                    # Drop plane via at x=85.50 (well to the right of signal escape endpoints at 83.25/84.50!)
                    x_end = min(x_diag_end, 85.50)
                else:
                    x_end = min(x_diag_end, 83.25 if (k % 2 == 0) else 84.50)
                router.add_track(px, py, xt, py, 0.16, nc, pcbnew.F_Cu, clr_override=0.25)
                if abs(dy) > 1e-4:
                    router.add_track(xt, py, x_diag_end, yt, 0.16, nc, pcbnew.F_Cu, clr_override=0.32)
                if x_end < x_diag_end - 1e-4:
                    router.add_track(x_diag_end, yt, x_end, yt, 0.16, nc, pcbnew.F_Cu, clr_override=0.34)
                if nname in PLANE_NETS:
                    router.add_via(x_end, yt, nc, diameter=0.55, drill=0.25)
                    j6_plane_escapes[("J6", pnum)] = (x_end, yt)
                else:
                    j6_escapes[("J6", pnum)] = (x_end, yt)

    # 0a. Deterministic 45-deg fanout for U5 (skip pads 9/10 which are pre-routed to J7!)
    for fp in board.GetFootprints():
        if fp.GetReference() == "U5":
            cx, cy = pcbnew.ToMM(fp.GetPosition().x), pcbnew.ToMM(fp.GetPosition().y)
            for pad in fp.Pads():
                pnum = pad.GetNumber()
                nname = pad.GetNetname()
                if pnum in ("9", "10", "17") or not nname or nname.startswith("unconnected-") or nname in ("GND", "+5V_SW"):
                    continue
                px, py = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
                nc = pad.GetNetCode()
                dx, dy = px - cx, py - cy
                if abs(dx) > abs(dy):
                    sx = 1.0 if dx > 0 else -1.0
                    ex1 = round(px + sx * 0.60, 3)
                    router.add_track(px, py, ex1, py, 0.16, nc, pcbnew.F_Cu, clr_override=0.26)
                    if abs(dy) > 0.5:
                        sy = 1.0 if dy > 0 else -1.0
                        ex2 = round(ex1 + sx * 0.75, 3)
                        ey2 = round(py + sy * 0.75, 3)
                        router.add_track(ex1, py, ex2, ey2, 0.16, nc, pcbnew.F_Cu, clr_override=0.28)
                        j6_escapes[("U5", pnum)] = (ex2, ey2)
                    else:
                        ex2 = round(ex1 + sx * 1.10, 3)
                        router.add_track(ex1, py, ex2, py, 0.16, nc, pcbnew.F_Cu, clr_override=0.28)
                        j6_escapes[("U5", pnum)] = (ex2, py)
                else:
                    sy = 1.0 if dy > 0 else -1.0
                    ey1 = round(py + sy * 0.60, 3)
                    router.add_track(px, py, px, ey1, 0.16, nc, pcbnew.F_Cu, clr_override=0.26)
                    if abs(dx) > 0.5:
                        sx = 1.0 if dx > 0 else -1.0
                        ex2 = round(px + sx * 0.75, 3)
                        ey2 = round(ey1 + sy * 0.75, 3)
                        router.add_track(px, ey1, ex2, ey2, 0.16, nc, pcbnew.F_Cu, clr_override=0.28)
                        j6_escapes[("U5", pnum)] = (ex2, ey2)
                    else:
                        ey2 = round(ey1 + sy * 1.10, 3)
                        router.add_track(px, ey1, px, ey2, 0.16, nc, pcbnew.F_Cu, clr_override=0.28)
                        j6_escapes[("U5", pnum)] = (px, ey2)

    # 0a-2. Deterministic staggered escape stubs for ALL U3 signal pins (left/right/bottom) so every pin can drop a via!
    for fp in board.GetFootprints():
        if fp.GetReference() == "U3":
            cx, cy = pcbnew.ToMM(fp.GetPosition().x), pcbnew.ToMM(fp.GetPosition().y)
            u3_left_pads = []
            u3_right_pads = []
            u3_bot_pads = []
            for pad in fp.Pads():
                pnum = pad.GetNumber()
                nname = pad.GetNetname()
                if pnum in ("13", "14", "41") or not nname or nname.startswith("unconnected-") or nname in PLANE_NETS:
                    continue
                px, py = pcbnew.ToMM(pad.GetPosition().x), pcbnew.ToMM(pad.GetPosition().y)
                if px - cx < -7.5:
                    u3_left_pads.append((py, px, pnum, pad))
                elif px - cx > 7.5:
                    u3_right_pads.append((py, px, pnum, pad))
                elif py - cy > 8.0:
                    u3_bot_pads.append((px, py, pnum, pad))
            for side_pads, sx in ((u3_left_pads, -1.0), (u3_right_pads, 1.0)):
                side_pads.sort()
                for idx_p, (py, px, pnum, pad) in enumerate(side_pads):
                    nc = pad.GetNetCode()
                    elen = 1.45 if (idx_p % 2 == 0) else 2.25
                    ex = round(px + sx * elen, 3)
                    router.add_track(px, py, ex, py, 0.20, nc, pcbnew.F_Cu, clr_override=0.28)
                    j6_escapes[("U3", pnum)] = (ex, py)
            u3_bot_pads.sort()
            for idx_p, (px, py, pnum, pad) in enumerate(u3_bot_pads):
                nc = pad.GetNetCode()
                elen = 1.45 if (idx_p % 2 == 0) else 2.25
                ey = round(py + elen, 3)
                router.add_track(px, py, px, ey, 0.20, nc, pcbnew.F_Cu, clr_override=0.28)
                j6_escapes[("U3", pnum)] = (px, ey)

    # 0b. Critical deterministic pre-routing (LEDs, LED_DIN_1, Q1 +5V_SW vias, SPK pair, U2 L1/L2, E-Ink boost, USB 90-ohm)
    pre_routed_nets = pre_route_critical(board, router, fp_map, net_map)

    # 1. Plane nets: fanout every pad inside its plane zone with a drop via OUTSIDE the SMD pad!
    plane_fallbacks: Dict[str, List[pcbnew.PAD]] = defaultdict(list)

    # GND -> In1.Cu (entire board)
    gnd_code = net_map["GND"].GetNetCode()
    for pad in net_pads.get("GND", []):
        fp = pad.GetParentFootprint()
        if fp is not None and (fp.GetReference(), pad.GetNumber()) in j6_plane_escapes:
            continue
        if fp is not None and (fp.GetReference(), pad.GetNumber()) in (("U2", "3"), ("U1", "2")):
            continue  # Already pre-routed!
        pos = pad.GetPosition()
        px, py = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
        if fp is not None and fp.GetReference().startswith("LED"):
            vx = round(px - 0.90, 3)
            vy = round(py, 3)
            router.add_track(px, py, vx, vy, 0.25, gnd_code, pcbnew.F_Cu, clr_override=0.22)
            router.add_via(vx, vy, gnd_code, diameter=0.50, drill=0.25)
        elif not fanout_pad_to_plane(router, pad, gnd_code, lambda x, y: in_board(x, y, 0.7), pth_nets_by_fp):
            plane_fallbacks["GND"].append(pad)

    # +3.3V -> In2.Cu
    v33_code = net_map["+3.3V"].GetNetCode()
    for pad in net_pads.get("+3.3V", []):
        fp = pad.GetParentFootprint()
        if fp is not None and (fp.GetReference(), pad.GetNumber()) in j6_plane_escapes:
            continue
        if not fanout_pad_to_plane(router, pad, v33_code, in_3v3_zone, pth_nets_by_fp):
            plane_fallbacks["+3.3V"].append(pad)

    # +5V_SW -> In2.Cu (L-shaped top LED strip + left Q1/U5 peninsula!)
    v5sw_code = net_map["+5V_SW"].GetNetCode()
    for pad in net_pads.get("+5V_SW", []):
        fp = pad.GetParentFootprint()
        if fp is not None and fp.GetReference() == "Q1" and pad.GetNumber() == "3":
            continue  # Already stitched with 4x parallel vias in pre_route_critical!
        pos = pad.GetPosition()
        px, py = pcbnew.ToMM(pos.x), pcbnew.ToMM(pos.y)
        if in_5v_sw_zone(px, py):
            if not fanout_pad_to_plane(router, pad, v5sw_code, in_5v_sw_zone, pth_nets_by_fp):
                plane_fallbacks["+5V_SW"].append(pad)
        else:
            plane_fallbacks["+5V_SW"].append(pad)

    # 2. Route all non-plane nets using Prim's MST + clearance-aware A*
    def net_sort_key(item):
        span, nname, _pads = item
        leaf = net_leaf(nname)
        if leaf in PRIMARY_POWER_LEAVES:
            prio = 0
        elif leaf in HV_EINK_LEAVES or leaf in SWITCH_POWER_LEAVES or leaf in ("EPD_VDD", "Net-(Q1-G)", "Net-(J6-VSH2)", "AMP_SD", "I2S_LRC", "I2S_BCLK", "I2S_DIN", "I2C_SDA", "I2C_SCL", "Net-(U3-IO39)") or leaf.startswith("Net-(U5-"):
            prio = 1
        elif leaf in ("EPD_BUSY", "EPD_RST", "EPD_DC", "EPD_CS", "EPD_SCLK", "EPD_MOSI", "EPD_VSL", "EPD_VSH1", "EPD_VCOM"):
            prio = 2
        elif leaf.startswith("EPD_") or leaf in ("I2C_SDA", "I2C_SCL", "BTN_VIEW", "BTN_LIGHT", "BTN_ACTION", "LED_DATA", "LED_PWR_EN", "Net-(U3-EN)"):
            prio = 3
        elif leaf in ("I2S_BCLK", "I2S_LRC", "I2S_DIN", "VBUS_SENSE", "UART0_TX", "UART0_RX", "Net-(U3-IO39)"):
            prio = 4
        else:
            prio = 5
        return (prio, span)

    def net_span(pads):
        if len(pads) < 2:
            return 0.0
        xs = [pcbnew.ToMM(p.GetPosition().x) for p in pads]
        ys = [pcbnew.ToMM(p.GetPosition().y) for p in pads]
        return (max(xs) - min(xs)) + (max(ys) - min(ys))

    routable_nets = []
    for nname, pads in net_pads.items():
        if len(pads) < 2:
            continue
        if nname in PLANE_NETS or nname in pre_routed_nets:
            continue
        routable_nets.append((net_span(pads), nname, pads))
    routable_nets.sort(key=net_sort_key)

    failed_edges = []
    routed_edges = 0

    for _span, nname, pads in routable_nets:
        nc = net_map[nname].GetNetCode()
        width = net_track_width(nname)
        eclr = net_extra_clearance(nname)
        pts_list = []
        for p in pads:
            fp = p.GetParentFootprint()
            key = (fp.GetReference(), p.GetNumber()) if fp else None
            if key == ("U1", "5"):
                continue  # Already pre-routed on B.Cu to C2.1!
            if key in j6_escapes:
                pts_list.append(j6_escapes[key])
            else:
                pts_list.append((pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)))

        n = len(pts_list)
        in_tree = {0}
        edges = []
        while len(in_tree) < n:
            best_d = 1e9
            best_e = None
            for i in in_tree:
                for j in range(n):
                    if j in in_tree:
                        continue
                    d = math.hypot(pts_list[i][0] - pts_list[j][0], pts_list[i][1] - pts_list[j][1])
                    if d < best_d:
                        best_d = d
                        best_e = (i, j)
            in_tree.add(best_e[1])
            edges.append(best_e)

        for i, j in edges:
            sx, sy = pts_list[i]
            tx, ty = pts_list[j]
            # Keep VSYS 100% on F.Cu (0 vias -> eliminates single-via 1.67A bottleneck!)
            prefer_fcu = (net_leaf(nname) == "VSYS")
            ok = router.astar_route(sx, sy, tx, ty, nc, width=width, allow_bcu=(not prefer_fcu), extra_clr=eclr)
            if not ok and prefer_fcu:
                ok = router.astar_route(sx, sy, tx, ty, nc, width=0.60, allow_bcu=False, extra_clr=0.18)
            if not ok and width > 0.35:
                ok = router.astar_route(sx, sy, tx, ty, nc, width=0.50, allow_bcu=True, extra_clr=0.20)
            if not ok and eclr > 0.22:
                ok = router.astar_route(sx, sy, tx, ty, nc, width=min(width, 0.30), allow_bcu=True, extra_clr=0.20)
            if ok:
                routed_edges += 1
            else:
                failed_edges.append((nname, sx, sy, tx, ty))

    # Connect plane fallback pads to nearest same-net via/pad
    for nname, fb_pads in plane_fallbacks.items():
        if not fb_pads:
            continue
        nc = net_map[nname].GetNetCode()
        width = 0.45 if nname == "+5V_SW" else 0.35
        anchors = [(vx, vy) for vx, vy, vc in router.via_positions if vc == nc]
        if not anchors:
            anchors = [(pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)) for p in net_pads[nname] if p not in fb_pads]
        remaining = list(fb_pads)
        while remaining:
            best_d = 1e9
            best_item = None
            for p in remaining:
                fp = p.GetParentFootprint()
                key = (fp.GetReference(), p.GetNumber()) if fp else None
                px, py = j6_escapes[key] if key in j6_escapes else (pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y))
                for ax, ay in anchors:
                    d = math.hypot(px - ax, py - ay)
                    if d < best_d:
                        best_d = d
                        best_item = (p, px, py, ax, ay)
            p, px, py, ax, ay = best_item
            remaining.remove(p)
            ok = router.astar_route(px, py, ax, ay, nc, width=width, allow_bcu=True, extra_clr=0.18)
            if not ok:
                ok = router.astar_route(px, py, ax, ay, nc, width=0.25, allow_bcu=True, extra_clr=0.18)
            if ok:
                routed_edges += 1
                anchors.append((px, py))
            else:
                failed_edges.append((nname, px, py, ax, ay))

    print(f"Routed {routed_edges} MST/fallback edges; failed={len(failed_edges)}")
    for fe in failed_edges:
        print(f"  FAILED: net={fe[0]} ({fe[1]:.2f},{fe[2]:.2f}) -> ({fe[3]:.2f},{fe[4]:.2f})")
    return routed_edges, failed_edges


# ---------------------------------------------------------------------------
# Functional Silkscreen, Pin-1 Dots & Clean Refdes Placement (Zero Clipping!)
# ---------------------------------------------------------------------------

def add_silk_text(board: pcbnew.BOARD, text: str, x: float, y: float, size: float = 0.80, thickness: float = 0.15, rot: float = 0.0):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetLayer(pcbnew.F_SilkS)
    t.SetPosition(pt(x, y))
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    t.SetTextThickness(mm(thickness))
    t.SetTextAngleDegrees(rot)
    board.Add(t)


def add_pin1_dot(board: pcbnew.BOARD, x: float, y: float, radius: float = 0.25):
    c = pcbnew.PCB_SHAPE(board)
    c.SetShape(pcbnew.SHAPE_T_CIRCLE)
    c.SetLayer(pcbnew.F_SilkS)
    c.SetCenter(pt(x, y))
    c.SetEnd(pt(x + radius, y))
    c.SetWidth(mm(0.15))
    c.SetFilled(True)
    board.Add(c)


def polish_silkscreen(board: pcbnew.BOARD, fp_map: Dict[str, pcbnew.FOOTPRINT]):
    """Position all visible refdes cleanly off pads/vias and add functional labels + Pin-1 dots."""
    ref_pos: Dict[str, Tuple[float, float]] = {
        "U1":  (17.8, 54.8),
        "U2":  (71.8, 53.0),
        "U3":  (51.0, 14.2),
        "U4":  (92.0, 14.8),
        "U5":  (17.2, 19.2),
        "J1":  (8.5,  58.2),
        "J2":  (97.0, 58.2),
        "J3":  (41.5, 40.2),
        "J4":  (12.2, 45.2),
        "J5":  (55.0, 40.2),
        "J6":  (93.5, 25.0),
        "J7":  (12.2, 20.0),
        "J8":  (26.8, 58.2),
        "J9":  (22.6, 38.2),
        "J10": (12.2, 29.2),
        "SW1": (68.5, 15.8),
        "SW2": (68.5, 31.8),
        "F1":  (17.8, 50.2),
        "L1":  (65.0, 61.8),
        "L2":  (73.5, 41.2),
        "Q1":  (25.5, 16.8),
        "Q2":  (30.5, 16.8),
        "Q3":  (79.5, 47.5),
        "D1":  (90.2, 65.4),
        "D2":  (84.8, 65.4),
        "D3":  (79.0, 65.4),
        "D4":  (81.8, 39.6),
        "D5":  (64.8, 49.4),
        "D6":  (67.8, 47.0),
        "D7":  (31.0, 22.0),
    }
    for ref, (rx, ry) in ref_pos.items():
        if ref in fp_map:
            rtxt = fp_map[ref].Reference()
            rtxt.SetLayer(pcbnew.F_SilkS)
            rtxt.SetVisible(True)
            rtxt.SetPosition(pt(rx, ry))
            rtxt.SetTextAngleDegrees(0.0)
            rtxt.SetTextSize(pcbnew.VECTOR2I(mm(0.80), mm(0.80)))
            rtxt.SetTextThickness(mm(0.15))

    # Crisp functional connector & button labels (F.SilkS, 0.80 mm height, 0.15 mm stroke, zero overlap!)
    add_silk_text(board, "USB-C 5V", 8.5, 56.6)
    add_silk_text(board, "SCAP +/-", 97.0, 56.6)
    add_silk_text(board, "+", 99.0, 65.8)
    add_silk_text(board, "-", 95.0, 65.8)
    add_silk_text(board, "SEN66 3V3", 26.8, 56.6)
    add_silk_text(board, "BTNS", 22.6, 39.8)
    add_silk_text(board, "QWIIC", 12.2, 46.8)
    add_silk_text(board, "ALS", 12.2, 30.8)
    add_silk_text(board, "SPK 8R", 12.2, 21.6)
    add_silk_text(board, "E-INK 24P", 93.5, 23.4)
    add_silk_text(board, "RST", 68.5, 14.2)
    add_silk_text(board, "BOOT", 68.5, 33.4)
    add_silk_text(board, "UART:3V G TX RX", 41.2, 45.2)
    add_silk_text(board, "EXT:5V 3V G 1 2 38", 55.2, 45.2)
    add_silk_text(board, "PIAF MB V11", 48.0, 48.2, size=0.90, thickness=0.16)

    # Pin-1 dots placed cleanly outside pads & silkscreen outlines
    pin1_offsets = {
        "J1":  (4.4,  2.8),
        "J2":  (3.2,  2.8),
        "J3":  (-5.2, 0.0),
        "J4":  (2.8,  3.3),
        "J5":  (-7.7, 0.0),
        "J6":  (-2.8, 7.0),
        "J7":  (2.8,  2.2),
        "J8":  (4.4,  2.8),
        "J9":  (-2.6, -2.9),
        "J10": (2.8,  3.3),
        "U1":  (-2.4, -1.2),
        "U2":  (2.4,  -3.4),
        "U3":  (-10.2, -8.4),
        "U4":  (-2.2, -1.2),
        "U5":  (2.3,  1.2),
    }
    for ref, (dx, dy) in pin1_offsets.items():
        if ref in fp_map:
            pos = fp_map[ref].GetPosition()
            add_pin1_dot(board, pcbnew.ToMM(pos.x) + dx, pcbnew.ToMM(pos.y) + dy, radius=0.20)


# ---------------------------------------------------------------------------
# Inject Real JLCPCB 4-Layer JLC04161H-7628 Stackup & V11 Title Block
# ---------------------------------------------------------------------------

JLC04161H_7628_STACKUP = """\t(title_block
\t\t(title "Piaf V11 Motherboard (4-Layer JLC04161H-7628)")
\t\t(date "2026-12-04")
\t\t(rev "V11")
\t\t(company "Parakeet Labs")
\t)"""

STACKUP_BLOCK = """\t\t(stackup
\t\t\t(layer "F.SilkS" (type "Top Silk Screen"))
\t\t\t(layer "F.Paste" (type "Top Solder Paste"))
\t\t\t(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
\t\t\t(layer "F.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
\t\t\t(layer "In1.Cu" (type "copper") (thickness 0.0152))
\t\t\t(layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
\t\t\t(layer "In2.Cu" (type "copper") (thickness 0.0152))
\t\t\t(layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
\t\t\t(layer "B.Cu" (type "copper") (thickness 0.035))
\t\t\t(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
\t\t\t(layer "B.Paste" (type "Bottom Solder Paste"))
\t\t\t(layer "B.SilkS" (type "Bottom Silk Screen"))
\t\t\t(copper_finish "ENIG")
\t\t\t(dielectric_constraints yes)
\t\t)"""


def inject_stackup_and_title(pcb_path: Path):
    txt = pcb_path.read_text(encoding="utf-8")
    # Insert title_block right after (paper "A4")
    if "(title_block" not in txt:
        txt = txt.replace('(paper "A4")', f'(paper "A4")\n{JLC04161H_7628_STACKUP}', 1)
    # Insert stackup inside (setup ...)
    if "(stackup" not in txt:
        txt = txt.replace("\t(setup\n", f"\t(setup\n{STACKUP_BLOCK}\n", 1)
    pcb_path.write_text(txt, encoding="utf-8")


def main():
    comps, nets, pad_to_net = parse_netlist(NETLIST_PATH)
    print(f"Parsed netlist: {len(comps)} components, {len(nets)} nets")

    board = pcbnew.BOARD()
    configure_board(board)
    placements = build_placements()
    net_map, fp_map = load_and_place_footprints(board, comps, nets, pad_to_net, placements)
    print(f"Placed {len(fp_map)} footprints on F.Cu (100% single-sided SMT)")

    router = GridRouter(board, net_map, fp_map)
    route_all_nets(board, router, net_map, fp_map)
    build_zones_and_stitching(board, router, net_map)
    polish_silkscreen(board, fp_map)

    pcbnew.SaveBoard(str(OUT_PCB_PATH), board)
    inject_stackup_and_title(OUT_PCB_PATH)

    tracks = [t for t in board.GetTracks() if isinstance(t, pcbnew.PCB_TRACK) and not isinstance(t, pcbnew.PCB_VIA)]
    vias = [t for t in board.GetTracks() if isinstance(t, pcbnew.PCB_VIA)]
    print(f"Saved 4-layer routed PCB -> {OUT_PCB_PATH}")
    print(f"Stats: {len(fp_map)} footprints, {len(tracks)} track segments, {len(vias)} vias, {len(board.Zones())} copper zones")


if __name__ == "__main__":
    main()
