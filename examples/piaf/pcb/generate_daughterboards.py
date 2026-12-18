#!/usr/bin/env python3
"""
Piaf V11 — Complete 4-Layer Daughterboards Generator (Schematics + Routed PCBs + BOM)
======================================================================================
Generates two prototype KiCad 10 4-layer daughterboard projects
matching the JLCPCB JLC04161H-7628 4-layer panel stackup (F.Cu / In1.Cu GND / In2.Cu GND / B.Cu):
  1. pcb/piaf_usbc/    (15.0 x 18.5 mm) — USB-C Power & Data Daughterboard (HRO TYPE-C-31-M-12 C165948, SMF6.0A C178260, USBLC6-2SC6 C7519)
  2. pcb/piaf_buttons/ (56.0 x  9.0 mm) — Top 3-Button Daughterboard (3x Omron B3FS-1002P C87038, J1 1:1 matching MB J9)

And writes:
  - pcb/BOM_DAUGHTERBOARDS_JLCPCB.csv (combined JLCPCB PCBA-ready BOM with verified LCSC C-codes)

Run with KiCad 10's bundled Python:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 pcb/generate_daughterboards.py
"""

from __future__ import annotations

import csv
import json
import math
import os
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pcbnew

ROOT_DIR = Path(__file__).resolve().parent
KICAD_SHARED = Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport")
KICAD_FP_DIR = KICAD_SHARED / "footprints"
KICAD_3D_DIR = KICAD_SHARED / "3dmodels"
CUSTOM_FP_DIR = ROOT_DIR / "piaf_motherboard" / "libs" / "Piaf_Custom.pretty"
VEML_STEP = ROOT_DIR.parent / "cad" / "exports" / "components" / "veml7700_als.step"

UUID_NS = uuid.UUID("7f3b9a12-4c8e-4d1a-9b2e-8a6f5c3d1e09")


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(UUID_NS, key))


def fmt(v: float) -> str:
    if abs(v) < 1e-9:
        v = 0.0
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


# ============================================================================
# KiCad 10 Schematic Generator Primitives (ERC-0 compliant)
# ============================================================================

@dataclass
class PinDef:
    number: str
    name: str
    etype: str
    x: float
    y: float
    angle: int
    length: float = 2.54
    hide: bool = False


@dataclass
class SymDef:
    lib_id: str
    ref_prefix: str
    value: str
    pins: List[PinDef]
    graphics: str
    is_power: bool = False
    hide_pin_numbers: bool = False
    hide_pin_names: bool = False
    pin_name_offset: float = 1.016
    ref_pos: Tuple[float, float] = (0.0, 5.08)
    val_pos: Tuple[float, float] = (0.0, -5.08)

    def pin_world_pos(self, pin_num: str, cx: float, cy: float, rot: int = 0) -> Tuple[float, float]:
        for p in self.pins:
            if p.number == pin_num:
                rad = math.radians(rot)
                rx = p.x * math.cos(rad) - p.y * math.sin(rad)
                ry = p.x * math.sin(rad) + p.y * math.cos(rad)
                return (round(cx + rx, 4), round(cy - ry, 4))
        raise KeyError(f"Pin {pin_num} not found in {self.lib_id}")

    def to_sexp(self) -> str:
        name = self.lib_id
        short_name = name.split(":")[-1]
        lines = [f'\t\t(symbol "{esc(name)}"']
        if self.is_power:
            lines.append("\t\t\t(power global)")
        if self.hide_pin_numbers:
            lines.append("\t\t\t(pin_numbers (hide yes))")
        if self.hide_pin_names:
            lines.append(f"\t\t\t(pin_names (offset {fmt(self.pin_name_offset)}) (hide yes))")
        else:
            lines.append(f"\t\t\t(pin_names (offset {fmt(self.pin_name_offset)}))")
        lines.append("\t\t\t(exclude_from_sim no)")
        lines.append(f"\t\t\t(in_bom {'no' if self.is_power else 'yes'})")
        lines.append(f"\t\t\t(on_board {'no' if self.is_power else 'yes'})")
        lines.append("\t\t\t(duplicate_pin_numbers_are_jumpers no)")

        rx, ry = self.ref_pos
        vx, vy = self.val_pos
        ref_hide = "\n\t\t\t\t(hide yes)" if self.is_power else ""
        lines.append(
            f'\t\t\t(property "Reference" "{esc(self.ref_prefix)}"\n'
            f"\t\t\t\t(at {fmt(rx)} {fmt(ry)} 0){ref_hide}\n"
            f"\t\t\t\t(effects (font (size 1.27 1.27)))\n"
            f"\t\t\t)"
        )
        lines.append(
            f'\t\t\t(property "Value" "{esc(self.value)}"\n'
            f"\t\t\t\t(at {fmt(vx)} {fmt(vy)} 0)\n"
            f"\t\t\t\t(effects (font (size 1.27 1.27)))\n"
            f"\t\t\t)"
        )
        for prop in ("Footprint", "Datasheet", "Description"):
            lines.append(
                f'\t\t\t(property "{prop}" ""\n'
                f"\t\t\t\t(at 0 0 0)\n"
                f"\t\t\t\t(hide yes)\n"
                f"\t\t\t\t(effects (font (size 1.27 1.27)))\n"
                f"\t\t\t)"
            )

        lines.append(f'\t\t\t(symbol "{esc(short_name)}_0_1"')
        for gl in self.graphics.strip().splitlines():
            lines.append("\t\t\t\t" + gl.strip())
        lines.append("\t\t\t)")

        lines.append(f'\t\t\t(symbol "{esc(short_name)}_1_1"')
        for p in self.pins:
            hide_s = " (hide yes)" if p.hide else ""
            lines.append(
                f"\t\t\t\t(pin {p.etype} line (at {fmt(p.x)} {fmt(p.y)} {p.angle}) (length {fmt(p.length)}){hide_s}\n"
                f'\t\t\t\t\t(name "{esc(p.name)}" (effects (font (size 1.016 1.016))))\n'
                f'\t\t\t\t\t(number "{esc(p.number)}" (effects (font (size 1.016 1.016))))\n'
                f"\t\t\t\t)"
            )
        lines.append("\t\t\t)")
        lines.append("\t\t\t(embedded_fonts no)")
        lines.append("\t\t)")
        return "\n".join(lines)


def rect_gfx(x1: float, y1: float, x2: float, y2: float, fill: str = "background") -> str:
    return (
        f"(rectangle (start {fmt(x1)} {fmt(y1)}) (end {fmt(x2)} {fmt(y2)})\n"
        f"\t(stroke (width 0.254) (type default))\n"
        f"\t(fill (type {fill}))\n"
        f")"
    )


def poly_gfx(pts: List[Tuple[float, float]], width: float = 0.254, fill: str = "none") -> str:
    pstr = " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in pts)
    return (
        f"(polyline (pts {pstr})\n"
        f"\t(stroke (width {fmt(width)}) (type default))\n"
        f"\t(fill (type {fill}))\n"
        f")"
    )


def build_symbol_library() -> Dict[str, SymDef]:
    libs: Dict[str, SymDef] = {}

    def reg(s: SymDef):
        libs[s.lib_id] = s

    # Power symbols
    reg(SymDef(
        lib_id="power:GND",
        ref_prefix="#PWR",
        value="GND",
        is_power=True,
        hide_pin_numbers=True,
        hide_pin_names=True,
        pin_name_offset=0,
        ref_pos=(0, -6.35),
        val_pos=(0, -3.81),
        pins=[PinDef("1", "GND", "power_in", 0, 0, 270, length=0)],
        graphics=poly_gfx([(0, 0), (0, -1.27), (1.27, -1.27), (0, -2.54), (-1.27, -1.27), (0, -1.27)]),
    ))

    for rail in ("+5V_RAW", "+3.3V"):
        reg(SymDef(
            lib_id=f"power:{rail}",
            ref_prefix="#PWR",
            value=rail,
            is_power=True,
            hide_pin_numbers=True,
            hide_pin_names=True,
            pin_name_offset=0,
            ref_pos=(0, -3.81),
            val_pos=(0, 3.81),
            pins=[PinDef("1", rail, "power_in", 0, 0, 90, length=0)],
            graphics="\n".join([
                poly_gfx([(-0.762, 1.27), (0, 2.54), (0.762, 1.27)]),
                poly_gfx([(0, 0), (0, 2.54)]),
            ]),
        ))

    reg(SymDef(
        lib_id="power:PWR_FLAG",
        ref_prefix="#FLG",
        value="PWR_FLAG",
        is_power=True,
        hide_pin_numbers=True,
        hide_pin_names=True,
        pin_name_offset=0,
        ref_pos=(0, 1.905),
        val_pos=(0, 3.81),
        pins=[PinDef("1", "pwr", "power_out", 0, 0, 90, length=0)],
        graphics=poly_gfx([(0, 0), (0, 1.27), (-1.016, 1.905), (0, 2.54), (1.016, 1.905), (0, 1.27)]),
    ))

    # Resistor (vertical: pin1 top +3.81, pin2 bottom -3.81)
    reg(SymDef(
        lib_id="Device:R",
        ref_prefix="R",
        value="R",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(2.54, 1.27),
        val_pos=(2.54, -1.27),
        pins=[
            PinDef("1", "~", "passive", 0, 3.81, 270, length=1.27),
            PinDef("2", "~", "passive", 0, -3.81, 90, length=1.27),
        ],
        graphics=rect_gfx(-1.016, 2.54, 1.016, -2.54, fill="none"),
    ))

    # Capacitor (vertical: pin1 top +3.81, pin2 bottom -3.81)
    reg(SymDef(
        lib_id="Device:C",
        ref_prefix="C",
        value="C",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(2.54, 1.27),
        val_pos=(2.54, -1.27),
        pins=[
            PinDef("1", "~", "passive", 0, 3.81, 270, length=2.794),
            PinDef("2", "~", "passive", 0, -3.81, 90, length=2.794),
        ],
        graphics="\n".join([
            poly_gfx([(-2.032, 0.762), (2.032, 0.762)], width=0.508),
            poly_gfx([(-2.032, -0.762), (2.032, -0.762)], width=0.508),
        ]),
    ))

    # TVS Diode (vertical: pin1=K top +3.81, pin2=A bottom -3.81 — matches D_SOD-123F: 1=K, 2=A)
    reg(SymDef(
        lib_id="Device:D_TVS",
        ref_prefix="D",
        value="SMF6.0A",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(2.54, 1.27),
        val_pos=(2.54, -1.27),
        pins=[
            PinDef("1", "K", "passive", 0, 3.81, 270, length=2.54),
            PinDef("2", "A", "passive", 0, -3.81, 90, length=2.54),
        ],
        graphics="\n".join([
            poly_gfx([(-1.27, -1.27), (1.27, -1.27), (0, 1.27), (-1.27, -1.27)], fill="none"),
            poly_gfx([(-1.27, 0.635), (-1.27, 1.27), (1.27, 1.27), (1.27, 1.905)]),
        ]),
    ))

    # Tactile Push Switch (pin1 left -5.08, pin2 right +5.08)
    reg(SymDef(
        lib_id="Switch:SW_Push",
        ref_prefix="SW",
        value="B3FS-1002P",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(0, 3.048),
        val_pos=(0, -2.54),
        pins=[
            PinDef("1", "1", "passive", -5.08, 0, 0, length=2.54),
            PinDef("2", "2", "passive", 5.08, 0, 180, length=2.54),
        ],
        graphics="\n".join([
            poly_gfx([(-2.54, 0.254), (2.54, 1.778)]),
            poly_gfx([(0, 1.27), (0, 2.54)]),
            poly_gfx([(-1.27, 2.54), (1.27, 2.54)]),
        ]),
    ))

    # Connectors with mounting pin MP
    def make_conn_mp(n: int, lib_id: str, val: str):
        total = n + 1  # pins 1..n + MP
        top_y = ((total - 1) / 2.0) * 2.54
        y_max = top_y + 2.54
        y_min = -top_y - 2.54
        pins = []
        for i in range(n):
            py = round(top_y - i * 2.54, 4)
            pins.append(PinDef(str(i + 1), f"Pin_{i+1}", "passive", 7.62, py, 180, length=2.54))
        pins.append(PinDef("MP", "MP", "passive", 7.62, round(top_y - n * 2.54, 4), 180, length=2.54))
        reg(SymDef(
            lib_id=lib_id,
            ref_prefix="J",
            value=val,
            ref_pos=(-1.27, y_max + 1.524),
            val_pos=(-1.27, y_min - 1.524),
            pins=pins,
            graphics=rect_gfx(-5.08, y_max, 5.08, y_min),
        ))

    make_conn_mp(4, "Connector_Generic:Conn_01x04_MP", "JST-SH4")
    make_conn_mp(6, "Connector_Generic:Conn_01x06_MP", "JST-GH6")

    # USB-C 16-pin Receptacle (HRO TYPE-C-31-M-12) — exact pad names matching footprint!
    usbc_pins_spec = [
        ("A4", "VBUS", "passive"),
        ("A9", "VBUS", "passive"),
        ("B4", "VBUS", "passive"),
        ("B9", "VBUS", "passive"),
        ("A5", "CC1", "passive"),
        ("B5", "CC2", "passive"),
        ("A6", "D+", "passive"),
        ("B6", "D+", "passive"),
        ("A7", "D-", "passive"),
        ("B7", "D-", "passive"),
        ("A8", "SBU1", "passive"),
        ("B8", "SBU2", "passive"),
        ("A1", "GND", "passive"),
        ("A12", "GND", "passive"),
        ("B1", "GND", "passive"),
        ("B12", "GND", "passive"),
        ("SH", "SHIELD", "passive"),
    ]
    n_u = len(usbc_pins_spec)
    top_u = ((n_u - 1) / 2.0) * 2.54
    usbc_pins = []
    for i, (pnum, pname, etype) in enumerate(usbc_pins_spec):
        usbc_pins.append(PinDef(pnum, pname, etype, 10.16, round(top_u - i * 2.54, 4), 180, length=2.54))
    reg(SymDef(
        lib_id="Connector:USB_C_Receptacle_USB2.0_16P",
        ref_prefix="J",
        value="TYPE-C-31-M-12",
        ref_pos=(0, top_u + 5.08),
        val_pos=(0, -top_u - 5.08),
        pins=usbc_pins,
        graphics=rect_gfx(-7.62, top_u + 2.54, 7.62, -top_u - 2.54),
    ))

    # USBLC6-2SC6 (SOT-23-6 USB ESD)
    reg(SymDef(
        lib_id="Power_Protection:USBLC6-2SC6",
        ref_prefix="D",
        value="USBLC6-2SC6",
        ref_pos=(0, 7.62),
        val_pos=(0, -7.62),
        pins=[
            PinDef("1", "IO1", "passive", -10.16, 2.54, 0, length=2.54),
            PinDef("3", "IO2", "passive", -10.16, -2.54, 0, length=2.54),
            PinDef("6", "IO1", "passive", 10.16, 2.54, 180, length=2.54),
            PinDef("4", "IO2", "passive", 10.16, -2.54, 180, length=2.54),
            PinDef("5", "VBUS", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("2", "GND", "power_in", 0, -7.62, 90, length=2.54),
        ],
        graphics=rect_gfx(-7.62, 5.08, 7.62, -5.08),
    ))

    # VEML7700-TT (I2C Ambient Light Sensor: 1=SCL, 2=VDD, 3=GND, 4=SDA)
    reg(SymDef(
        lib_id="Piaf:VEML7700-TT",
        ref_prefix="U",
        value="VEML7700-TT",
        ref_pos=(0, 8.89),
        val_pos=(0, -8.89),
        pins=[
            PinDef("1", "SCL", "passive", -10.16, 2.54, 0, length=2.54),
            PinDef("4", "SDA", "passive", -10.16, -2.54, 0, length=2.54),
            PinDef("2", "VDD", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("3", "GND", "power_in", 0, -7.62, 90, length=2.54),
        ],
        graphics=rect_gfx(-7.62, 5.08, 7.62, -5.08),
    ))

    return libs


class SheetBuilder:
    def __init__(self, project_name: str, title: str, libs: Dict[str, SymDef], paper: str = "A4"):
        self.project_name = project_name
        self.title = title
        self.libs = libs
        self.paper = paper
        self.root_uuid = det_uuid(f"root:{project_name}")
        self.used_libs: List[str] = []
        self.symbols: List[str] = []
        self.wires: List[str] = []
        self.labels: List[str] = []
        self.junctions: List[str] = []
        self.no_connects: List[str] = []
        self.texts: List[str] = []
        self._pwr_idx = 0
        self._flg_idx = 0
        self._seq = 0

    def _next_id(self, tag: str) -> str:
        self._seq += 1
        return det_uuid(f"{self.project_name}:{tag}:{self._seq}")

    def _use_lib(self, lib_id: str):
        if lib_id not in self.used_libs:
            self.used_libs.append(lib_id)

    def add_sym(
        self,
        lib_id: str,
        ref: str,
        value: str,
        x: float,
        y: float,
        rot: int = 0,
        footprint: str = "",
        lcsc: str = "",
        desc: str = "",
    ) -> Dict[str, Tuple[float, float]]:
        self._use_lib(lib_id)
        sdef = self.libs[lib_id]
        uid = self._next_id(f"sym:{ref}")
        rx = x + sdef.ref_pos[0]
        ry = y - sdef.ref_pos[1]
        vx = x + sdef.val_pos[0]
        vy = y - sdef.val_pos[1]
        ref_hide = "\n\t\t\t(hide yes)" if sdef.is_power else ""

        lines = [
            f'\t(symbol (lib_id "{esc(lib_id)}") (at {fmt(x)} {fmt(y)} {rot}) (unit 1)',
            "\t\t(exclude_from_sim no)",
            f"\t\t(in_bom {'no' if sdef.is_power else 'yes'})",
            f"\t\t(on_board {'no' if sdef.is_power else 'yes'})",
            "\t\t(dnp no)",
            f'\t\t(uuid "{uid}")',
            f'\t\t(property "Reference" "{esc(ref)}" (at {fmt(rx)} {fmt(ry)} 0){ref_hide} (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Value" "{esc(value)}" (at {fmt(vx)} {fmt(vy)} 0) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Footprint" "{esc(footprint)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Datasheet" "" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Description" "{esc(desc)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
        ]
        if lcsc:
            lines.append(
                f'\t\t(property "LCSC" "{esc(lcsc)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))'
            )
        for p in sdef.pins:
            puid = self._next_id(f"pin:{ref}:{p.number}")
            lines.append(f'\t\t(pin "{esc(p.number)}" (uuid "{puid}"))')
        lines.append("\t\t(instances")
        lines.append(f'\t\t\t(project "{esc(self.project_name)}"')
        lines.append(f'\t\t\t\t(path "/{self.root_uuid}" (reference "{esc(ref)}") (unit 1))')
        lines.append("\t\t\t)")
        lines.append("\t\t)")
        lines.append("\t)")
        self.symbols.append("\n".join(lines))

        return {p.number: sdef.pin_world_pos(p.number, x, y, rot) for p in sdef.pins}

    def add_pwr(self, rail: str, x: float, y: float, rot: int = 0):
        self._pwr_idx += 1
        ref = f"#PWR{self._pwr_idx:03d}"
        return self.add_sym(f"power:{rail}", ref, rail, x, y, rot=rot)

    def add_pwr_flag(self, x: float, y: float, rot: int = 0):
        self._flg_idx += 1
        ref = f"#FLG{self._flg_idx:03d}"
        return self.add_sym("power:PWR_FLAG", ref, "PWR_FLAG", x, y, rot=rot)

    def wire(self, p1: Tuple[float, float], p2: Tuple[float, float]):
        if abs(p1[0] - p2[0]) < 1e-4 and abs(p1[1] - p2[1]) < 1e-4:
            return
        uid = self._next_id("wire")
        self.wires.append(
            f"\t(wire (pts (xy {fmt(p1[0])} {fmt(p1[1])}) (xy {fmt(p2[0])} {fmt(p2[1])}))\n"
            f"\t\t(stroke (width 0) (type default))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def junction(self, pt: Tuple[float, float]):
        uid = self._next_id("junc")
        self.junctions.append(f'\t(junction (at {fmt(pt[0])} {fmt(pt[1])}) (diameter 0) (color 0 0 0 0) (uuid "{uid}"))')

    def label(self, text: str, pt: Tuple[float, float], angle: int = 0):
        uid = self._next_id(f"lbl:{text}")
        self.labels.append(
            f'\t(label "{esc(text)}" (at {fmt(pt[0])} {fmt(pt[1])} {angle})\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify left bottom))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def no_connect(self, pt: Tuple[float, float]):
        uid = self._next_id("nc")
        self.no_connects.append(f'\t(no_connect (at {fmt(pt[0])} {fmt(pt[1])}) (uuid "{uid}"))')

    def note(self, text: str, x: float, y: float, size: float = 1.5):
        uid = self._next_id("txt")
        self.texts.append(
            f'\t(text "{esc(text)}" (exclude_from_sim no) (at {fmt(x)} {fmt(y)} 0)\n'
            f"\t\t(effects (font (size {fmt(size)} {fmt(size)})) (justify left top))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def render(self) -> str:
        lines = [
            "(kicad_sch",
            "\t(version 20250114)",
            '\t(generator "piaf_daughterboards_gen")',
            '\t(generator_version "10.0")',
            f'\t(uuid "{self.root_uuid}")',
            f'\t(paper "{self.paper}")',
            "\t(title_block",
            f'\t\t(title "{esc(self.title)}")',
            '\t\t(date "2026-12-03")',
            '\t\t(rev "V11")',
            '\t\t(company "Piaf")',
            "\t)",
            "\t(lib_symbols",
        ]
        for lid in self.used_libs:
            lines.append(self.libs[lid].to_sexp())
        lines.append("\t)")
        lines.extend(self.texts)
        lines.extend(self.wires)
        lines.extend(self.junctions)
        lines.extend(self.labels)
        lines.extend(self.no_connects)
        lines.extend(self.symbols)
        lines.append("\t(sheet_instances")
        lines.append('\t\t(path "/" (page "1"))')
        lines.append("\t)")
        lines.append("\t(embedded_fonts no)")
        lines.append(")")
        return "\n".join(lines) + "\n"


# ============================================================================
# Project & fp-lib-table Writers
# ============================================================================

def write_project_files(proj_dir: Path, proj_name: str, min_hole_clr: float = 0.20, min_edge_clr: float = 0.30):
    proj_dir.mkdir(parents=True, exist_ok=True)

    # Copy ERC pin_map & severities from motherboard, add STRICT JLCPCB 4-layer PCB DRC design rules
    mb_pro = json.loads((ROOT_DIR / "piaf_motherboard" / "piaf_motherboard.kicad_pro").read_text("utf-8"))
    mb_pro["meta"]["filename"] = f"{proj_name}.kicad_pro"
    mb_pro["board"] = {
        "3dviewports": [],
        "design_settings": {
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
                "min_copper_edge_clearance": min_edge_clr,
                "min_hole_clearance": min_hole_clr,
                "min_hole_to_hole": 0.30,
                "min_microvia_diameter": 0.2,
                "min_microvia_drill": 0.1,
                "min_silk_clearance": 0.10,
                "min_silk_text_height": 0.80,
                "min_silk_text_thickness": 0.15,
                "min_through_hole_diameter": 0.20,
                "min_track_width": 0.127,
                "min_via_annular_width": 0.125,
                "min_via_diameter": 0.45,
                "solder_mask_clearance": 0.0,
                "solder_mask_min_width": 0.10,
            },
            "rule_severities": {
                "copper_edge_clearance": "error",
                "courtyards_overlap": "error",
                "hole_clearance": "error",
                "hole_to_hole": "error",
                "missing_courtyard": "warning",
                "silk_edge_clearance": "warning",
                "silk_over_copper": "warning",
                "silk_overlap": "warning",
                "solder_mask_bridge": "error",
            },
            "drc_exclusions": [],
        },
    }
    mb_pro["net_settings"] = {
        "classes": [
            {
                "clearance": 0.127,
                "name": "Default",
                "track_width": 0.2,
                "via_diameter": 0.45,
                "via_drill": 0.25,
            }
        ]
    }
    (proj_dir / f"{proj_name}.kicad_pro").write_text(json.dumps(mb_pro, indent=2) + "\n", encoding="utf-8")

    fp_lib_table = (
        "(fp_lib_table\n"
        "  (version 7)\n"
        '  (lib (name "Piaf_Custom")(type "KiCad")(uri "${KIPRJMOD}/../piaf_motherboard/libs/Piaf_Custom.pretty")(options "")(descr "Piaf custom LCSC datasheet footprints"))\n'
        ")\n"
    )
    (proj_dir / "fp-lib-table").write_text(fp_lib_table, encoding="utf-8")


# ============================================================================
# KiCad 10 PCB Builder Helpers (pcbnew native, 4-Layer JLC04161H-7628)
# ============================================================================

def mm(val: float) -> int:
    return pcbnew.FromMM(val)


def pt(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I_MM(x, y)


def init_4layer_board(pcb_path: Path, width_mm: float, height_mm: float, net_names: List[str], title: str = "Piaf V11 Daughterboard") -> Tuple[pcbnew.BOARD, Dict[str, pcbnew.NETINFO_ITEM]]:
    board = pcbnew.NewBoard(str(pcb_path))
    ds = board.GetDesignSettings()
    ds.SetCopperLayerCount(4)
    ds.SetBoardThickness(mm(1.6))

    tb = board.GetTitleBlock()
    tb.SetTitle(title)
    tb.SetRevision("V11")
    tb.SetDate("2026-12-04")
    tb.SetCompany("Piaf")

    # Add nets
    nets: Dict[str, pcbnew.NETINFO_ITEM] = {}
    for idx, name in enumerate(net_names, start=1):
        ni = pcbnew.NETINFO_ITEM(board, name, idx)
        board.Add(ni)
        nets[name] = ni

    # Edge.Cuts rectangle (0,0) -> (width_mm, height_mm)
    corners = [(0.0, 0.0), (width_mm, 0.0), (width_mm, height_mm), (0.0, height_mm)]
    for i in range(4):
        x1, y1 = corners[i]
        x2, y2 = corners[(i + 1) % 4]
        seg = pcbnew.PCB_SHAPE(board)
        seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
        seg.SetLayer(pcbnew.Edge_Cuts)
        seg.SetStart(pt(x1, y1))
        seg.SetEnd(pt(x2, y2))
        seg.SetWidth(mm(0.1))
        board.Add(seg)

    return board, nets


def place_fp(
    board: pcbnew.BOARD,
    nets: Dict[str, pcbnew.NETINFO_ITEM],
    lib_dir: Path,
    fp_name: str,
    lib_prefix: str,
    ref: str,
    val: str,
    x: float,
    y: float,
    rot: float = 0.0,
    side: str = "F.Cu",
    pin_nets: Optional[Dict[str, str]] = None,
    hide_ref: bool = False,
    ref_offset: Optional[Tuple[float, float]] = None,
) -> pcbnew.FOOTPRINT:
    fp = pcbnew.FootprintLoad(str(lib_dir), fp_name)
    if fp is None:
        raise FileNotFoundError(f"Could not load footprint {fp_name} from {lib_dir}")
    fp.SetFPID(pcbnew.LIB_ID(lib_prefix, fp_name))
    fp.SetReference(ref)
    fp.SetValue(val)
    board.Add(fp)
    fp.SetPosition(pt(x, y))
    fp.SetOrientationDegrees(rot)
    if side == "B.Cu":
        fp.Flip(pt(x, y), False)

    # Ensure Ref/Val silkscreen is tidy and doesn't collide with pads
    fp.Reference().SetVisible(not hide_ref)
    fp.Reference().SetTextSize(pcbnew.VECTOR2I_MM(0.8, 0.8))
    fp.Reference().SetTextThickness(mm(0.15))
    if ref_offset is not None:
        fp.Reference().SetPosition(pt(x + ref_offset[0], y + ref_offset[1]))
    fp.Value().SetVisible(False)

    # Keep model references portable across KiCad installations
    for m in fp.Models():
        m.m_Filename = (
            m.m_Filename
            .replace("${KICAD9_3DMODEL_DIR}", "${KICAD10_3DMODEL_DIR}")
            .replace("${KICAD8_3DMODEL_DIR}", "${KICAD10_3DMODEL_DIR}")
        )

    # Assign pad nets
    if pin_nets:
        for pad in fp.Pads():
            pnum = pad.GetNumber()
            if pnum in pin_nets and pin_nets[pnum]:
                pad.SetNet(nets[pin_nets[pnum]])

    return fp


def get_pad_pos(fp: pcbnew.FOOTPRINT, pin_num: str) -> List[Tuple[float, float]]:
    res = []
    for pad in fp.Pads():
        if pad.GetNumber() == pin_num:
            pos = pad.GetPosition()
            res.append((round(pcbnew.ToMM(pos.x), 4), round(pcbnew.ToMM(pos.y), 4)))
    if not res:
        raise KeyError(f"Pad {pin_num} not found on {fp.GetReference()}")
    return res


def add_track(board: pcbnew.BOARD, net: pcbnew.NETINFO_ITEM, pts: List[Tuple[float, float]], width_mm: float = 0.20, layer: int = pcbnew.F_Cu):
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]
        x2, y2 = pts[i + 1]
        if abs(x1 - x2) < 1e-4 and abs(y1 - y2) < 1e-4:
            continue
        tr = pcbnew.PCB_TRACK(board)
        tr.SetStart(pt(x1, y1))
        tr.SetEnd(pt(x2, y2))
        tr.SetWidth(mm(width_mm))
        tr.SetLayer(layer)
        tr.SetNet(net)
        board.Add(tr)


def add_via(board: pcbnew.BOARD, net: pcbnew.NETINFO_ITEM, x: float, y: float, dia_mm: float = 0.50, drill_mm: float = 0.25):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(pt(x, y))
    v.SetWidth(mm(dia_mm))
    v.SetDrill(mm(drill_mm))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    v.SetNet(net)
    board.Add(v)


def add_gnd_zone(board: pcbnew.BOARD, net: pcbnew.NETINFO_ITEM, width_mm: float, height_mm: float, layer: int, inset: float = 0.35, clearance: float = 0.15, solid_pads: bool = False):
    zone = pcbnew.ZONE(board)
    zone.SetNet(net)
    zone.SetLayer(layer)
    zone.SetLocalClearance(mm(clearance))
    zone.SetMinThickness(mm(0.15))
    if solid_pads:
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    else:
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
        zone.SetThermalReliefGap(mm(0.20))
        zone.SetThermalReliefSpokeWidth(mm(0.25))
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    outline = zone.Outline()
    outline.NewOutline()
    outline.Append(mm(inset), mm(inset))
    outline.Append(mm(width_mm - inset), mm(inset))
    outline.Append(mm(width_mm - inset), mm(height_mm - inset))
    outline.Append(mm(inset), mm(height_mm - inset))
    board.Add(zone)
    return zone


def add_4layer_gnd_planes(board: pcbnew.BOARD, gnd_net: pcbnew.NETINFO_ITEM, width_mm: float, height_mm: float, inset: float = 0.35, clearance: float = 0.15):
    """Add 4-layer GND copper pours (F.Cu, In1.Cu, In2.Cu, B.Cu) with thermal reliefs and >=0.35mm edge pullback."""
    for layer in (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu):
        add_gnd_zone(board, gnd_net, width_mm, height_mm, layer, inset=inset, clearance=clearance, solid_pads=False)


def add_silk_text(board: pcbnew.BOARD, text: str, x: float, y: float, layer: int = pcbnew.F_SilkS, size: float = 0.8):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(text)
    t.SetPosition(pt(x, y))
    t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I_MM(size, size))
    t.SetTextThickness(mm(0.15))
    if layer == pcbnew.B_SilkS:
        t.SetMirrored(True)
    board.Add(t)


def add_silk_dot(board: pcbnew.BOARD, x: float, y: float, layer: int = pcbnew.F_SilkS, radius: float = 0.22):
    """Draw a filled circular Pin-1 orientation marker on silkscreen."""
    c = pcbnew.PCB_SHAPE(board)
    c.SetShape(pcbnew.SHAPE_T_CIRCLE)
    c.SetLayer(layer)
    c.SetCenter(pt(x, y))
    c.SetEnd(pt(x + radius, y))
    c.SetWidth(mm(0.15))
    c.SetFilled(True)
    board.Add(c)


# ============================================================================
# BOARD 1: USB-C Power & Data Daughterboard (pcb/piaf_usbc, 15.0 x 18.5 mm, 4L)
# ============================================================================

def build_board_usbc(libs: Dict[str, SymDef]) -> List[Tuple[str, str, str, str, str]]:
    proj_name = "piaf_usbc"
    proj_dir = ROOT_DIR / proj_name
    write_project_files(proj_dir, proj_name, min_hole_clr=0.20, min_edge_clr=0.30)

    # Create local Piaf_USBC.pretty with edge-safe F.SilkS variant of official KiCad HRO TYPE-C-31-M-12
    # (100% identical pads, NPTH pegs, PTH shield slots, F.Fab, F.CrtYd & 3D STEP model; only clips overhanging Y>3.20 F.SilkS!)
    usbc_lib_dir = proj_dir / "libs" / "Piaf_USBC.pretty"
    usbc_lib_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "fp-lib-table").write_text(
        "(fp_lib_table\n"
        "  (version 7)\n"
        '  (lib (name "Piaf_Custom")(type "KiCad")(uri "${KIPRJMOD}/../piaf_motherboard/libs/Piaf_Custom.pretty")(options "")(descr "Piaf custom LCSC datasheet footprints"))\n'
        '  (lib (name "Piaf_USBC")(type "KiCad")(uri "${KIPRJMOD}/libs/Piaf_USBC.pretty")(options "")(descr "Piaf USB-C edge-trimmed silkscreen footprint"))\n'
        ")\n",
        encoding="utf-8",
    )
    hro_txt = (KICAD_FP_DIR / "Connector_USB.pretty" / "USB_C_Receptacle_HRO_TYPE-C-31-M-12.kicad_mod").read_text("utf-8")
    hro_txt = hro_txt.replace('"USB_C_Receptacle_HRO_TYPE-C-31-M-12"', '"USB_C_Receptacle_HRO_TYPE-C-31-M-12_Edge"')
    # Trim the two side silkscreen segments from Y=3.9 -> Y=3.2 and remove the overhanging front bar at Y=3.9
    hro_txt = hro_txt.replace("(end -4.7 3.9)", "(end -4.7 3.2)")
    hro_txt = hro_txt.replace("(end 4.7 3.9)", "(end 4.7 3.2)")
    hro_txt = hro_txt.replace("(start -4.7 3.9)\n\t\t(end 4.7 3.2)", "(start -4.7 3.2)\n\t\t(end -4.7 3.2)")
    (usbc_lib_dir / "USB_C_Receptacle_HRO_TYPE-C-31-M-12_Edge.kicad_mod").write_text(hro_txt, encoding="utf-8")

    # --- 1. Schematic ---
    sb = SheetBuilder(proj_name, "Piaf V11 — USB-C Power & Data Daughterboard (15.0 x 18.5 mm, 4L)", libs)
    sb.note(
        "PIAF V11 — USB-C Power & Data Daughterboard (15.0 x 18.5 mm, 4-Layer JLC04161H-7628)\n"
        "HRO TYPE-C-31-M-12 (C165948) + 2x 5.1k CC1/CC2 + USBLC6-2SC6 ESD + SMF6.0A TVS (C178260)\n"
        "J2 JST-GH 6p (power-symmetric, 1:1 MB J1): 1=+5V_RAW, 2=GND, 3=USB_DP, 4=USB_DN, 5=GND, 6=+5V_RAW",
        20, 15, 1.4,
    )

    j1_p = sb.add_sym(
        "Connector:USB_C_Receptacle_USB2.0_16P", "J1", "TYPE-C-31-M-12", 63.5, 96.52,
        footprint="Piaf_USBC:USB_C_Receptacle_HRO_TYPE-C-31-M-12_Edge",
        lcsc="C165948", desc="HRO TYPE-C-31-M-12 16-pin USB-C Receptacle (5A)"
    )
    r1_p = sb.add_sym(
        "Device:R", "R1", "5.1k", 111.76, 86.36,
        footprint="Resistor_SMD:R_0402_1005Metric", lcsc="C25905", desc="5.1k 0402 CC1 Pull-Down"
    )
    r2_p = sb.add_sym(
        "Device:R", "R2", "5.1k", 124.46, 86.36,
        footprint="Resistor_SMD:R_0402_1005Metric", lcsc="C25905", desc="5.1k 0402 CC2 Pull-Down"
    )
    d1_p = sb.add_sym(
        "Power_Protection:USBLC6-2SC6", "D1", "USBLC6-2SC6", 157.48, 96.52,
        footprint="Package_TO_SOT_SMD:SOT-23-6", lcsc="C7519", desc="USB 2.0 ESD Protection SOT-23-6"
    )
    d2_p = sb.add_sym(
        "Device:D_TVS", "D2", "SMF6.0A", 137.16, 66.04,
        footprint="Diode_SMD:D_SOD-123F", lcsc="C178260", desc="6.0V TVS Diode SOD-123FL (Vrwm=6.0V)"
    )
    j2_p = sb.add_sym(
        "Connector_Generic:Conn_01x06_MP", "J2", "JST-GH6_USBC", 210.82, 93.98, rot=180,
        footprint="Connector_JST:JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal",
        lcsc="C133065", desc="JST-GH 6-pin SMD Horizontal (Power-Symmetric)"
    )

    # Wire J1 VBUS (A4, A9, B4, B9) -> +5V_RAW
    vbus_x = 81.28
    for p in ("A4", "A9", "B4", "B9"):
        sb.wire(j1_p[p], (vbus_x, j1_p[p][1]))
    sb.wire((vbus_x, j1_p["A4"][1]), (vbus_x, j1_p["B9"][1]))
    for p in ("A9", "B4"):
        sb.junction((vbus_x, j1_p[p][1]))
    sb.wire((vbus_x, j1_p["A4"][1]), (vbus_x, 58.42))
    sb.add_pwr("+5V_RAW", vbus_x, 58.42)
    sb.add_pwr_flag(vbus_x + 5.08, 58.42)
    sb.wire((vbus_x, 58.42), (vbus_x + 5.08, 58.42))
    sb.junction((vbus_x, 58.42))

    # CC1 & CC2 -> R1 & R2 -> GND
    sb.wire(j1_p["A5"], (r1_p["1"][0], j1_p["A5"][1]))
    sb.wire((r1_p["1"][0], j1_p["A5"][1]), r1_p["1"])
    sb.label("CC1", (88.9, j1_p["A5"][1]))
    sb.add_pwr("GND", r1_p["2"][0], r1_p["2"][1])

    sb.wire(j1_p["B5"], (r2_p["1"][0], j1_p["B5"][1]))
    sb.wire((r2_p["1"][0], j1_p["B5"][1]), r2_p["1"])
    sb.label("CC2", (88.9, j1_p["B5"][1]))
    sb.add_pwr("GND", r2_p["2"][0], r2_p["2"][1])

    # D+ (A6, B6) & D- (A7, B7) -> labels USB_DP, USB_DN
    dp_x = 83.82
    sb.wire(j1_p["A6"], (dp_x, j1_p["A6"][1]))
    sb.wire(j1_p["B6"], (dp_x, j1_p["B6"][1]))
    sb.wire((dp_x, j1_p["A6"][1]), (dp_x, j1_p["B6"][1]))
    sb.wire((dp_x, j1_p["A6"][1]), (93.98, j1_p["A6"][1]))
    sb.junction((dp_x, j1_p["A6"][1]))
    sb.label("USB_DP", (93.98, j1_p["A6"][1]))

    dm_x = 86.36
    sb.wire(j1_p["A7"], (dm_x, j1_p["A7"][1]))
    sb.wire(j1_p["B7"], (dm_x, j1_p["B7"][1]))
    sb.wire((dm_x, j1_p["A7"][1]), (dm_x, j1_p["B7"][1]))
    sb.wire((dm_x, j1_p["A7"][1]), (93.98, j1_p["A7"][1]))
    sb.junction((dm_x, j1_p["A7"][1]))
    sb.label("USB_DN", (93.98, j1_p["A7"][1]))

    # SBU1, SBU2 -> No Connect
    sb.no_connect(j1_p["A8"])
    sb.no_connect(j1_p["B8"])

    # J1 GND (A1, A12, B1, B12, SH) -> GND + PWR_FLAG
    gnd_x = 81.28
    for p in ("A1", "A12", "B1", "B12", "SH"):
        sb.wire(j1_p[p], (gnd_x, j1_p[p][1]))
    sb.wire((gnd_x, j1_p["A1"][1]), (gnd_x, j1_p["SH"][1] + 5.08))
    for p in ("A12", "B1", "B12", "SH"):
        sb.junction((gnd_x, j1_p[p][1]))
    sb.add_pwr("GND", gnd_x, j1_p["SH"][1] + 5.08)
    sb.wire((gnd_x, j1_p["SH"][1] + 5.08), (gnd_x + 5.08, j1_p["SH"][1] + 5.08))
    sb.junction((gnd_x, j1_p["SH"][1] + 5.08))
    sb.add_pwr_flag(gnd_x + 5.08, j1_p["SH"][1] + 5.08)

    # D2 (SMF6.0A) across +5V_RAW and GND
    sb.add_pwr("+5V_RAW", d2_p["1"][0], d2_p["1"][1])
    sb.add_pwr("GND", d2_p["2"][0], d2_p["2"][1])

    # D1 (USBLC6-2SC6): IO1 (pin 1) = USB_DN, IO2 (pin 4) = USB_DP (pins 6 & 3 internally shorted to 1 & 4; NC for zero-via coupled F.Cu diff pair!)
    sb.add_pwr("+5V_RAW", d1_p["5"][0], d1_p["5"][1])
    sb.add_pwr("GND", d1_p["2"][0], d1_p["2"][1])
    sb.wire(d1_p["1"], (d1_p["1"][0] - 7.62, d1_p["1"][1]))
    sb.label("USB_DN", (d1_p["1"][0] - 7.62, d1_p["1"][1]))
    sb.no_connect(d1_p["3"])
    sb.no_connect(d1_p["6"])
    sb.wire(d1_p["4"], (d1_p["4"][0] + 7.62, d1_p["4"][1]))
    sb.label("USB_DP", (d1_p["4"][0] + 7.62, d1_p["4"][1]))

    # J2 (JST-GH 6-pin, power-symmetric matching MB J1 1:1):
    # Pin1=+5V_RAW, Pin2=GND, Pin3=USB_DP, Pin4=USB_DN, Pin5=GND, Pin6=+5V_RAW, MP=GND
    sb.wire(j2_p["1"], (j2_p["1"][0] - 5.08, j2_p["1"][1]))
    sb.add_pwr("+5V_RAW", j2_p["1"][0] - 5.08, j2_p["1"][1])

    sb.wire(j2_p["2"], (j2_p["2"][0] - 5.08, j2_p["2"][1]))
    sb.add_pwr("GND", j2_p["2"][0] - 5.08, j2_p["2"][1])

    sb.wire(j2_p["3"], (j2_p["3"][0] - 10.16, j2_p["3"][1]))
    sb.label("USB_DP", (j2_p["3"][0] - 10.16, j2_p["3"][1]))

    sb.wire(j2_p["4"], (j2_p["4"][0] - 10.16, j2_p["4"][1]))
    sb.label("USB_DN", (j2_p["4"][0] - 10.16, j2_p["4"][1]))

    sb.wire(j2_p["5"], (j2_p["5"][0] - 5.08, j2_p["5"][1]))
    sb.add_pwr("GND", j2_p["5"][0] - 5.08, j2_p["5"][1])

    sb.wire(j2_p["6"], (j2_p["6"][0] - 5.08, j2_p["6"][1]))
    sb.add_pwr("+5V_RAW", j2_p["6"][0] - 5.08, j2_p["6"][1])

    sb.wire(j2_p["MP"], (j2_p["MP"][0] - 5.08, j2_p["MP"][1]))
    sb.add_pwr("GND", j2_p["MP"][0] - 5.08, j2_p["MP"][1])

    (proj_dir / f"{proj_name}.kicad_sch").write_text(sb.render(), encoding="utf-8")

    # --- 2. PCB (15.0 x 18.5 mm, 4-layer JLC04161H-7628, 100% single-sided F.Cu SMT!) ---
    board, nets = init_4layer_board(
        proj_dir / f"{proj_name}.kicad_pcb", 15.0, 18.5,
        ["GND", "+5V_RAW", "CC1", "CC2", "USB_DP", "USB_DN"],
        title="Piaf V11 — USB-C Daughterboard (4L)",
    )

    # J1: HRO TYPE-C-31-M-12 (C165948) on F.Cu at (7.50, 15.10), rot=0 (0.25mm lip overhang into case cutout, zero CrtYd overlap with D1!)
    j1 = place_fp(
        board, nets, usbc_lib_dir,
        "USB_C_Receptacle_HRO_TYPE-C-31-M-12_Edge", "Piaf_USBC",
        "J1", "TYPE-C-31-M-12", 7.50, 15.10, rot=0.0, side="F.Cu",
        pin_nets={
            "A1": "GND", "A12": "GND", "B1": "GND", "B12": "GND", "SH": "GND",
            "A4": "+5V_RAW", "A9": "+5V_RAW", "B4": "+5V_RAW", "B9": "+5V_RAW",
            "A5": "CC1", "B5": "CC2",
            "A6": "USB_DP", "B6": "USB_DP",
            "A7": "USB_DN", "B7": "USB_DN",
        },
        hide_ref=True,
    )

    # J2: JST-GH 6-pin on F.Cu at (7.50, 3.00), rot=180 (power-symmetric matching MB J1 1:1)
    j2 = place_fp(
        board, nets, KICAD_FP_DIR / "Connector_JST.pretty",
        "JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal", "Connector_JST",
        "J2", "JST-GH6_USBC", 7.50, 3.00, rot=180.0, side="F.Cu",
        pin_nets={"1": "+5V_RAW", "2": "GND", "3": "USB_DP", "4": "USB_DN", "5": "GND", "6": "+5V_RAW", "MP": "GND"},
        hide_ref=True,
    )

    # D1: USBLC6-2SC6 ESD on F.Cu at (7.50, 8.04), rot=0 (CrtYd Y=[6.30, 9.78] — 100% clear of J2=6.25 & J1=9.83!)
    # Pin 1 (left-top) = USB_DN, Pin 2 (left-mid) = GND, Pin 4 (right-bot) = USB_DP, Pin 5 (right-mid) = +5V_RAW
    d1 = place_fp(
        board, nets, KICAD_FP_DIR / "Package_TO_SOT_SMD.pretty",
        "SOT-23-6", "Package_TO_SOT_SMD",
        "D1", "USBLC6-2SC6", 7.50, 8.04, rot=0.0, side="F.Cu",
        pin_nets={"1": "USB_DN", "2": "GND", "4": "USB_DP", "5": "+5V_RAW"},
        hide_ref=True,
    )

    # D2: SMF6.0A 6.0V TVS (C178260) on F.Cu right of D1 at (12.20, 8.04), rot=0 (1=K/+5V_RAW, 2=A/GND)
    d2 = place_fp(
        board, nets, KICAD_FP_DIR / "Diode_SMD.pretty",
        "D_SOD-123F", "Diode_SMD",
        "D2", "SMF6.0A", 12.20, 8.04, rot=0.0, side="F.Cu",
        pin_nets={"1": "+5V_RAW", "2": "GND"},
        hide_ref=True,
    )

    # R1 (CC1) & R2 (CC2) 5.1k 0402 on F.Cu left of D1
    r1 = place_fp(
        board, nets, KICAD_FP_DIR / "Resistor_SMD.pretty",
        "R_0402_1005Metric", "Resistor_SMD",
        "R1", "5.1k", 3.80, 8.04, rot=90.0, side="F.Cu",
        pin_nets={"1": "CC1", "2": "GND"},
        hide_ref=True,
    )
    r2 = place_fp(
        board, nets, KICAD_FP_DIR / "Resistor_SMD.pretty",
        "R_0402_1005Metric", "Resistor_SMD",
        "R2", "5.1k", 2.00, 8.04, rot=90.0, side="F.Cu",
        pin_nets={"1": "CC2", "2": "GND"},
        hide_ref=True,
    )

    def p0(fp, num):
        return get_pad_pos(fp, num)[0]

    # Exact pad coordinates
    a4, a5, a6, a7, a9 = p0(j1, "A4"), p0(j1, "A5"), p0(j1, "A6"), p0(j1, "A7"), p0(j1, "A9")
    b5, b6, b7 = p0(j1, "B5"), p0(j1, "B6"), p0(j1, "B7")
    d1_1, d1_2, d1_3, d1_4, d1_5, d1_6 = [p0(d1, str(i)) for i in range(1, 7)]
    d2_1, d2_2 = p0(d2, "1"), p0(d2, "2")
    r1_1, r1_2 = p0(r1, "1"), p0(r1, "2")
    r2_1, r2_2 = p0(r2, "1"), p0(r2, "2")
    j2_1, j2_2, j2_3, j2_4, j2_5, j2_6 = [p0(j2, str(i)) for i in range(1, 7)]

    # --- 1. USB 90-ohm Differential Pair (100% F.Cu over solid In1.Cu GND, ZERO vias, <0.5mm skew!) ---
    # JLC04161H-7628 H=0.2104mm -> W=0.22mm, S=0.16mm (0.38mm pitch -> ~90 ohm diff microstrip)
    # Tightly coupled straight up the 1.20mm center corridor of D1 (X=7.31 & X=7.69)!
    # USB_DN: bridge A7 <-> B7 south under J1 body on F.Cu (Y=12.02, tight stub), then coupled at X=7.31 -> tap D1.1 -> J2.4
    add_track(board, nets["USB_DN"], [a7, (a7[0], 11.92), (a7[0] - 0.10, 12.02), (b7[0] + 0.10, 12.02), (b7[0], 11.92), b7], width_mm=0.20, layer=pcbnew.F_Cu)
    add_track(board, nets["USB_DN"], [b7, (b7[0], 10.05), (7.31, 9.49), (7.31, 6.20), (j2_4[0], 5.765), j2_4], width_mm=0.22, layer=pcbnew.F_Cu)
    add_track(board, nets["USB_DN"], [(7.31, d1_1[1]), d1_1], width_mm=0.20, layer=pcbnew.F_Cu)

    # USB_DP: bridge A6 <-> B6 north of A7 on F.Cu, then coupled at X=7.69 -> tap D1.4 -> J2.3
    add_track(board, nets["USB_DP"], [a6, (a6[0], 10.10), (a6[0] + 0.15, 9.95), (b6[0] - 0.15, 9.95), (b6[0], 10.10), b6], width_mm=0.20, layer=pcbnew.F_Cu)
    add_track(board, nets["USB_DP"], [(7.69, 9.95), (7.69, 6.20), (j2_3[0], 5.765), j2_3], width_mm=0.22, layer=pcbnew.F_Cu)
    add_track(board, nets["USB_DP"], [(7.69, d1_4[1]), d1_4], width_mm=0.20, layer=pcbnew.F_Cu)

    # --- 2. CC1 & CC2 (5.1k pull-downs, 45-deg miters, GND return vias <= 1.2mm from transitions) ---
    # CC1: J1.A5 (6.25, 11.055) -> via (6.25, 9.95) -> B.Cu south of A4 via at Y=10.65 -> via (3.70, 9.55) -> R1.1
    add_track(board, nets["CC1"], [a5, (a5[0], 9.95)], width_mm=0.20, layer=pcbnew.F_Cu)
    add_via(board, nets["CC1"], a5[0], 9.95)
    add_track(board, nets["CC1"], [(a5[0], 9.95), (5.85, 10.65), (4.00, 10.65), (3.70, 10.35), (3.70, 9.55)], width_mm=0.20, layer=pcbnew.B_Cu)
    add_via(board, nets["CC1"], 3.70, 9.55)
    add_track(board, nets["CC1"], [(3.70, 9.55), (r1_1[0], 9.45), r1_1], width_mm=0.20, layer=pcbnew.F_Cu)

    # CC2: J1.B5 (9.25, 11.055) -> via -> B.Cu -> via -> R2.1 (2.00, 8.55)
    add_track(board, nets["CC2"], [b5, (b5[0], 9.85)], width_mm=0.20, layer=pcbnew.F_Cu)
    add_via(board, nets["CC2"], b5[0], 9.85)
    add_track(board, nets["CC2"], [(b5[0], 9.85), (9.55, 10.15), (9.55, 13.30), (9.05, 13.80), (2.30, 13.80), (2.00, 13.50), (2.00, 9.55)], width_mm=0.20, layer=pcbnew.B_Cu)
    add_via(board, nets["CC2"], 2.00, 9.55)
    add_track(board, nets["CC2"], [(2.00, 9.55), r2_1], width_mm=0.20, layer=pcbnew.F_Cu)

    # --- 3. +5V_RAW Power Bus (wide 0.60 mm, connects J1 A4/B9 & A9/B4, D2.1, D1.5, J2.1 & J2.6) ---
    # Right side F.Cu: J1.A9/B4 -> D2.1 -> D1.5 (F.Cu, zero vias!) & J2.1
    add_track(board, nets["+5V_RAW"], [a9, (a9[0], 10.00), (10.625, 9.375), (10.625, d2_1[1]), d2_1], width_mm=0.50, layer=pcbnew.F_Cu)
    add_track(board, nets["+5V_RAW"], [d2_1, d1_5], width_mm=0.35, layer=pcbnew.F_Cu)
    add_track(board, nets["+5V_RAW"], [d2_1, (10.625, d2_1[1]), (10.625, j2_1[1]), j2_1], width_mm=0.60, layer=pcbnew.F_Cu)

    # Left side: J1.A4/B9 -> via (5.05, 9.85) -> B.Cu at X=4.375 -> via (j2_6[0], 6.20) -> J2.6, plus B.Cu tie to right bus (10.625, 6.20)
    add_track(board, nets["+5V_RAW"], [a4, (5.05, 9.85)], width_mm=0.45, layer=pcbnew.F_Cu)
    add_via(board, nets["+5V_RAW"], 5.05, 9.85, dia_mm=0.55, drill_mm=0.25)
    add_track(board, nets["+5V_RAW"], [(5.05, 9.85), (4.375, 9.175), (j2_6[0], 6.20)], width_mm=0.55, layer=pcbnew.B_Cu)
    add_via(board, nets["+5V_RAW"], j2_6[0], 6.20, dia_mm=0.55, drill_mm=0.25)
    add_track(board, nets["+5V_RAW"], [(j2_6[0], 6.20), j2_6], width_mm=0.55, layer=pcbnew.F_Cu)
    add_via(board, nets["+5V_RAW"], 10.625, 6.20, dia_mm=0.55, drill_mm=0.25)
    add_track(board, nets["+5V_RAW"], [(j2_6[0], 6.20), (10.625, 6.20)], width_mm=0.55, layer=pcbnew.B_Cu)

    # --- 4. GND Fanout & Return-Path Stitching Vias (every signal/power via has a GND via <= 1.5mm!) ---
    # D1.2 (GND) fanout via at (5.35, 8.04) — 1.01 mm from pad center, ZERO via-in-pad!
    add_track(board, nets["GND"], [d1_2, (5.35, d1_2[1])], width_mm=0.25, layer=pcbnew.F_Cu)
    add_via(board, nets["GND"], 5.35, d1_2[1], dia_mm=0.50, drill_mm=0.25)

    for vx, vy in [
        (1.50, 1.50), (13.50, 1.50),
        (1.50, 6.00), (3.30, 6.20), (9.80, 6.95), (13.50, 6.00),
        (1.00, 9.55), (2.85, 9.55), (5.20, 9.00), (9.85, 8.95), (13.50, 9.80),
        (1.50, 14.00), (13.50, 14.00), (7.50, 15.50),
    ]:
        add_via(board, nets["GND"], vx, vy, dia_mm=0.50, drill_mm=0.25)

    # 4-Layer GND planes (F.Cu, In1.Cu, In2.Cu, B.Cu) with thermal reliefs & 0.35mm edge pullback
    add_4layer_gnd_planes(board, nets["GND"], 15.0, 18.5, inset=0.35, clearance=0.15)

    # Silkscreen: Pin-1 dot near J2.1 + clear functional labels (zero silk overlap, zero via collisions!)
    add_silk_dot(board, 11.65, 5.55, pcbnew.F_SilkS, radius=0.22)
    add_silk_text(board, "5V", 13.00, 5.55, pcbnew.F_SilkS, size=0.8)
    add_silk_text(board, "PIAF USBC V11", 7.50, 2.20, pcbnew.B_SilkS, size=0.8)
    add_silk_text(board, "USB-C 5V", 7.50, 16.80, pcbnew.B_SilkS, size=0.8)

    pcb_file = str(proj_dir / f"{proj_name}.kicad_pcb")
    pcbnew.SaveBoard(pcb_file, board)
    board = pcbnew.LoadBoard(pcb_file)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(pcb_file, board)

    return [
        ("piaf_usbc", "TYPE-C-31-M-12", "J1", "Piaf_USBC:USB_C_Receptacle_HRO_TYPE-C-31-M-12_Edge", "C165948"),
        ("piaf_usbc", "5.1k", "R1,R2", "Resistor_SMD:R_0402_1005Metric", "C25905"),
        ("piaf_usbc", "USBLC6-2SC6", "D1", "Package_TO_SOT_SMD:SOT-23-6", "C7519"),
        ("piaf_usbc", "SMF6.0A", "D2", "Diode_SMD:D_SOD-123F", "C178260"),
        ("piaf_usbc", "JST-GH6_USBC", "J2", "Connector_JST:JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal", "C133065"),
    ]


# ============================================================================
# BOARD 2: Top 3-Button Daughterboard (pcb/piaf_buttons, 56.0 x 9.0 mm, 4L)
# ============================================================================

def build_board_buttons(libs: Dict[str, SymDef]) -> List[Tuple[str, str, str, str, str]]:
    proj_name = "piaf_buttons"
    proj_dir = ROOT_DIR / proj_name
    write_project_files(proj_dir, proj_name, min_hole_clr=0.20, min_edge_clr=0.30)

    # --- 1. Schematic ---
    sb = SheetBuilder(proj_name, "Piaf V11 — Top 3-Button Daughterboard (56.0 x 9.0 mm, 4L)", libs)
    sb.note(
        "PIAF V11 — Top 3-Button Daughterboard (56.0 x 9.0 mm, 4-Layer JLC04161H-7628)\n"
        "SW1 (VIEW) X=10.0, SW2 (LIGHT) X=27.0, SW3 (ACTION) X=46.0, Y=4.5 mm\n"
        "3x Omron B3FS-1002P (C87038) + J1 JST-SH 4p (1:1 MB J9: 1=GND, 2=VIEW, 3=LIGHT, 4=ACTION)",
        20, 15, 1.4,
    )

    j1_p = sb.add_sym(
        "Connector_Generic:Conn_01x04_MP", "J1", "JST-SH4_BTNS", 63.5, 76.2,
        footprint="Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal",
        lcsc="C160404", desc="JST-SH 4-pin SMD Horizontal (1:1 MB J9)"
    )
    sw1_p = sb.add_sym(
        "Switch:SW_Push", "SW1", "B3FS-1002P", 132.08, 63.5,
        footprint="Button_Switch_SMD:SW_SPST_Omron_B3FS-100xP",
        lcsc="C87038", desc="Omron B3FS-1002P SMD Tactile Switch (VIEW)"
    )
    sw2_p = sb.add_sym(
        "Switch:SW_Push", "SW2", "B3FS-1002P", 132.08, 76.2,
        footprint="Button_Switch_SMD:SW_SPST_Omron_B3FS-100xP",
        lcsc="C87038", desc="Omron B3FS-1002P SMD Tactile Switch (LIGHT)"
    )
    sw3_p = sb.add_sym(
        "Switch:SW_Push", "SW3", "B3FS-1002P", 132.08, 88.9,
        footprint="Button_Switch_SMD:SW_SPST_Omron_B3FS-100xP",
        lcsc="C87038", desc="Omron B3FS-1002P SMD Tactile Switch (ACTION)"
    )

    # J1 pin 1 & MP -> GND + PWR_FLAG (1:1 matching MB J9: 1=GND, 2=BTN_VIEW, 3=BTN_LIGHT, 4=BTN_ACTION)
    sb.wire(j1_p["1"], (j1_p["1"][0] + 7.62, j1_p["1"][1]))
    sb.add_pwr("GND", j1_p["1"][0] + 7.62, j1_p["1"][1])

    g_x = j1_p["MP"][0] + 7.62
    sb.wire(j1_p["MP"], (g_x, j1_p["MP"][1]))
    sb.wire((g_x, j1_p["MP"][1]), (g_x, j1_p["MP"][1] + 5.08))
    sb.add_pwr("GND", g_x, j1_p["MP"][1] + 5.08)
    sb.wire((g_x, j1_p["MP"][1] + 5.08), (g_x + 5.08, j1_p["MP"][1] + 5.08))
    sb.junction((g_x, j1_p["MP"][1] + 5.08))
    sb.add_pwr_flag(g_x + 5.08, j1_p["MP"][1] + 5.08)

    # Wire J1 pins 2, 3, 4 -> SW1 (BTN_VIEW), SW2 (BTN_LIGHT), SW3 (BTN_ACTION)
    for pnum, sig, sw_p in [("2", "BTN_VIEW", sw1_p), ("3", "BTN_LIGHT", sw2_p), ("4", "BTN_ACTION", sw3_p)]:
        sb.wire(j1_p[pnum], (j1_p[pnum][0] + 15.24, j1_p[pnum][1]))
        sb.label(sig, (j1_p[pnum][0] + 15.24, j1_p[pnum][1]))
        sb.wire(sw_p["1"], (sw_p["1"][0] - 15.24, sw_p["1"][1]))
        sb.label(sig, (sw_p["1"][0] - 15.24, sw_p["1"][1]))
        sb.wire(sw_p["2"], (sw_p["2"][0] + 7.62, sw_p["2"][1]))
        sb.add_pwr("GND", sw_p["2"][0] + 7.62, sw_p["2"][1])

    (proj_dir / f"{proj_name}.kicad_sch").write_text(sb.render(), encoding="utf-8")

    # --- 2. PCB (56.0 x 9.0 mm, 4-layer JLC04161H-7628, ALL components on F.Cu so B.Cu is 100% flat!) ---
    board, nets = init_4layer_board(
        proj_dir / f"{proj_name}.kicad_pcb", 56.0, 9.0,
        ["GND", "BTN_VIEW", "BTN_LIGHT", "BTN_ACTION"],
        title="Piaf V11 — Top 3-Button Daughterboard (4L)",
    )

    sw1 = place_fp(
        board, nets, KICAD_FP_DIR / "Button_Switch_SMD.pretty",
        "SW_SPST_Omron_B3FS-100xP", "Button_Switch_SMD",
        "SW1", "B3FS-1002P", 10.0, 4.5, rot=0.0, side="F.Cu",
        pin_nets={"1": "BTN_VIEW", "2": "GND"},
        hide_ref=True,
    )
    sw2 = place_fp(
        board, nets, KICAD_FP_DIR / "Button_Switch_SMD.pretty",
        "SW_SPST_Omron_B3FS-100xP", "Button_Switch_SMD",
        "SW2", "B3FS-1002P", 27.0, 4.5, rot=0.0, side="F.Cu",
        pin_nets={"1": "BTN_LIGHT", "2": "GND"},
        hide_ref=True,
    )
    sw3 = place_fp(
        board, nets, KICAD_FP_DIR / "Button_Switch_SMD.pretty",
        "SW_SPST_Omron_B3FS-100xP", "Button_Switch_SMD",
        "SW3", "B3FS-1002P", 46.0, 4.5, rot=0.0, side="F.Cu",
        pin_nets={"1": "BTN_ACTION", "2": "GND"},
        hide_ref=True,
    )
    # J1 on F.Cu cleanly between SW2 and SW3 at (36.5, 4.0), rot=180
    # 1:1 matching MB J9: 1=GND, 2=BTN_VIEW, 3=BTN_LIGHT, 4=BTN_ACTION, MP=GND
    j1 = place_fp(
        board, nets, KICAD_FP_DIR / "Connector_JST.pretty",
        "JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", "Connector_JST",
        "J1", "JST-SH4_BTNS", 36.5, 4.0, rot=180.0, side="F.Cu",
        pin_nets={"1": "GND", "2": "BTN_VIEW", "3": "BTN_LIGHT", "4": "BTN_ACTION", "MP": "GND"},
        hide_ref=True,
    )

    # Read exact pad coords
    sw1_1 = sorted(get_pad_pos(sw1, "1"))
    sw2_1 = sorted(get_pad_pos(sw2, "1"))
    sw3_1 = sorted(get_pad_pos(sw3, "1"))
    j1_1 = get_pad_pos(j1, "1")[0]  # GND (38.0, 6.0)
    j1_2 = get_pad_pos(j1, "2")[0]  # BTN_VIEW (37.0, 6.0)
    j1_3 = get_pad_pos(j1, "3")[0]  # BTN_LIGHT (36.0, 6.0)
    j1_4 = get_pad_pos(j1, "4")[0]  # BTN_ACTION (35.0, 6.0)

    # Connect internal duplicate pin-1 pads of each switch on F.Cu
    add_track(board, nets["BTN_VIEW"], [sw1_1[0], sw1_1[1]], width_mm=0.25, layer=pcbnew.F_Cu)
    add_track(board, nets["BTN_LIGHT"], [sw2_1[0], sw2_1[1]], width_mm=0.25, layer=pcbnew.F_Cu)
    add_track(board, nets["BTN_ACTION"], [sw3_1[0], sw3_1[1]], width_mm=0.25, layer=pcbnew.F_Cu)

    # Route BTN_VIEW (SW1.1 right pad -> via -> 45-deg mitered B.Cu -> via -> J1.2 (37.0, 6.0))
    add_track(board, nets["BTN_VIEW"], [sw1_1[1], (15.8, 2.25)], width_mm=0.25, layer=pcbnew.F_Cu)
    add_via(board, nets["BTN_VIEW"], 15.8, 2.25)
    add_track(board, nets["BTN_VIEW"], [(15.8, 2.25), (15.8, 4.10), (16.2, 4.50), (36.6, 4.50), (37.0, 4.90), (37.0, 7.25)], width_mm=0.25, layer=pcbnew.B_Cu)
    add_via(board, nets["BTN_VIEW"], j1_2[0], 7.25)
    add_track(board, nets["BTN_VIEW"], [(j1_2[0], 7.25), j1_2], width_mm=0.25, layer=pcbnew.F_Cu)

    # Route BTN_LIGHT (SW2.1 right pad -> 45-deg mitered F.Cu around bottom of J1 -> J1.3 (36.0, 6.0))
    add_track(board, nets["BTN_LIGHT"], [sw2_1[1], (32.2, 2.25), (32.6, 2.65), (32.6, 7.80), (33.0, 8.20), (35.6, 8.20), (36.0, 7.80), j1_3], width_mm=0.25, layer=pcbnew.F_Cu)

    # Route BTN_ACTION (SW3.1 left pad -> F.Cu -> via -> 45-deg mitered B.Cu -> via -> J1.4 (35.0, 6.0))
    add_track(board, nets["BTN_ACTION"], [sw3_1[0], (40.7, 2.25), (40.5, 2.45), (40.5, 7.50)], width_mm=0.25, layer=pcbnew.F_Cu)
    add_via(board, nets["BTN_ACTION"], 40.5, 7.50)
    add_track(board, nets["BTN_ACTION"], [(40.5, 7.50), (40.5, 7.90), (40.2, 8.20), (35.3, 8.20), (35.0, 7.90), (35.0, 7.25)], width_mm=0.25, layer=pcbnew.B_Cu)
    add_via(board, nets["BTN_ACTION"], j1_4[0], 7.25)
    add_track(board, nets["BTN_ACTION"], [(j1_4[0], 7.25), j1_4], width_mm=0.25, layer=pcbnew.F_Cu)

    # GND vias right next to every GND pad + return vias <= 1.5mm from every signal via
    for sw in (sw1, sw2, sw3):
        for gx, gy in get_pad_pos(sw, "2"):
            vx = gx
            vy = gy + 1.25
            add_track(board, nets["GND"], [(gx, gy), (vx, vy)], width_mm=0.30, layer=pcbnew.F_Cu)
            add_via(board, nets["GND"], vx, vy)

    for vx, vy in [
        (2.5, 4.5), (17.0, 2.25), (18.5, 2.25), (34.0, 7.25),
        (38.0, 7.25), (39.4, 7.50), (53.5, 4.5),
    ]:
        add_via(board, nets["GND"], vx, vy)

    # 4-Layer GND planes (F.Cu, In1.Cu, In2.Cu, B.Cu) with thermal reliefs & 0.35mm edge pullback
    add_4layer_gnd_planes(board, nets["GND"], 56.0, 9.0, inset=0.35, clearance=0.18)

    # Silkscreen: Pin-1 dot near J1.1 (38.0, 6.0) + clear labels on F.SilkS and B.SilkS (ZERO vias piercing text!)
    add_silk_dot(board, 38.85, 7.25, pcbnew.F_SilkS, radius=0.22)
    add_silk_text(board, "VIEW", 10.0, 2.0, pcbnew.B_SilkS, size=0.8)
    add_silk_text(board, "LIGHT", 27.0, 2.0, pcbnew.B_SilkS, size=0.8)
    add_silk_text(board, "ACTION", 46.0, 2.0, pcbnew.B_SilkS, size=0.8)
    add_silk_text(board, "1:GND 2:V 3:L 4:A", 24.0, 6.5, pcbnew.B_SilkS, size=0.8)
    add_silk_text(board, "PIAF BTNS V11", 46.0, 6.5, pcbnew.B_SilkS, size=0.8)

    pcb_file = str(proj_dir / f"{proj_name}.kicad_pcb")
    pcbnew.SaveBoard(pcb_file, board)
    board = pcbnew.LoadBoard(pcb_file)
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(pcb_file, board)

    return [
        ("piaf_buttons", "B3FS-1002P", "SW1,SW2,SW3", "Button_Switch_SMD:SW_SPST_Omron_B3FS-100xP", "C87038"),
        ("piaf_buttons", "JST-SH4_BTNS", "J1", "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", "C160404"),
    ]


# ============================================================================
def main():
    libs = build_symbol_library()
    bom_rows = []
    bom_rows.extend(build_board_usbc(libs))
    bom_rows.extend(build_board_buttons(libs))

    bom_path = ROOT_DIR / "BOM_DAUGHTERBOARDS_JLCPCB.csv"
    with open(bom_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Board", "Comment", "Designator", "Footprint", "LCSC Part #"])
        for row in bom_rows:
            w.writerow(row)

    print(f"Generated both daughterboards and {bom_path} ({len(bom_rows)} BOM lines)!")


if __name__ == "__main__":
    main()
