#!/usr/bin/env python3
"""
Piaf Motherboard — Deterministic KiCad 10 Schematic & JLCPCB BOM Generator.

Generates a clean 6-sheet hierarchical KiCad 10 schematic project in:
  pcb/piaf_motherboard/
    - piaf_motherboard.kicad_pro
    - piaf_motherboard.kicad_sch          (Root sheet)
    - 01_power_supercap.kicad_sch         (USB-C input, PTC, ESD, Supercap, TPS63001, +5V_SW)
    - 02_mcu_esp32s3.kicad_sch            (ESP32-S3-WROOM-1-N8R2, USB, Debug, Qwiic, Ext)
    - 03_eink_ssd1677.kicad_sch           (GDEY0426T82 24p FPC, ±20V Boost & Charge Pump)
    - 04_leds_sk6812.kicad_sch            (SN74AHCT1G125 + 20x SK6812MINI-E reverse-mount)
    - 05_audio_sensors_btns.kicad_sch     (MAX98357A I2S, SEN66, VEML7700-TT, Buttons)

And exports:
  pcb/BOM_JLCPCB.csv                      (JLCPCB PCBA-ready BOM with LCSC C-codes)
"""

from __future__ import annotations

import csv
import json
import math
import os
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PROJECT_NAME = "piaf_motherboard"
ROOT_DIR = Path(__file__).resolve().parent
OUT_DIR = ROOT_DIR / PROJECT_NAME
BOM_CSV_PATH = ROOT_DIR / "BOM_JLCPCB.csv"

UUID_NS = uuid.UUID("c4a8d2c1-7b42-4e8a-9c5f-1a2b3c4d5e6f")


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(UUID_NS, key))


def fmt(v: float) -> str:
    if abs(v) < 1e-9:
        v = 0.0
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s else "0"


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


# ---------------------------------------------------------------------------
# Symbol Library Builder (KiCad 10 S-expression format)
# ---------------------------------------------------------------------------

@dataclass
class PinDef:
    number: str
    name: str
    etype: str  # input, output, bidirectional, tri_state, passive, power_in, power_out, no_connect, unspecified
    x: float    # symbol-space X (KiCad symbol Y is UP)
    y: float    # symbol-space Y (KiCad symbol Y is UP)
    angle: int  # 0=right, 90=up, 180=left, 270=down (direction from pin endpoint into body)
    length: float = 2.54
    hide: bool = False


@dataclass
class SymDef:
    lib_id: str          # e.g. "Piaf:ESP32-S3-WROOM-1-N8R2"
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
        """Convert symbol-space pin endpoint to schematic-space (Y down!)."""
        for p in self.pins:
            if p.number == pin_num:
                # In KiCad schematics, symbol space has +Y up, schematic space has +Y down.
                # Rotation in KiCad is counter-clockwise in symbol space (clockwise on screen).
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

    # ---- Power symbols ----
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

    for rail in ("+5V", "+5V_SW", "+3.3V"):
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

    # ---- Basic Passives (vertical by default, pin1=top (+3.81), pin2=bottom (-3.81)) ----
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

    # Horizontal inductor (pin1=left -5.08, pin2=right +5.08)
    reg(SymDef(
        lib_id="Device:L",
        ref_prefix="L",
        value="L",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(0, 3.048),
        val_pos=(0, -2.54),
        pins=[
            PinDef("1", "1", "passive", -5.08, 0, 0, length=1.27),
            PinDef("2", "2", "passive", 5.08, 0, 180, length=1.27),
        ],
        graphics="\n".join([
            poly_gfx([(-3.81, 0), (-3.175, 1.27), (-2.54, 1.27), (-1.905, 0),
                      (-1.27, 1.27), (-0.635, 1.27), (0, 0),
                      (0.635, 1.27), (1.27, 1.27), (1.905, 0),
                      (2.54, 1.27), (3.175, 1.27), (3.81, 0)]),
        ]),
    ))

    # Horizontal PTC Fuse (pin1=left -5.08, pin2=right +5.08)
    reg(SymDef(
        lib_id="Device:Polyfuse",
        ref_prefix="F",
        value="PTC",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(0, 3.048),
        val_pos=(0, -3.048),
        pins=[
            PinDef("1", "~", "passive", -5.08, 0, 0, length=1.27),
            PinDef("2", "~", "passive", 5.08, 0, 180, length=1.27),
        ],
        graphics="\n".join([
            rect_gfx(-3.81, 1.27, 3.81, -1.27, fill="none"),
            poly_gfx([(-2.54, -2.032), (-1.27, -2.032), (1.27, 2.032), (2.54, 2.032)]),
        ]),
    ))

    # Horizontal Schottky Diode (pin2=A left -3.81, pin1=K right +3.81 — SOD-123 standard: 1=K, 2=A)
    reg(SymDef(
        lib_id="Device:D_Schottky",
        ref_prefix="D",
        value="B5819W",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(0, 2.54),
        val_pos=(0, -2.54),
        pins=[
            PinDef("2", "A", "passive", -3.81, 0, 0, length=2.54),
            PinDef("1", "K", "passive", 3.81, 0, 180, length=2.54),
        ],
        graphics="\n".join([
            poly_gfx([(-1.27, 1.27), (-1.27, -1.27), (1.27, 0), (-1.27, 1.27)], fill="none"),
            poly_gfx([(0.635, 1.27), (1.27, 1.27), (1.27, -1.27), (1.905, -1.27)]),
        ]),
    ))

    # Horizontal LED (pin2=A left -3.81, pin1=K right +3.81 — 0603 LED standard: 1=K, 2=A)
    reg(SymDef(
        lib_id="Device:LED",
        ref_prefix="D",
        value="LED_Green",
        hide_pin_numbers=True,
        hide_pin_names=True,
        ref_pos=(0, 2.54),
        val_pos=(0, -2.54),
        pins=[
            PinDef("2", "A", "passive", -3.81, 0, 0, length=2.54),
            PinDef("1", "K", "passive", 3.81, 0, 180, length=2.54),
        ],
        graphics="\n".join([
            poly_gfx([(-1.27, 1.27), (-1.27, -1.27), (1.27, 0), (-1.27, 1.27)], fill="none"),
            poly_gfx([(1.27, 1.27), (1.27, -1.27)]),
        ]),
    ))

    # Tactile Push Button (pin1=left -5.08, pin2=right +5.08)
    reg(SymDef(
        lib_id="Switch:SW_Push",
        ref_prefix="SW",
        value="SW_Push",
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

    # MOSFETs (SOT-23: 1=G left (-5.08,0), 2=S bottom (2.54,-5.08), 3=D top (2.54,+5.08))
    for mname, arrow_pts in (
        ("Transistor_FET:AO3400A", [(0.254, 0), (1.524, 0.508), (1.524, -0.508), (0.254, 0)]),
        ("Transistor_FET:AO3422", [(0.254, 0), (1.524, 0.508), (1.524, -0.508), (0.254, 0)]),
        ("Transistor_FET:AO3401A", [(2.286, 0), (1.016, 0.508), (1.016, -0.508), (2.286, 0)]),
    ):
        short = mname.split(":")[-1]
        reg(SymDef(
            lib_id=mname,
            ref_prefix="Q",
            value=short,
            hide_pin_numbers=False,
            hide_pin_names=True,
            ref_pos=(5.08, 1.27),
            val_pos=(5.08, -1.27),
            pins=[
                PinDef("1", "G", "input", -5.08, 0, 0, length=3.81),
                PinDef("2", "S", "passive", 2.54, -5.08, 90, length=2.54),
                PinDef("3", "D", "passive", 2.54, 5.08, 270, length=2.54),
            ],
            graphics="\n".join([
                poly_gfx([(-1.27, 2.54), (-1.27, -2.54)], width=0.381),
                poly_gfx([(0, 2.54), (0, 1.27)]),
                poly_gfx([(0, 0.635), (0, -0.635)]),
                poly_gfx([(0, -1.27), (0, -2.54)]),
                poly_gfx([(0, 2.54), (2.54, 2.54)]),
                poly_gfx([(0, 0), (2.54, 0), (2.54, -2.54)]),
                poly_gfx([(0, -2.54), (2.54, -2.54)]),
                poly_gfx(arrow_pts, fill="outline"),
            ]),
        ))

    # ---- Connectors (Generic 1xN, pins on right side pointing left so wires attach on right) ----
    def make_conn(n: int, lib_id: str, val: str, pin_names: Optional[List[str]] = None):
        h = max(2.54 * (n + 1), 7.62)
        top_y = ((n - 1) / 2.0) * 2.54
        # snap box height nicely
        y_max = top_y + 2.54
        y_min = -top_y - 2.54
        pins = []
        for i in range(n):
            py = round(top_y - i * 2.54, 4)
            pname = pin_names[i] if pin_names else f"Pin_{i+1}"
            pins.append(PinDef(str(i + 1), pname, "passive", 7.62, py, 180, length=2.54))
        reg(SymDef(
            lib_id=lib_id,
            ref_prefix="J",
            value=val,
            ref_pos=(-1.27, y_max + 1.524),
            val_pos=(-1.27, y_min - 1.524),
            pins=pins,
            graphics=rect_gfx(-5.08, y_max, 5.08, y_min),
        ))

    make_conn(2, "Connector_Generic:Conn_01x02", "Conn_01x02")
    make_conn(4, "Connector_Generic:Conn_01x04", "Conn_01x04")
    make_conn(6, "Connector_Generic:Conn_01x06", "Conn_01x06")

    # ---- USBLC6-2SC6 (6-pin USB ESD) ----
    reg(SymDef(
        lib_id="Power_Protection:USBLC6-2SC6",
        ref_prefix="U",
        value="USBLC6-2SC6",
        ref_pos=(0, 7.62),
        val_pos=(0, -7.62),
        pins=[
            PinDef("1", "IO1_IN", "passive", -10.16, 2.54, 0, length=2.54),
            PinDef("3", "IO2_IN", "passive", -10.16, -2.54, 0, length=2.54),
            PinDef("6", "IO1_OUT", "passive", 10.16, 2.54, 180, length=2.54),
            PinDef("4", "IO2_OUT", "passive", 10.16, -2.54, 180, length=2.54),
            PinDef("5", "VBUS", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("2", "GND", "power_in", 0, -7.62, 90, length=2.54),
        ],
        graphics=rect_gfx(-7.62, 5.08, 7.62, -5.08),
    ))

    # ---- TPS63001DRCR (Fixed 3.3V Buck-Boost, VSON-10 + EPAD) ----
    reg(SymDef(
        lib_id="Regulator_Switching:TPS63001",
        ref_prefix="U",
        value="TPS63001DRCR",
        ref_pos=(0, 15.24),
        val_pos=(0, -15.24),
        pins=[
            PinDef("5", "VIN", "power_in", -12.7, 10.16, 0, length=2.54),
            PinDef("8", "VINA", "power_in", -12.7, 7.62, 0, length=2.54),
            PinDef("6", "EN", "input", -12.7, 5.08, 0, length=2.54),
            PinDef("7", "PS/SYNC", "input", -12.7, 2.54, 0, length=2.54),
            PinDef("4", "L1", "passive", -12.7, -2.54, 0, length=2.54),
            PinDef("2", "L2", "passive", -12.7, -7.62, 0, length=2.54),
            PinDef("1", "VOUT", "power_out", 12.7, 10.16, 180, length=2.54),
            PinDef("10", "FB", "input", 12.7, 5.08, 180, length=2.54),
            PinDef("3", "PGND", "power_in", -2.54, -15.24, 90, length=2.54),
            PinDef("9", "GND", "power_in", 0.0, -15.24, 90, length=2.54),
            PinDef("11", "EPAD", "passive", 2.54, -15.24, 90, length=2.54),
        ],
        graphics=rect_gfx(-10.16, 12.7, 10.16, -12.7),
    ))

    # ---- ESP32-S3-WROOM-1-N8R2 (exact 41-pin datasheet mapping) ----
    left_esp = [
        ("2", "3V3", "power_in"),
        ("3", "EN", "input"),
        ("39", "IO1", "bidirectional"),
        ("38", "IO2", "bidirectional"),
        ("15", "IO3", "bidirectional"),
        ("4", "IO4", "bidirectional"),
        ("5", "IO5", "bidirectional"),
        ("6", "IO6", "bidirectional"),
        ("7", "IO7", "bidirectional"),
        ("12", "IO8", "bidirectional"),
        ("17", "IO9", "bidirectional"),
        ("18", "IO10", "bidirectional"),
        ("19", "IO11", "bidirectional"),
        ("20", "IO12", "bidirectional"),
        ("21", "IO13", "bidirectional"),
        ("22", "IO14", "bidirectional"),
        ("8", "IO15", "bidirectional"),
        ("9", "IO16", "bidirectional"),
        ("1", "GND", "power_in"),
        ("40", "GND", "passive"),
        ("41", "EPAD", "passive"),
    ]
    right_esp = [
        ("37", "TXD0", "bidirectional"),
        ("36", "RXD0", "bidirectional"),
        ("27", "IO0", "bidirectional"),
        ("10", "IO17", "bidirectional"),
        ("11", "IO18", "bidirectional"),
        ("13", "IO19/USB_D-", "bidirectional"),
        ("14", "IO20/USB_D+", "bidirectional"),
        ("23", "IO21", "bidirectional"),
        ("28", "IO35", "bidirectional"),
        ("29", "IO36", "bidirectional"),
        ("30", "IO37", "bidirectional"),
        ("31", "IO38", "bidirectional"),
        ("32", "IO39", "bidirectional"),
        ("33", "IO40", "bidirectional"),
        ("34", "IO41", "bidirectional"),
        ("35", "IO42", "bidirectional"),
        ("26", "IO45", "bidirectional"),
        ("16", "IO46", "bidirectional"),
        ("24", "IO47", "bidirectional"),
        ("25", "IO48", "bidirectional"),
    ]
    esp_pins = []
    n_rows = max(len(left_esp), len(right_esp))  # 21
    y_top = 25.4  # 21 rows -> 25.4 down to -25.4
    for i, (num, nm, et) in enumerate(left_esp):
        esp_pins.append(PinDef(num, nm, et, -17.78, round(y_top - i * 2.54, 4), 0, length=2.54))
    for i, (num, nm, et) in enumerate(right_esp):
        esp_pins.append(PinDef(num, nm, et, 17.78, round(y_top - i * 2.54, 4), 180, length=2.54))

    reg(SymDef(
        lib_id="RF_Module:ESP32-S3-WROOM-1",
        ref_prefix="U",
        value="ESP32-S3-WROOM-1-N8R2",
        ref_pos=(0, 30.48),
        val_pos=(0, -30.48),
        pins=esp_pins,
        graphics=rect_gfx(-15.24, 27.94, 15.24, -27.94),
    ))

    # ---- GDEY0426T82 24-pin FPC Connector (SSD1677 exact pinout) ----
    # IMPORTANT: connector_pin = 25 - fpc_pin!
    # The E-Ink FPC wraps around the right edge (+X) of the motherboard onto the rear (F.Cu)
    # with FPC Pin 1 at the TOP (smallest Y). J6 (AFC01-S24FCA-00 / C262669) is placed at
    # rot=90° so its cable mouth faces RIGHT (+X) with Pad 1 at the BOTTOM and Pad 24 at the TOP
    # (verified against physical Waveshare 4.26" HAT photo). Therefore Connector Pin 24 = FPC Pin 1
    # (NC) at TOP, down to Connector Pin 1 = FPC Pin 24 (VCOM) at BOTTOM.
    eink_names = [
        ("24", "NC", "no_connect"),      # FPC Pin 1  (TOP)
        ("23", "GDR", "output"),         # FPC Pin 2
        ("22", "RESE", "input"),         # FPC Pin 3
        ("21", "NC", "no_connect"),      # FPC Pin 4
        ("20", "VSH2", "passive"),       # FPC Pin 5
        ("19", "NC", "no_connect"),      # FPC Pin 6
        ("18", "NC", "no_connect"),      # FPC Pin 7
        ("17", "BS1", "input"),          # FPC Pin 8
        ("16", "BUSY", "output"),        # FPC Pin 9
        ("15", "RES#", "input"),         # FPC Pin 10
        ("14", "D/C#", "input"),         # FPC Pin 11
        ("13", "CS#", "input"),          # FPC Pin 12
        ("12", "SCL", "input"),          # FPC Pin 13
        ("11", "SDA", "bidirectional"),  # FPC Pin 14
        ("10", "VDDIO", "power_in"),     # FPC Pin 15
        ("9",  "VCI", "power_in"),       # FPC Pin 16
        ("8",  "VSS", "power_in"),       # FPC Pin 17
        ("7",  "VDD", "power_out"),      # FPC Pin 18
        ("6",  "VPP", "no_connect"),     # FPC Pin 19
        ("5",  "VSH1", "passive"),       # FPC Pin 20
        ("4",  "VGH", "passive"),        # FPC Pin 21
        ("3",  "VSL", "passive"),        # FPC Pin 22
        ("2",  "VGL", "passive"),        # FPC Pin 23
        ("1",  "VCOM", "passive"),       # FPC Pin 24 (BOTTOM)
    ]
    eink_pins = []
    # 12 pins on left (1..12) and 12 pins on right (13..24) or all 24 on left?
    # Putting all 24 pins neatly on one side or split: actually all 24 on LEFT (pointing right into connector)
    # makes it super clean to read top-to-bottom 1..24 with boost circuit on left/bottom!
    # Even cleaner: 1..14 on LEFT, 15..24 on RIGHT!
    for i, (num, nm, et) in enumerate(eink_names[:14]):
        eink_pins.append(PinDef(num, nm, et, -12.7, round(17.78 - i * 2.54, 4), 0, length=2.54))
    for i, (num, nm, et) in enumerate(eink_names[14:]):
        eink_pins.append(PinDef(num, nm, et, 12.7, round(17.78 - i * 2.54, 4), 180, length=2.54))

    reg(SymDef(
        lib_id="Piaf:GDEY0426T82_FPC24",
        ref_prefix="J",
        value="AFC01-S24FCA-00",
        ref_pos=(0, 22.86),
        val_pos=(0, -20.32),
        pins=eink_pins,
        graphics=rect_gfx(-10.16, 20.32, 10.16, -17.78),
    ))

    # ---- SN74AHCT1G125DBVR (3.3V -> 5V Level Shifter, SOT-23-5) ----
    reg(SymDef(
        lib_id="74xGxx:74AHCT1G125",
        ref_prefix="U",
        value="SN74AHCT1G125DBVR",
        ref_pos=(-7.62, 7.62),
        val_pos=(0, -10.16),
        pins=[
            PinDef("1", "~OE", "input", -10.16, 2.54, 0, length=2.54),
            PinDef("2", "A", "input", -10.16, -2.54, 0, length=2.54),
            PinDef("4", "Y", "tri_state", 10.16, 0, 180, length=2.54),
            PinDef("5", "VCC", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("3", "GND", "power_in", 0, -7.62, 90, length=2.54),
        ],
        graphics=rect_gfx(-7.62, 5.08, 7.62, -5.08),
    ))

    # ---- SK6812MINI-E (Reverse-mount RGB LED, C5149201 — matches KiCad 10 LED_SK6812MINI-E_3.2x2.8mm_P1.5mm_ReverseMount) ----
    # Pin 1 = VSS (GND, chamfered corner), Pin 2 = DIN, Pin 3 = VDD (+5V_SW), Pin 4 = DOUT
    reg(SymDef(
        lib_id="Piaf:SK6812MINI-E",
        ref_prefix="LED",
        value="SK6812MINI-E",
        ref_pos=(0, 8.89),
        val_pos=(0, -8.89),
        pins=[
            PinDef("3", "VDD", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("1", "VSS", "power_in", 0, -7.62, 90, length=2.54),
            PinDef("2", "DIN", "input", -7.62, 0, 0, length=2.54),
            PinDef("4", "DOUT", "output", 7.62, 0, 180, length=2.54),
        ],
        graphics=rect_gfx(-5.08, 5.08, 5.08, -5.08),
    ))

    # ---- MAX98357AETE+T (I2S Class-D Mono Amp, TQFN-16 + EPAD) ----
    reg(SymDef(
        lib_id="Audio:MAX98357A",
        ref_prefix="U",
        value="MAX98357AETE+T",
        ref_pos=(0, 17.78),
        val_pos=(0, -17.78),
        pins=[
            PinDef("1", "DIN", "input", -12.7, 7.62, 0, length=2.54),
            PinDef("16", "BCLK", "input", -12.7, 5.08, 0, length=2.54),
            PinDef("14", "LRCLK", "input", -12.7, 2.54, 0, length=2.54),
            PinDef("4", "~SD_MODE", "input", -12.7, -2.54, 0, length=2.54),
            PinDef("2", "GAIN_SLOT", "passive", -12.7, -5.08, 0, length=2.54),
            PinDef("7", "VDD", "power_in", -2.54, 15.24, 270, length=2.54),
            PinDef("8", "VDD", "passive", 2.54, 15.24, 270, length=2.54),
            PinDef("9", "OUTP", "output", 12.7, 5.08, 180, length=2.54),
            PinDef("10", "OUTN", "output", 12.7, 2.54, 180, length=2.54),
            PinDef("5", "NC", "no_connect", 12.7, -2.54, 180, length=2.54),
            PinDef("6", "NC", "no_connect", 12.7, -5.08, 180, length=2.54),
            PinDef("12", "NC", "no_connect", 12.7, -7.62, 180, length=2.54),
            PinDef("13", "NC", "no_connect", 12.7, -10.16, 180, length=2.54),
            PinDef("3", "GND", "power_in", -5.08, -15.24, 90, length=2.54),
            PinDef("11", "GND", "passive", -2.54, -15.24, 90, length=2.54),
            PinDef("15", "GND", "passive", 0.0, -15.24, 90, length=2.54),
            PinDef("17", "EPAD", "passive", 2.54, -15.24, 90, length=2.54),
        ],
        graphics=rect_gfx(-10.16, 12.7, 10.16, -12.7),
    ))

    # ---- VEML7700-TT (I2C Ambient Light Sensor, C1850416: 1=SCL, 2=VDD, 3=GND, 4=SDA) ----
    reg(SymDef(
        lib_id="Piaf:VEML7700-TT",
        ref_prefix="U",
        value="VEML7700-TT",
        ref_pos=(0, 8.89),
        val_pos=(0, -8.89),
        pins=[
            PinDef("1", "SCL", "input", -10.16, 2.54, 0, length=2.54),
            PinDef("4", "SDA", "bidirectional", -10.16, -2.54, 0, length=2.54),
            PinDef("2", "VDD", "power_in", 0, 7.62, 270, length=2.54),
            PinDef("3", "GND", "power_in", 0, -7.62, 90, length=2.54),
        ],
        graphics=rect_gfx(-7.62, 5.08, 7.62, -5.08),
    ))

    return libs


# ---------------------------------------------------------------------------
# Schematic Sheet Builder
# ---------------------------------------------------------------------------

@dataclass
class BomItem:
    ref: str
    value: str
    footprint: str
    lcsc: str
    description: str


class SheetBuilder:
    def __init__(
        self,
        filename: str,
        title: str,
        sheet_uuid: str,
        root_uuid: str,
        page_num: int,
        libs: Dict[str, SymDef],
        paper: str = "A3",
        is_root: bool = False,
    ):
        self.filename = filename
        self.title = title
        self.sheet_uuid = sheet_uuid
        self.root_uuid = root_uuid
        self.page_num = page_num
        self.libs = libs
        self.paper = paper
        self.is_root = is_root

        self.used_libs: List[str] = []
        self.elements: List[str] = []
        self.bom: List[BomItem] = []
        self._counter = 0
        self._pwr_idx = page_num * 100
        self._flg_idx = page_num * 10

    def _next_uid(self, tag: str) -> str:
        self._counter += 1
        return det_uuid(f"{self.filename}:{tag}:{self._counter}")

    def _inst_path(self) -> str:
        if self.is_root:
            return f"/{self.root_uuid}"
        return f"/{self.root_uuid}/{self.sheet_uuid}"

    def _use_lib(self, lib_id: str):
        if lib_id not in self.used_libs:
            self.used_libs.append(lib_id)

    def place(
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
        bom_include: bool = True,
    ) -> Dict[str, Tuple[float, float]]:
        self._use_lib(lib_id)
        sym = self.libs[lib_id]
        uid = self._next_uid(f"sym:{ref}")

        # Property offsets in schematic space (Y down)
        rx, ry = sym.ref_pos
        vx, vy = sym.val_pos
        rad = math.radians(rot)
        drx = rx * math.cos(rad) - ry * math.sin(rad)
        dry = rx * math.sin(rad) + ry * math.cos(rad)
        dvx = vx * math.cos(rad) - vy * math.sin(rad)
        dvy = vx * math.sin(rad) + vy * math.cos(rad)

        ref_hide = "\n\t\t\t(hide yes)" if sym.is_power else ""
        in_bom_str = "yes" if (bom_include and not sym.is_power) else "no"
        on_board_str = "no" if sym.is_power else "yes"

        lines = [
            f'\t(symbol (lib_id "{esc(lib_id)}") (at {fmt(x)} {fmt(y)} {rot}) (unit 1)',
            f"\t\t(exclude_from_sim no)",
            f"\t\t(in_bom {in_bom_str})",
            f"\t\t(on_board {on_board_str})",
            f"\t\t(dnp no)",
            f'\t\t(uuid "{uid}")',
            f'\t\t(property "Reference" "{esc(ref)}" (at {fmt(x + drx)} {fmt(y - dry)} 0){ref_hide} (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Value" "{esc(value)}" (at {fmt(x + dvx)} {fmt(y - dvy)} 0) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Footprint" "{esc(footprint)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Datasheet" "" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
            f'\t\t(property "Description" "{esc(desc)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))',
        ]
        if lcsc:
            lines.append(
                f'\t\t(property "LCSC" "{esc(lcsc)}" (at {fmt(x)} {fmt(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))'
            )
        for p in sym.pins:
            puid = self._next_uid(f"pin:{ref}:{p.number}")
            lines.append(f'\t\t(pin "{esc(p.number)}" (uuid "{puid}"))')
        lines.append(
            f'\t\t(instances (project "{PROJECT_NAME}" (path "{self._inst_path()}" (reference "{esc(ref)}") (unit 1))))'
        )
        lines.append("\t)")
        self.elements.append("\n".join(lines))

        if bom_include and not sym.is_power:
            self.bom.append(BomItem(ref=ref, value=value, footprint=footprint, lcsc=lcsc, description=desc))

        return {p.number: sym.pin_world_pos(p.number, x, y, rot) for p in sym.pins}

    def pwr(self, rail: str, x: float, y: float, rot: int = 0):
        self._pwr_idx += 1
        ref = f"#PWR{self._pwr_idx:03d}"
        return self.place(f"power:{rail}", ref, rail, x, y, rot=rot, bom_include=False)

    def pwr_flag(self, x: float, y: float, rot: int = 0):
        self._flg_idx += 1
        ref = f"#FLG{self._flg_idx:02d}"
        return self.place("power:PWR_FLAG", ref, "PWR_FLAG", x, y, rot=rot, bom_include=False)

    def wire(self, p1: Tuple[float, float], p2: Tuple[float, float]):
        if abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6:
            return
        uid = self._next_uid("wire")
        self.elements.append(
            f"\t(wire (pts (xy {fmt(p1[0])} {fmt(p1[1])}) (xy {fmt(p2[0])} {fmt(p2[1])}))\n"
            f"\t\t(stroke (width 0) (type default))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def wire_poly(self, pts: List[Tuple[float, float]]):
        for a, b in zip(pts, pts[1:]):
            self.wire(a, b)

    def junction(self, x: float, y: float):
        uid = self._next_uid("junc")
        self.elements.append(
            f'\t(junction (at {fmt(x)} {fmt(y)}) (diameter 0) (color 0 0 0 0) (uuid "{uid}"))'
        )

    def no_connect(self, p: Tuple[float, float]):
        uid = self._next_uid("nc")
        self.elements.append(f'\t(no_connect (at {fmt(p[0])} {fmt(p[1])}) (uuid "{uid}"))')

    def label(self, name: str, p: Tuple[float, float], rot: int = 0):
        uid = self._next_uid(f"lbl:{name}")
        just = "left bottom" if rot == 0 else "right bottom"
        self.elements.append(
            f'\t(label "{esc(name)}" (at {fmt(p[0])} {fmt(p[1])} {rot}) (fields_autoplaced yes)\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def glabel(self, name: str, p: Tuple[float, float], rot: int = 0, shape: str = "bidirectional"):
        uid = self._next_uid(f"glbl:{name}")
        just = "left" if rot == 0 else "right"
        self.elements.append(
            f'\t(global_label "{esc(name)}" (shape {shape}) (at {fmt(p[0])} {fmt(p[1])} {rot}) (fields_autoplaced yes)\n'
            f"\t\t(effects (font (size 1.27 1.27)) (justify {just}))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def text(self, content: str, x: float, y: float, size: float = 1.524, bold: bool = False):
        uid = self._next_uid("txt")
        b = " (bold yes)" if bold else ""
        self.elements.append(
            f'\t(text "{esc(content)}" (exclude_from_sim no) (at {fmt(x)} {fmt(y)} 0)\n'
            f"\t\t(effects (font (size {fmt(size)} {fmt(size)}){b}) (justify left top))\n"
            f'\t\t(uuid "{uid}")\n'
            f"\t)"
        )

    def sheet_box(self, name: str, filename: str, child_uuid: str, x: float, y: float, w: float, h: float, page: int):
        self.elements.append(
            f"\t(sheet (at {fmt(x)} {fmt(y)}) (size {fmt(w)} {fmt(h)})\n"
            f"\t\t(fields_autoplaced yes)\n"
            f"\t\t(stroke (width 0.1524) (type solid))\n"
            f"\t\t(fill (color 245 248 255 1.0))\n"
            f'\t\t(uuid "{child_uuid}")\n'
            f'\t\t(property "Sheetname" "{esc(name)}" (at {fmt(x)} {fmt(y - 1.27)} 0) (effects (font (size 1.524 1.524) (bold yes)) (justify left bottom)))\n'
            f'\t\t(property "Sheetfile" "{esc(filename)}" (at {fmt(x)} {fmt(y + h + 1.27)} 0) (effects (font (size 1.27 1.27)) (justify left top)))\n'
            f'\t\t(instances (project "{PROJECT_NAME}" (path "/{self.root_uuid}" (page "{page}"))))\n'
            f"\t)"
        )

    def render(self) -> str:
        lib_blocks = "\n".join(self.libs[lid].to_sexp() for lid in self.used_libs)
        body = "\n".join(self.elements)
        return (
            f'(kicad_sch\n'
            f'\t(version 20250114)\n'
            f'\t(generator "eeschema")\n'
            f'\t(generator_version "10.0")\n'
            f'\t(uuid "{self.sheet_uuid}")\n'
            f'\t(paper "{self.paper}")\n'
            f'\t(title_block\n'
            f'\t\t(title "{esc(self.title)}")\n'
            f'\t\t(date "2026-12-04")\n'
            f'\t\t(rev "V11")\n'
            f'\t\t(company "Piaf — Air Quality Monitor")\n'
            f'\t\t(comment 1 "100% JLCPCB / LCSC Available Parts")\n'
            f'\t)\n'
            f'\t(lib_symbols\n'
            f'{lib_blocks}\n'
            f'\t)\n'
            f'{body}\n'
            f'\t(sheet_instances\n'
            f'\t\t(path "/"\n'
            f'\t\t\t(page "{self.page_num}")\n'
            f'\t\t)\n'
            f'\t)\n'
            f'\t(embedded_fonts no)\n'
            f')\n'
        )


# ---------------------------------------------------------------------------
# Footprints & LCSC Part Constants
# ---------------------------------------------------------------------------

FP_R0402 = "Resistor_SMD:R_0402_1005Metric"
FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_R1206 = "Resistor_SMD:R_1206_3216Metric"
FP_C0402 = "Capacitor_SMD:C_0402_1005Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_SOD123 = "Diode_SMD:D_SOD-123"
FP_SOT23 = "Package_TO_SOT_SMD:SOT-23"
FP_SOT23_5 = "Package_TO_SOT_SMD:SOT-23-5"
FP_SOT23_6 = "Package_TO_SOT_SMD:SOT-23-6"
FP_FUSE1206 = "Fuse:Fuse_1206_3216Metric"
FP_L_2U2 = "Inductor_SMD:L_Sunlord_SWPA4018S"
FP_L_47U = "Inductor_SMD:L_Sunlord_SWPA5040S"
FP_TPS63001 = "Package_SON:Texas_S-PVSON-N10_ThermalVias"
FP_ESP32S3 = "RF_Module:ESP32-S3-WROOM-1U"
FP_FPC24 = "Piaf_Custom:Jushuo_AFC01-S24FCA-00_1x24-1MP_P0.5mm_Horizontal"
FP_SK6812 = "LED_SMD:LED_SK6812MINI-E_3.2x2.8mm_P1.5mm_ReverseMount"
FP_LED0603 = "LED_SMD:LED_0603_1608Metric"
FP_MAX98357A = "Package_DFN_QFN:QFN-16-1EP_3x3mm_P0.5mm_EP1.45x1.45mm"
FP_JST_GH2 = "Connector_JST:JST_GH_SM02B-GHS-TB_1x02-1MP_P1.25mm_Horizontal"
FP_JST_GH6 = "Connector_JST:JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal"
FP_JST_SH4 = "Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal"
FP_TP1X4 = "Piaf_Custom:TestPad_1x04_P2.54mm_SMD"
FP_TP1X6 = "Piaf_Custom:TestPad_1x06_P2.54mm_SMD"
FP_SW_TACT = "Piaf_Custom:SW_SMD_TS-1187A_5.1x5.1mm"

LCSC_C10N_0402 = "C15195"
LCSC_C100N_0402 = "C1525"
LCSC_C1U_0402 = "C52923"
LCSC_C1U_50V_0805 = "C28323"
LCSC_C10U_0805 = "C15850"
LCSC_C22U_0805 = "C45783"
LCSC_R0_0402 = "C17168"      # UNI-ROYAL 0402WGF0000TCE 0R (JLCPCB Basic)
LCSC_R100_0402 = "C25076"
LCSC_R1K_0402 = "C11702"
LCSC_R2K7_0402 = "C25885"    # UNI-ROYAL 0402WGF2701TCE 2.7k 1%
LCSC_R2K2_0402 = "C25879"    # UNI-ROYAL 0402WGF2201TCE 2.2k 1% (JLCPCB Basic)
LCSC_R3K3_0402 = "C25890"    # UNI-ROYAL 0402WGF3301TCE 3.3k 1% (JLCPCB Basic)
LCSC_R10K_0402 = "C25744"
LCSC_R47K_0402 = "C25792"
LCSC_R4K7_0402 = "C25900"
LCSC_R100K_0402 = "C25741"
LCSC_R470K_0402 = "C25790"   # UNI-ROYAL 0402WGF4703TCE 470k 1% (JLCPCB Basic)
LCSC_R22_0402 = "C25092"
LCSC_R100_1206 = "C17901"
LCSC_R2R2_0603 = "C22939"    # UNI-ROYAL 0603WAF220KT5E 2.2R 1% 0603 (SSD1677 RESE)
LCSC_B5819W = "C8598"
LCSC_AO3400A = "C20917"
LCSC_AO3422 = "C37130"       # AOS AO3422 55V 2.1A SOT-23 logic-level N-MOSFET (1=G,2=S,3=D)
LCSC_AO3401A = "C15127"
LCSC_USBLC6 = "C7519"
LCSC_PTC2A0 = "C2685749"     # BHFUSE BSMD1206-200-16V 2.0A hold 16V 1206 PTC
LCSC_L_2U2 = "C50543"
LCSC_L_47U = "C86617"        # Sunlord SWPA5040S470MT 47uH 1.1A Isat shielded inductor
LCSC_TPS63001 = "C28060"
LCSC_ESP32S3 = "C3013944"  # ESP32-S3-WROOM-1U-N8R2 (u.FL external FPC antenna!)
LCSC_FPC24 = "C262669"
LCSC_74AHCT1G125 = "C7484"
LCSC_SK6812 = "C5149201"
LCSC_LED_GREEN = "C2286"  # KT-0603R (0603 Red LED, JLCPCB Basic — replaces discontinued C72043)
LCSC_MAX98357A = "C910544"
LCSC_JST_GH2 = "C3029377"  # XUNPU WAFER-GH1.25-2PWB (JST-GH 2P 1.25mm Horiz SMD — replaces OOS C189893)
LCSC_JST_GH6 = "C133065"
LCSC_JST_SH4 = "C160404"
LCSC_SW_TACT = "C318884"


# ---------------------------------------------------------------------------
# Sheet 1: Power, Supercap Backup & 3.3V Buck-Boost
# ---------------------------------------------------------------------------

def build_sheet_01(s: SheetBuilder):
    s.text("01 — POWER INPUT, SUPERCAP BACKUP (EATON PHV-5R4 2.5F), TPS63001 3.3V & SWITCHED +5V_SW", 20.32, 15.24, size=2.032, bold=True)

    # --- Section A: USB-C Daughterboard Input + PTC + ESD ---
    s.text("USB-C DB Input (JST-GH 6p Symmetric: 1,6=+5V 2,5=GND 3=DP 4=DN)", 22.86, 27.94, bold=True)
    j1 = s.place("Connector_Generic:Conn_01x06", "J1", "USB-C_DB_JST-GH6", 35.56, 50.80,
                 footprint=FP_JST_GH6, lcsc=LCSC_JST_GH6, desc="JST-GH 6p to USB-C daughterboard (Symmetric: 1=+5V_RAW, 2=GND, 3=USB_DP, 4=USB_DN, 5=GND, 6=+5V_RAW)")
    # Symmetric power pinout (matches piaf_usbc U_J2 1-to-1; reversed cable cannot short 5V to GND!)
    # Pin1=+5V_RAW, Pin2=GND, Pin3=USB_DP, Pin4=USB_DN, Pin5=GND, Pin6=+5V_RAW
    f1_in = (55.88, j1["1"][1])
    s.wire(j1["1"], f1_in)
    # Pin2=GND (routed clear of Pin3/Pin4 down to GND)
    s.wire_poly([j1["2"], (58.42, j1["2"][1]), (58.42, 53.34)])
    s.pwr("GND", 58.42, 53.34)
    # Pin5=GND
    s.wire_poly([j1["5"], (48.26, j1["5"][1]), (48.26, 63.50)])
    s.pwr("GND", 48.26, 63.50)
    # Pin6=+5V_RAW (via local label VBUS_RAW, zero wire crossings)
    s.wire_poly([j1["6"], (45.72, j1["6"][1]), (45.72, 66.04), (35.56, 66.04)])
    s.label("VBUS_RAW", (35.56, 66.04), rot=180)

    # PTC Fuse F1 on VBUS (2.0A hold @ 25C -> ~1.5A @ 55C; VBUS_RAW tapped upstream of F1)
    f1 = s.place("Device:Polyfuse", "F1", "2.0A_PTC", 66.04, j1["1"][1],
                 footprint=FP_FUSE1206, lcsc=LCSC_PTC2A0, desc="BHFUSE BSMD1206-200-16V 2.0A 16V Resettable PTC Fuse")
    s.wire(f1_in, f1["1"])
    s.label("VBUS_RAW", (50.80, j1["1"][1]))
    s.wire(f1["2"], (86.36, j1["1"][1]))
    s.pwr("+5V", 86.36, 38.10)
    s.wire((86.36, j1["1"][1]), (86.36, 38.10))
    s.pwr_flag(78.74, 38.10)
    s.wire((78.74, 38.10), (86.36, 38.10))
    s.junction(86.36, j1["1"][1])

    # +5V input decoupling C1 (10uF), C2 (100nF)
    c1 = s.place("Device:C", "C1", "10uF", 96.52, 53.34, footprint=FP_C0805, lcsc=LCSC_C10U_0805, desc="10uF 25V 0805 +5V bulk")
    c2 = s.place("Device:C", "C2", "100nF", 106.68, 53.34, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="100nF 16V 0402 +5V bypass")
    s.wire((86.36, j1["1"][1]), (106.68, j1["1"][1]))
    s.wire((96.52, j1["1"][1]), c1["1"])
    s.junction(96.52, j1["1"][1])
    s.wire((106.68, j1["1"][1]), c2["1"])
    s.pwr("GND", 96.52, 60.96)
    s.wire(c1["2"], (96.52, 60.96))
    s.pwr("GND", 106.68, 60.96)
    s.wire(c2["2"], (106.68, 60.96))
    # GND PWR_FLAG
    s.pwr_flag(91.44, 60.96)
    s.wire((91.44, 60.96), (96.52, 60.96))

    # USB ESD Protection U1 (USBLC6-2SC6)
    s.text("USB 2.0 ESD Protection", 55.88, 73.66, bold=True)
    u1 = s.place("Power_Protection:USBLC6-2SC6", "U1", "USBLC6-2SC6", 76.20, 88.90,
                 footprint=FP_SOT23_6, lcsc=LCSC_USBLC6, desc="USB 2.0 ESD Protection SOT-23-6")
    # Pin3 = USB_DP -> U1 IO1_IN (1), Pin4 = USB_DN -> U1 IO2_IN (3)
    s.wire_poly([j1["3"], (50.80, j1["3"][1]), (50.80, u1["1"][1]), u1["1"]])
    s.wire_poly([j1["4"], (53.34, j1["4"][1]), (53.34, u1["3"][1]), u1["3"]])
    s.pwr("+5V", u1["5"][0], u1["5"][1] - 2.54)
    s.wire(u1["5"], (u1["5"][0], u1["5"][1] - 2.54))
    s.pwr("GND", u1["2"][0], u1["2"][1] + 2.54)
    s.wire(u1["2"], (u1["2"][0], u1["2"][1] + 2.54))
    s.wire(u1["6"], (96.52, u1["6"][1]))
    s.glabel("USB_D_P", (96.52, u1["6"][1]), rot=0, shape="bidirectional")
    s.wire(u1["4"], (96.52, u1["4"][1]))
    s.glabel("USB_D_N", (96.52, u1["4"][1]), rot=0, shape="bidirectional")

    # --- Section B: VBUS Power-Loss Sense (3.3k/3.3k Basic -> 2.50V @ 5V, 2.75V @ 5.5V, saves 1 Extended SKU!) ---
    s.text("VBUS Power-Loss Sense (3.3k/3.3k -> 2.50V @ 5V, 2.75V @ 5.5V)", 22.86, 114.30, bold=True)
    r1 = s.place("Device:R", "R1", "2.2k", 40.64, 132.08, footprint=FP_R0402, lcsc=LCSC_R2K2_0402, desc="VBUS_SENSE divider top 2.2k 1% Basic (3.0V @ 5V, 2.85V @ 4.75V)")
    r2 = s.place("Device:R", "R2", "3.3k", 40.64, 147.32, footprint=FP_R0402, lcsc=LCSC_R3K3_0402, desc="VBUS_SENSE divider bottom 3.3k 1%")
    s.wire((40.64, 124.46), r1["1"])
    s.label("VBUS_RAW", (40.64, 124.46))
    s.wire(r1["2"], r2["1"])
    mid_vbus = (40.64, 139.70)
    s.junction(*mid_vbus)
    s.wire(mid_vbus, (55.88, 139.70))
    s.glabel("VBUS_SENSE", (55.88, 139.70), rot=0, shape="output")
    s.pwr("GND", 40.64, 154.94)
    s.wire(r2["2"], (40.64, 154.94))

    # --- Section B2: Supercap Voltage Sense ADC_VCAP (100k/100k + 100nF -> GPIO3) ---
    s.text("Supercap Charge Monitor (100k/100k -> 0..2.7V @ 5.4V + 100nF)", 22.86, 165.10, bold=True)
    r27 = s.place("Device:R", "R27", "100k", 40.64, 182.88, footprint=FP_R0402, lcsc=LCSC_R100K_0402, desc="ADC_VCAP divider top 100k")
    r28 = s.place("Device:R", "R28", "100k", 40.64, 198.12, footprint=FP_R0402, lcsc=LCSC_R100K_0402, desc="ADC_VCAP divider bottom 100k")
    c56 = s.place("Device:C", "C56", "100nF", 50.80, 198.12, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="ADC_VCAP filter cap 100nF")
    s.wire((40.64, 175.26), r27["1"])
    s.label("VCAP", (40.64, 175.26))
    s.wire(r27["2"], r28["1"])
    mid_vcap = (40.64, 190.50)
    s.junction(*mid_vcap)
    s.wire(mid_vcap, (60.96, 190.50))
    s.wire((50.80, 190.50), c56["1"])
    s.junction(50.80, 190.50)
    s.glabel("ADC_VCAP", (60.96, 190.50), rot=0, shape="output")
    s.pwr("GND", 40.64, 205.74)
    s.wire(r28["2"], (40.64, 205.74))
    s.pwr("GND", 50.80, 205.74)
    s.wire(c56["2"], (50.80, 205.74))

    # --- Section C: Supercapacitor Charger (4x 100R 1206 = 25R @ 1.0W) & Ideal-ORing ---
    s.text("Supercap Charger (4x100R=25R 1W) & ORing", 132.08, 27.94, bold=True)
    # Main +5V -> D1 -> VSYS
    d1 = s.place("Device:D_Schottky", "D1", "B5819W", 154.94, 44.45,
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="40V 1A Schottky ORing (+5V -> VSYS)")
    s.pwr("+5V", 139.70, 38.10)
    s.wire_poly([(139.70, 38.10), (139.70, 44.45), d1["2"]])
    s.wire(d1["1"], (185.42, 44.45))
    s.label("VSYS", (180.34, 44.45))
    s.pwr_flag(185.42, 38.10)
    s.wire((185.42, 44.45), (185.42, 38.10))
    s.junction(185.42, 44.45)

    # Supercap charge path: +5V -> 4x 100R 1206 parallel (R3, R24, R25, R26 = 25R 1.0W) -> D2 -> VCAP -> J2
    r3_ys = [55.88, 66.04, 76.20, 86.36]
    s.wire((139.70, 44.45), (139.70, r3_ys[-1]))
    s.junction(139.70, 44.45)
    s.wire((154.94, r3_ys[0]), (154.94, r3_ys[-1]))
    for idx, (rref, ry) in enumerate(zip(("R3", "R24", "R25", "R26"), r3_ys)):
        r = s.place("Device:R", rref, "100R_1206", 147.32, ry, rot=90,
                    footprint=FP_R1206, lcsc=LCSC_R100_1206, desc="100R 1/4W 1206 supercap charge bank (4x parallel = 25R 1W)")
        s.wire((139.70, ry), r["1"])
        s.wire(r["2"], (154.94, ry))
        if idx < 3:
            s.junction(139.70, ry)
            s.junction(154.94, ry)

    d2 = s.place("Device:D_Schottky", "D2", "B5819W", 165.10, r3_ys[0],
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="40V 1A Schottky supercap charge diode")
    s.wire((154.94, r3_ys[0]), d2["2"])
    s.wire(d2["1"], (175.26, r3_ys[0]))
    s.label("VCAP", (170.18, r3_ys[0]))

    # Supercap discharge path: VCAP -> D3 -> VSYS
    d3 = s.place("Device:D_Schottky", "D3", "B5819W", 175.26, 50.80, rot=90,
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="40V 1A Schottky supercap discharge diode")
    s.wire((175.26, r3_ys[0]), d3["2"])
    s.junction(175.26, r3_ys[0])
    s.wire(d3["1"], (175.26, 44.45))
    s.junction(175.26, 44.45)

    # J2: Supercap Eaton PHV-5R4 2.5F connector (JST-GH 2p)
    j2 = s.place("Connector_Generic:Conn_01x02", "J2", "SUPERCAP_PHV-5R4_2.5F", 154.94, 101.60,
                 footprint=FP_JST_GH2, lcsc=LCSC_JST_GH2, desc="JST-GH 2p to Eaton PHV-5R4 2.5F 5.4V Supercap")
    s.wire_poly([(175.26, r3_ys[0]), (175.26, j2["1"][1]), j2["1"]])
    s.pwr("GND", j2["2"][0] + 5.08, j2["2"][1] + 5.08)
    s.wire_poly([j2["2"], (j2["2"][0] + 5.08, j2["2"][1]), (j2["2"][0] + 5.08, j2["2"][1] + 5.08)])

    # --- Section D: TI TPS63001DRCR 3.3V Buck-Boost ---
    s.text("3.3V Buck-Boost (1.8V-5.5V -> 3.30V, VINA RC Filtered)", 223.52, 27.94, bold=True)
    u2 = s.place("Regulator_Switching:TPS63001", "U2", "TPS63001DRCR", 261.62, 60.96,
                 footprint=FP_TPS63001, lcsc=LCSC_TPS63001, desc="TI TPS63001DRCR 3.3V Fixed Buck-Boost VSON-10")

    # Connect VSYS to VIN (5)
    s.wire_poly([(185.42, 44.45), (241.30, 44.45), (241.30, u2["5"][1]), u2["5"]])

    # TI SLVS520 Recommended VINA RC Filter: R20 (100R) from VSYS -> VINA (8) + C54 (100nF) to GND
    r20 = s.place("Device:R", "R20", "100R", 223.52, 53.34, rot=90,
                  footprint=FP_R0402, lcsc=LCSC_R100_0402, desc="TPS63001 VINA RC filter 100R")
    s.wire_poly([(215.90, 44.45), (215.90, 53.34), r20["1"]])
    s.junction(215.90, 44.45)
    s.wire(r20["2"], u2["8"])
    s.pwr_flag(231.14, 48.26)
    s.wire((231.14, 53.34), (231.14, 48.26))
    s.junction(231.14, 53.34)
    c54 = s.place("Device:C", "C54", "100nF", 231.14, 63.50,
                  footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="TPS63001 VINA RC filter 100nF")
    s.wire((231.14, 53.34), c54["1"])
    s.pwr("GND", 231.14, 71.12)
    s.wire(c54["2"], (231.14, 71.12))

    # EN (6) and PS/SYNC (7) pulled up to filtered VINA via R4 (100k) — no 4-way crossing
    r4 = s.place("Device:R", "R4", "100k", 240.03, 55.88, rot=90,
                 footprint=FP_R0402, lcsc=LCSC_R100K_0402, desc="TPS63001 EN & PS/SYNC pull-up to VINA")
    s.wire_poly([(233.68, 53.34), (233.68, 55.88), r4["1"]])
    s.junction(233.68, 53.34)
    s.wire(r4["2"], u2["6"])
    s.wire_poly([(246.38, 55.88), (246.38, u2["7"][1]), u2["7"]])
    s.junction(246.38, 55.88)

    # Input decoupling on VSYS: C3 (10uF), C4 (100nF)
    c3 = s.place("Device:C", "C3", "10uF", 198.12, 55.88, footprint=FP_C0805, lcsc=LCSC_C10U_0805, desc="TPS63001 VIN 10uF")
    c4 = s.place("Device:C", "C4", "100nF", 205.74, 55.88, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="TPS63001 VIN 100nF")
    s.wire((198.12, 44.45), c3["1"])
    s.junction(198.12, 44.45)
    s.wire((205.74, 44.45), c4["1"])
    s.junction(205.74, 44.45)
    s.pwr("GND", 198.12, 66.04)
    s.wire(c3["2"], (198.12, 66.04))
    s.pwr("GND", 205.74, 66.04)
    s.wire(c4["2"], (205.74, 66.04))

    # L1 (2.2uH, Isat=3.2A SWPA4018S2R2MT) between L1(4) and L2(2)
    l1 = s.place("Device:L", "L1", "2.2uH", 241.30, 66.04, rot=90,
                 footprint=FP_L_2U2, lcsc=LCSC_L_2U2, desc="SWPA4018S2R2MT 2.2uH 3.2A Isat Buck-Boost Inductor")
    s.wire_poly([u2["4"], (241.30, u2["4"][1]), l1["2"]])
    s.wire_poly([u2["2"], (241.30, u2["2"][1]), l1["1"]])

    # PGND(3), GND(9), EPAD(11) -> GND
    gnd_y = 83.82
    s.wire(u2["3"], (u2["3"][0], gnd_y))
    s.wire(u2["9"], (u2["9"][0], gnd_y))
    s.wire(u2["11"], (u2["11"][0], gnd_y))
    s.wire((u2["3"][0], gnd_y), (u2["11"][0], gnd_y))
    s.junction(u2["9"][0], gnd_y)
    s.pwr("GND", u2["9"][0], gnd_y + 2.54)
    s.wire((u2["9"][0], gnd_y), (u2["9"][0], gnd_y + 2.54))

    # VOUT (1) & FB (10) -> +3.3V + C5 (22uF), C6 (22uF), C7 (100nF)
    s.wire(u2["1"], (309.88, u2["1"][1]))
    s.wire_poly([u2["10"], (281.94, u2["10"][1]), (281.94, u2["1"][1])])
    s.junction(281.94, u2["1"][1])
    s.pwr("+3.3V", 309.88, u2["1"][1] - 5.08)
    s.wire((309.88, u2["1"][1]), (309.88, u2["1"][1] - 5.08))

    for idx, (cref, cval, cfp, clcsc, cx) in enumerate([
        ("C5", "22uF", FP_C0805, LCSC_C22U_0805, 289.56),
        ("C6", "22uF", FP_C0805, LCSC_C22U_0805, 297.18),
        ("C7", "100nF", FP_C0402, LCSC_C100N_0402, 304.80),
    ]):
        c = s.place("Device:C", cref, cval, cx, 60.96, footprint=cfp, lcsc=clcsc, desc=f"+3.3V output cap {cval}")
        s.wire((cx, u2["1"][1]), c["1"])
        s.junction(cx, u2["1"][1])
        s.pwr("GND", cx, 71.12)
        s.wire(c["2"], (cx, 71.12))

    # --- Section E: Switched +5V_SW High-Side Load Switch (AO3401A + AO3400A + G-S RC Soft-Start) ---
    s.text("Switched +5V_SW Load Switch (0mA on Power Loss, 47k+100nF G-S Soft-Start -> 0V Hot-Plug Glitch, <250mA Inrush)", 132.08, 114.30, bold=True)
    q1 = s.place("Transistor_FET:AO3401A", "Q1", "AO3401A", 182.88, 134.62, rot=180,
                 footprint=FP_SOT23, lcsc=LCSC_AO3401A, desc="P-Ch MOSFET -30V -4A (+5V_SW high-side switch)")
    # Source (pin 2) -> +5V
    s.pwr("+5V", q1["2"][0], q1["2"][1] - 5.08)
    s.wire(q1["2"], (q1["2"][0], q1["2"][1] - 5.08))
    # Drain (pin 3) -> +5V_SW + PWR_FLAG + C8 (22uF)
    s.wire_poly([q1["3"], (q1["3"][0], 144.78), (226.06, 144.78)])
    s.pwr("+5V_SW", 226.06, 139.70)
    s.wire((226.06, 144.78), (226.06, 139.70))
    s.pwr_flag(215.90, 139.70)
    s.wire((215.90, 139.70), (226.06, 139.70))
    c8 = s.place("Device:C", "C8", "22uF", 210.82, 154.94, footprint=FP_C0805, lcsc=LCSC_C22U_0805, desc="+5V_SW bulk decoupling")
    s.wire((210.82, 144.78), c8["1"])
    s.junction(210.82, 144.78)
    s.pwr("GND", 210.82, 165.10)
    s.wire(c8["2"], (210.82, 165.10))

    # Gate pull-up R5 (100k) + Gate-Source C55 (100nF) to +5V -> Vgs=0V on hot-plug, smooth ~3.2ms ramp!
    r5 = s.place("Device:R", "R5", "100k", 195.58, 129.54, footprint=FP_R0402, lcsc=LCSC_R100K_0402, desc="Q1 P-Ch gate pull-up to +5V")
    s.pwr("+5V", 195.58, 121.92)
    s.wire((195.58, 121.92), r5["1"])
    s.wire_poly([q1["1"], (203.20, q1["1"][1])])
    s.wire(r5["2"], (195.58, q1["1"][1]))
    s.junction(195.58, q1["1"][1])

    c55 = s.place("Device:C", "C55", "100nF", 203.20, 129.54, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="Q1 Gate-Source 100nF soft-start & hot-plug clamp cap")
    s.pwr("+5V", 203.20, 121.92)
    s.wire((203.20, 121.92), c55["1"])
    s.wire(c55["2"], (203.20, q1["1"][1]))

    # R21 (47k) series gate resistor between Q2 Drain and Q1 Gate (Vgs_on = -3.4V, tau = 3.2ms, I_inrush < 250mA)
    r21 = s.place("Device:R", "R21", "47k", 195.58, 152.40, footprint=FP_R0402, lcsc=LCSC_R47K_0402, desc="Q1 gate 47k RC soft-start resistor")
    s.wire((195.58, q1["1"][1]), r21["1"])

    # Q2: AO3400A N-Ch level-shifter driver for Q1 Gate
    q2 = s.place("Transistor_FET:AO3400A", "Q2", "AO3400A", 193.04, 165.10, rot=0,
                 footprint=FP_SOT23, lcsc=LCSC_AO3400A, desc="N-Ch MOSFET 3.3V->5V gate driver for Q1")
    s.wire(r21["2"], q2["3"])
    # Source (pin 2) -> GND
    s.pwr("GND", q2["2"][0], q2["2"][1] + 5.08)
    s.wire(q2["2"], (q2["2"][0], q2["2"][1] + 5.08))
    # Gate (pin 1) -> LED_PWR_EN + R6 (100k pull-down)
    r6 = s.place("Device:R", "R6", "100k", 175.26, 172.72, footprint=FP_R0402, lcsc=LCSC_R100K_0402, desc="LED_PWR_EN gate pull-down")
    s.wire(q2["1"], (154.94, q2["1"][1]))
    s.wire((175.26, q2["1"][1]), r6["1"])
    s.junction(175.26, q2["1"][1])
    s.pwr("GND", 175.26, 180.34)
    s.wire(r6["2"], (175.26, 180.34))
    s.glabel("LED_PWR_EN", (154.94, q2["1"][1]), rot=180, shape="input")


# ---------------------------------------------------------------------------
# Sheet 2: ESP32-S3-WROOM-1-N8R2, USB, Debug & Expansion
# ---------------------------------------------------------------------------

def build_sheet_02(s: SheetBuilder):
    s.text("02 — MCU ESP32-S3-WROOM-1-N8R2, RESET/BOOT, NATIVE USB, QWIIC & EXPANSION", 20.32, 15.24, size=2.032, bold=True)

    # Central MCU U3
    u3 = s.place("RF_Module:ESP32-S3-WROOM-1", "U3", "ESP32-S3-WROOM-1U-N8R2", 147.32, 114.30,
                 footprint=FP_ESP32S3, lcsc=LCSC_ESP32S3, desc="ESP32-S3-WROOM-1U-N8R2 (8MB Flash, 2MB PSRAM, u.FL external FPC antenna)")

    # Power + Decoupling (22uF + 10uF + 100nF)
    s.wire(u3["2"], (111.76, u3["2"][1]))
    s.pwr("+3.3V", 111.76, u3["2"][1] - 5.08)
    s.wire((111.76, u3["2"][1]), (111.76, u3["2"][1] - 5.08))

    s.text("MCU Decoupling (Close to Pin 2)", 25.40, 35.56, bold=True)
    for cref, cval, cfp, clcsc, cx in [
        ("C9", "22uF", FP_C0805, LCSC_C22U_0805, 33.02),
        ("C10", "10uF", FP_C0805, LCSC_C10U_0805, 43.18),
        ("C11", "100nF", FP_C0402, LCSC_C100N_0402, 53.34),
    ]:
        c = s.place("Device:C", cref, cval, cx, 53.34, footprint=cfp, lcsc=clcsc, desc=f"ESP32-S3 3.3V decoupling {cval}")
        s.pwr("+3.3V", cx, 43.18)
        s.wire((cx, 43.18), c["1"])
        s.pwr("GND", cx, 63.50)
        s.wire(c["2"], (cx, 63.50))

    # GND pins (1, 40, 41)
    gx = 119.38
    s.wire(u3["1"], (gx, u3["1"][1]))
    s.wire(u3["40"], (gx, u3["40"][1]))
    s.wire(u3["41"], (gx, u3["41"][1]))
    s.wire((gx, u3["1"][1]), (gx, u3["41"][1] + 5.08))
    s.junction(gx, u3["40"][1])
    s.junction(gx, u3["41"][1])
    s.pwr("GND", gx, u3["41"][1] + 5.08)

    # EN RC Reset Circuit (10k + 1uF + 100R contact limit + SW1 RST)
    s.text("EN Reset RC (10k + 1uF + 100R) & RST Button", 25.40, 76.20, bold=True)
    en_y = u3["3"][1]  # 91.44
    r37 = s.place("Device:R", "R37", "100R", 66.04, en_y, rot=90, footprint=FP_R0402, lcsc=LCSC_R100_0402, desc="SW1 RST 100R series cap-discharge current limiter (33mA max)")
    s.wire(u3["3"], r37["2"])
    r7 = s.place("Device:R", "R7", "10k", 86.36, en_y - 7.62, footprint=FP_R0402, lcsc=LCSC_R10K_0402, desc="ESP32-S3 EN pull-up")
    s.pwr("+3.3V", 86.36, en_y - 15.24)
    s.wire((86.36, en_y - 15.24), r7["1"])
    s.wire(r7["2"], (86.36, en_y))
    s.junction(86.36, en_y)
    c12 = s.place("Device:C", "C12", "1uF", 76.20, en_y + 7.62, footprint=FP_C0402, lcsc=LCSC_C1U_0402, desc="ESP32-S3 EN RC delay 1uF")
    s.wire((76.20, en_y), c12["1"])
    s.junction(76.20, en_y)
    s.pwr("GND", 76.20, en_y + 15.24)
    s.wire(c12["2"], (76.20, en_y + 15.24))
    sw1 = s.place("Switch:SW_Push", "SW1", "RST", 50.80, en_y, footprint=FP_SW_TACT, lcsc=LCSC_SW_TACT, desc="Tactile Reset button")
    s.wire(sw1["2"], r37["1"])
    s.pwr("GND", 40.64, en_y + 5.08)
    s.wire_poly([sw1["1"], (40.64, en_y), (40.64, en_y + 5.08)])

    # Left-side GPIOs -> Global Labels
    left_map = {
        "39": ("EXT_GPIO1", "bidirectional"),
        "38": ("EXT_GPIO2", "bidirectional"),
        "15": ("ADC_VCAP", "input"),
        "4": ("BTN_VIEW", "input"),
        "5": ("BTN_LIGHT", "input"),
        "6": ("VBUS_SENSE", "input"),
        "7": ("I2S_DIN", "output"),
        "12": ("I2C_SDA", "bidirectional"),
        "17": ("I2C_SCL", "output"),
        "18": ("EPD_CS", "output"),
        "19": ("EPD_MOSI", "output"),
        "20": ("EPD_SCLK", "output"),
        "21": ("EPD_DC", "output"),
        "22": ("EPD_RST", "output"),
        "8": ("I2S_BCLK", "output"),
        "9": ("I2S_LRC", "output"),
    }
    for pin_num, (lname, shape) in left_map.items():
        p = u3[pin_num]
        s.wire(p, (p[0] - 12.70, p[1]))
        s.glabel(lname, (p[0] - 12.70, p[1]), rot=180, shape=shape)

    # Right-side GPIOs -> Global Labels / Circuits
    # UART0 TX/RX (37, 36)
    s.wire(u3["37"], (175.26, u3["37"][1]))
    s.label("UART0_TX", (175.26, u3["37"][1]))
    s.wire(u3["36"], (175.26, u3["36"][1]))
    s.label("UART0_RX", (175.26, u3["36"][1]))

    # IO0 (pin 27): Internal BOOT button ONLY + 10k pull-up + 100R series contact/ESD limiter
    io0_y = u3["27"][1]
    s.wire(u3["27"], (193.04, io0_y))
    r8 = s.place("Device:R", "R8", "10k", 182.88, io0_y - 12.70, footprint=FP_R0402, lcsc=LCSC_R10K_0402, desc="IO0/BOOT pull-up 10k")
    s.pwr("+3.3V", 182.88, io0_y - 20.32)
    s.wire((182.88, io0_y - 20.32), r8["1"])
    s.wire(r8["2"], (182.88, io0_y))
    s.junction(182.88, io0_y)
    r38 = s.place("Device:R", "R38", "100R", 193.04, io0_y - 5.08, footprint=FP_R0402, lcsc=LCSC_R100_0402, desc="SW2 BOOT 100R series contact/ESD limiter")
    s.wire((193.04, io0_y), r38["2"])
    sw2 = s.place("Switch:SW_Push", "SW2", "BOOT", 203.20, io0_y - 12.70, footprint=FP_SW_TACT, lcsc=LCSC_SW_TACT, desc="Tactile BOOT button (IO0)")
    s.wire_poly([r38["1"], (193.04, io0_y - 12.70), sw2["1"]])
    s.pwr("GND", 213.36, io0_y - 7.62)
    s.wire_poly([sw2["2"], (213.36, io0_y - 12.70), (213.36, io0_y - 7.62)])

    # Native USB D- (13) and D+ (14) with 22R series resistors (placed right of LED_DATA/LED_PWR_EN labels)
    r9 = s.place("Device:R", "R9", "22R", 198.12, u3["13"][1], rot=90, footprint=FP_R0402, lcsc=LCSC_R22_0402, desc="USB D- 22R series")
    r10 = s.place("Device:R", "R10", "22R", 198.12, u3["14"][1], rot=90, footprint=FP_R0402, lcsc=LCSC_R22_0402, desc="USB D+ 22R series")
    s.wire(u3["13"], r9["1"])
    s.wire(r9["2"], (210.82, u3["13"][1]))
    s.glabel("USB_D_N", (210.82, u3["13"][1]), rot=0, shape="bidirectional")
    s.wire(u3["14"], r10["1"])
    s.wire(r10["2"], (210.82, u3["14"][1]))
    s.glabel("USB_D_P", (210.82, u3["14"][1]), rot=0, shape="bidirectional")

    right_map = {
        "10": ("LED_DATA", "output"),
        "11": ("LED_PWR_EN", "output"),
        "23": ("EPD_BUSY", "input"),
        "31": ("EXT_GPIO38", "bidirectional"),
        "33": ("AMP_SD", "output"),
        "34": ("BTN_ACTION", "input"),
    }
    for pin_num, (lname, shape) in right_map.items():
        p = u3[pin_num]
        s.wire(p, (p[0] + 10.16, p[1]))
        s.glabel(lname, (p[0] + 10.16, p[1]), rot=0, shape=shape)

    # IO39 (pin 32): Status / Debug Green LED (R33 1k + D7 0603 Green -> GND, placed clear of EXT_GPIO38)
    p39 = u3["32"]
    r33 = s.place("Device:R", "R33", "1k", 198.12, p39[1], rot=90,
                  footprint=FP_R0402, lcsc=LCSC_R1K_0402, desc="Status LED current limit 1k")
    d7 = s.place("Device:LED", "D7", "LED_Red", 213.36, p39[1],
                 footprint=FP_LED0603, lcsc=LCSC_LED_GREEN, desc="0603 Red Status/Debug LED on GPIO39 (KT-0603R Basic)")
    s.wire(p39, r33["1"])
    s.wire(r33["2"], d7["2"])
    s.pwr("GND", d7["1"][0] + 5.08, p39[1] + 5.08)
    s.wire_poly([d7["1"], (d7["1"][0] + 5.08, p39[1]), (d7["1"][0] + 5.08, p39[1] + 5.08)])

    # Unused right pins explicitly marked No-Connect
    for unused in ("28", "29", "30", "35", "26", "16", "24", "25"):
        s.no_connect(u3[unused])

    # --- Section B: UART0 Debug SMD Test Pads (J3, no DNP) ---
    s.text("UART0 Debug SMD Test Pads (1x4 2.54mm)", 236.22, 35.56, bold=True)
    j3 = s.place("Connector_Generic:Conn_01x04", "J3", "UART0_DEBUG_TP", 248.92, 53.34,
                 footprint=FP_TP1X4, lcsc="", desc="1x4 2.54mm SMD UART0 Debug Test Pads", bom_include=False)
    s.pwr("+3.3V", j3["1"][0] + 5.08, j3["1"][1] - 2.54)
    s.wire_poly([j3["1"], (j3["1"][0] + 5.08, j3["1"][1]), (j3["1"][0] + 5.08, j3["1"][1] - 2.54)])
    s.pwr("GND", j3["2"][0] + 5.08, j3["2"][1] + 2.54)
    s.wire_poly([j3["2"], (j3["2"][0] + 5.08, j3["2"][1]), (j3["2"][0] + 5.08, j3["2"][1] + 2.54)])
    s.wire(j3["3"], (j3["3"][0] + 10.16, j3["3"][1]))
    s.label("UART0_TX", (j3["3"][0] + 10.16, j3["3"][1]))
    s.wire(j3["4"], (j3["4"][0] + 10.16, j3["4"][1]))
    s.label("UART0_RX", (j3["4"][0] + 10.16, j3["4"][1]))

    # --- Section C: Qwiic / STEMMA QT I2C Port (J4, JST-SH 4p) ---
    s.text("Qwiic / STEMMA QT I2C Expansion", 236.22, 83.82, bold=True)
    j4 = s.place("Connector_Generic:Conn_01x04", "J4", "QWIIC_JST-SH4", 248.92, 101.60,
                 footprint=FP_JST_SH4, lcsc=LCSC_JST_SH4, desc="JST-SH 4p Qwiic/STEMMA QT (GND, 3V3, SDA, SCL)")
    s.pwr("GND", j4["1"][0] + 5.08, j4["1"][1] + 2.54)
    s.wire_poly([j4["1"], (j4["1"][0] + 5.08, j4["1"][1]), (j4["1"][0] + 5.08, j4["1"][1] + 2.54)])
    s.pwr("+3.3V", j4["2"][0] + 10.16, j4["2"][1] - 2.54)
    s.wire_poly([j4["2"], (j4["2"][0] + 10.16, j4["2"][1]), (j4["2"][0] + 10.16, j4["2"][1] - 2.54)])
    s.wire(j4["3"], (j4["3"][0] + 10.16, j4["3"][1]))
    s.glabel("I2C_SDA", (j4["3"][0] + 10.16, j4["3"][1]), rot=0, shape="bidirectional")
    s.wire(j4["4"], (j4["4"][0] + 10.16, j4["4"][1]))
    s.glabel("I2C_SCL", (j4["4"][0] + 10.16, j4["4"][1]), rot=0, shape="input")

    # --- Section D: 6-Pin Free GPIO Expansion SMD Test Pads (J5, no DNP) ---
    s.text("Free GPIO Expansion SMD Test Pads (5V, 3V3, GND, IO1, IO2, IO38)", 236.22, 132.08, bold=True)
    j5 = s.place("Connector_Generic:Conn_01x06", "J5", "EXT_GPIO_TP", 248.92, 154.94,
                 footprint=FP_TP1X6, lcsc="", desc="1x6 2.54mm SMD Free GPIO Expansion Test Pads", bom_include=False)
    s.pwr("+5V", j5["1"][0] + 5.08, j5["1"][1] - 2.54)
    s.wire_poly([j5["1"], (j5["1"][0] + 5.08, j5["1"][1]), (j5["1"][0] + 5.08, j5["1"][1] - 2.54)])
    s.pwr("+3.3V", j5["2"][0] + 12.70, j5["2"][1] - 2.54)
    s.wire_poly([j5["2"], (j5["2"][0] + 12.70, j5["2"][1]), (j5["2"][0] + 12.70, j5["2"][1] - 2.54)])
    s.pwr("GND", j5["3"][0] + 5.08, j5["3"][1] + 2.54)
    s.wire_poly([j5["3"], (j5["3"][0] + 5.08, j5["3"][1]), (j5["3"][0] + 5.08, j5["3"][1] + 2.54)])
    for pnum, lname in [("4", "EXT_GPIO1"), ("5", "EXT_GPIO2"), ("6", "EXT_GPIO38")]:
        s.wire(j5[pnum], (j5[pnum][0] + 12.70, j5[pnum][1]))
        s.glabel(lname, (j5[pnum][0] + 12.70, j5[pnum][1]), rot=0, shape="bidirectional")


# ---------------------------------------------------------------------------
# Sheet 3: E-Ink GDEY0426T82 (SSD1677) ±20V Boost & FPC
# ---------------------------------------------------------------------------

def build_sheet_03(s: SheetBuilder):
    s.text("03 — E-INK GDEY0426T82 (SSD1677) 24-PIN FPC & ±20V BOOST / NEGATIVE CHARGE PUMP", 20.32, 15.24, size=2.032, bold=True)
    s.text("SSD1677 Ref Boost: L2=47uH (SWPA5040S470MT, Isat=1.1A, C86617), Q3=AO3422 (55V/2.1A, C37130), R12=2.2R 1% (0603, C22939; 3R also compatible).", 20.32, 22.86, size=1.27, bold=False)

    # J6: 24-pin FPC connector
    # NOTE: connector_pin = 25 - fpc_pin (FPC wraps around right edge of MB onto rear F.Cu
    # with FPC Pin 1 at TOP = Connector Pin 24, down to FPC Pin 24 at BOTTOM = Connector Pin 1;
    # verified against physical Waveshare 4.26" HAT photo).
    j6 = s.place("Piaf:GDEY0426T82_FPC24", "J6", "AFC01-S24FCA-00", 147.32, 101.60,
                 footprint=FP_FPC24, lcsc=LCSC_FPC24, desc="Jushuo 24p 0.5mm Bottom-Contact FPC for GDEY0426T82")
    fpc = lambda n: j6[str(25 - n)]

    # No-connect FPC pins: 1, 4, 6, 7, 19 -> Connector pins 24, 21, 19, 18, 6
    for nc_fpc in (1, 4, 6, 7, 19):
        s.no_connect(fpc(nc_fpc))

    # GDR (FPC 2 -> Conn 23) and RESE (FPC 3 -> Conn 22) labels -> Boost stage on left
    s.wire(fpc(2), (fpc(2)[0] - 10.16, fpc(2)[1]))
    s.label("EPD_GDR", (fpc(2)[0] - 10.16, fpc(2)[1]), rot=180)
    s.wire(fpc(3), (fpc(3)[0] - 10.16, fpc(3)[1]))
    s.label("EPD_RESE", (fpc(3)[0] - 10.16, fpc(3)[1]), rot=180)

    # VSH2 (FPC 5 -> Conn 20) -> C13 (1uF 50V) to GND (placed left of SPI global labels to prevent overlap)
    c13 = s.place("Device:C", "C13", "1uF_50V", 96.52, fpc(5)[1] + 5.08,
                  footprint=FP_C0805, lcsc=LCSC_C1U_50V_0805, desc="E-Ink VSH2 1uF 50V X7R")
    s.wire_poly([fpc(5), (96.52, fpc(5)[1]), c13["1"]])
    s.pwr("GND", 96.52, c13["2"][1] + 2.54)
    s.wire(c13["2"], (96.52, c13["2"][1] + 2.54))

    # BS1 (FPC 8 -> Conn 17) -> GND (4-wire SPI)
    s.pwr("GND", fpc(8)[0] - 7.62, fpc(8)[1] + 2.54)
    s.wire_poly([fpc(8), (fpc(8)[0] - 7.62, fpc(8)[1]), (fpc(8)[0] - 7.62, fpc(8)[1] + 2.54)])

    # SPI + Control Signals (FPC 9..14 -> Conn 16..11)
    spi_map = [
        (9,  "EPD_BUSY", "output"),
        (10, "EPD_RST",  "input"),
        (11, "EPD_DC",   "input"),
        (12, "EPD_CS",   "input"),
        (13, "EPD_SCLK", "input"),
        (14, "EPD_MOSI", "input"),
    ]
    for fpc_pin, lname, shape in spi_map:
        p = fpc(fpc_pin)
        s.wire(p, (p[0] - 15.24, p[1]))
        s.glabel(lname, (p[0] - 15.24, p[1]), rot=180, shape=shape)

    # Right side of J6: Power & HV Rails (FPC 15..24 -> Conn 10..1)
    # VDDIO (FPC 15 -> Conn 10) & VCI (FPC 16 -> Conn 9) -> +3.3V
    s.wire(fpc(15), (180.34, fpc(15)[1]))
    s.wire(fpc(16), (180.34, fpc(16)[1]))
    s.wire((180.34, fpc(15)[1]), (180.34, fpc(16)[1]))
    s.junction(180.34, fpc(15)[1])
    s.pwr("+3.3V", 180.34, fpc(15)[1] - 7.62)
    s.wire((180.34, fpc(15)[1]), (180.34, fpc(15)[1] - 7.62))

    # C14 (1uF 50V VDDIO), C15 (10uF VCI), C16 (100nF VCI)
    s.text("3.3V Logic & Analog Decoupling", 190.50, 48.26, bold=True)
    for cref, cval, cfp, clcsc, cx in [
        ("C14", "1uF_50V", FP_C0805, LCSC_C1U_50V_0805, 195.58),
        ("C15", "10uF", FP_C0805, LCSC_C10U_0805, 205.74),
        ("C16", "100nF", FP_C0402, LCSC_C100N_0402, 215.90),
    ]:
        c = s.place("Device:C", cref, cval, cx, 63.50, footprint=cfp, lcsc=clcsc, desc=f"E-Ink 3.3V cap {cval}")
        s.pwr("+3.3V", cx, 55.88)
        s.wire((cx, 55.88), c["1"])
        s.pwr("GND", cx, 71.12)
        s.wire(c["2"], (cx, 71.12))

    # VSS (FPC 17 -> Conn 8) -> GND
    s.pwr("GND", fpc(17)[0] + 7.62, fpc(17)[1] + 2.54)
    s.wire_poly([fpc(17), (fpc(17)[0] + 7.62, fpc(17)[1]), (fpc(17)[0] + 7.62, fpc(17)[1] + 2.54)])

    # HV / Regulated Rail Capacitors: VDD(FPC 18->Conn 7), VSH1(20->5), VGH(21->4), VSL(22->3), VGL(23->2), VCOM(24->1)
    s.text("HV & Regulated Rail Capacitors (1uF 50V X7R)", 190.50, 86.36, bold=True)
    hv_rails = [
        (18, "C17", "EPD_VDD",  195.58),
        (20, "C18", "EPD_VSH1", 208.28),
        (21, "C19", "EPD_VGH",  220.98),
        (22, "C20", "EPD_VSL",  233.68),
        (23, "C21", "EPD_VGL",  246.38),
        (24, "C22", "EPD_VCOM", 259.08),
    ]
    for fpc_pin, cref, lnm, cx in hv_rails:
        p = fpc(fpc_pin)
        s.wire(p, (p[0] + 12.70, p[1]))
        s.label(lnm, (p[0] + 12.70, p[1]))
        c = s.place("Device:C", cref, "1uF_50V", cx, 106.68, footprint=FP_C0805, lcsc=LCSC_C1U_50V_0805, desc=f"E-Ink {lnm} 1uF 50V X7R")
        s.wire(c["1"], (cx, 96.52))
        s.label(lnm, (cx, 96.52))
        s.pwr("GND", cx, 116.84)
        s.wire(c["2"], (cx, 116.84))

    # --- ±20V Boost & Negative Charge Pump Stage (Left side) ---
    s.text("±20V Boost & Negative Charge Pump (SSD1677 Reference)", 22.86, 40.64, bold=True)
    # L2 (47uH, Isat=1.1A Sunlord SWPA5040S470MT) from +3.3V to EPD_SW
    l2 = s.place("Device:L", "L2", "47uH", 45.72, 60.96, footprint=FP_L_47U, lcsc=LCSC_L_47U, desc="Sunlord SWPA5040S470MT 47uH 1.1A Isat Shielded E-Ink Boost Inductor")
    s.pwr("+3.3V", 33.02, 55.88)
    s.wire_poly([(33.02, 55.88), (33.02, 60.96), l2["1"]])
    sw_node = (60.96, 60.96)
    s.wire(l2["2"], sw_node)
    s.junction(*sw_node)

    # Q3 (AO3422, 55V 2.1A logic-level N-MOSFET): Drain=EPD_SW, Gate=EPD_GDR, Source=EPD_RESE
    q3 = s.place("Transistor_FET:AO3422", "Q3", "AO3422", 58.42, 76.20,
                 footprint=FP_SOT23, lcsc=LCSC_AO3422, desc="AOS AO3422 55V 2.1A Logic-Level N-Ch MOSFET SOT-23 (1=G,2=S,3=D)")
    s.wire(sw_node, q3["3"])  # Drain at (60.96, 71.12)
    # Gate -> EPD_GDR + R11 (10k pull-down)
    s.wire(q3["1"], (33.02, q3["1"][1]))
    s.label("EPD_GDR", (33.02, q3["1"][1]), rot=180)
    r11 = s.place("Device:R", "R11", "10k", 43.18, 86.36, footprint=FP_R0402, lcsc=LCSC_R10K_0402, desc="E-Ink MOSFET gate pull-down")
    s.wire((43.18, q3["1"][1]), r11["1"])
    s.junction(43.18, q3["1"][1])
    s.pwr("GND", 43.18, 93.98)
    s.wire(r11["2"], (43.18, 93.98))

    # Source -> EPD_RESE + R12 (2.2R 1% 0603, Waveshare 4.26 HAT / SSD1677 ref) to GND
    r12 = s.place("Device:R", "R12", "2.2R_1%", 60.96, 91.44, footprint=FP_R0603, lcsc=LCSC_R2R2_0603, desc="E-Ink SSD1677 RESE current sense 2.2 ohm 1% 0603 (Waveshare 4.26 HAT ref)")
    s.wire(q3["2"], r12["1"])
    s.junction(60.96, 83.82)
    s.wire((60.96, 83.82), (76.20, 83.82))
    s.label("EPD_RESE", (76.20, 83.82))
    s.pwr("GND", 60.96, 99.06)
    s.wire(r12["2"], (60.96, 99.06))

    # Positive Boost Diode D4 (B5819W): EPD_SW -> EPD_VGH (+20V)
    d4 = s.place("Device:D_Schottky", "D4", "B5819W", 76.20, 60.96,
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="E-Ink +20V VGH Boost Diode")
    s.wire(sw_node, d4["2"])
    s.wire(d4["1"], (93.98, 60.96))
    s.label("EPD_VGH", (93.98, 60.96))

    # Negative Charge Pump: C23 (1uF 50V) + D5 (clamp to GND) + D6 (pump to EPD_VGL -20V)
    c23 = s.place("Device:C", "C23", "1uF_50V", 76.20, 114.30, rot=90,
                  footprint=FP_C0805, lcsc=LCSC_C1U_50V_0805, desc="E-Ink -20V charge pump flying cap")
    # rot=90: pin1 at (76.20 - 3.81, 114.30) = (72.39, 114.30)? Wait:
    # Check pin_world_pos: C pin1=(0, +3.81), rot=90 -> rx = -3.81, ry = 0 -> (cx - 3.81, cy). Pin2 -> (cx + 3.81, cy).
    s.wire_poly([sw_node, (68.58, 60.96), (68.58, 114.30), c23["1"]])
    s.junction(68.58, 60.96)
    pump_node = (86.36, 114.30)
    s.wire(c23["2"], pump_node)
    s.junction(*pump_node)

    # D5: Anode=pump_node, Cathode=GND (rot=270: pin2(A) at top (86.36, 121.92), pin1(K) at bottom (86.36, 129.54))
    d5 = s.place("Device:D_Schottky", "D5", "B5819W", 86.36, 125.73, rot=270,
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="E-Ink negative charge pump clamp diode")
    s.wire(pump_node, d5["2"])
    s.pwr("GND", 86.36, 134.62)
    s.wire(d5["1"], (86.36, 134.62))

    # D6: Cathode=pump_node, Anode=EPD_VGL (rot=180: pin1(K) left at (cx-3.81), pin2(A) right at (cx+3.81))
    d6 = s.place("Device:D_Schottky", "D6", "B5819W", 96.52, 114.30, rot=180,
                 footprint=FP_SOD123, lcsc=LCSC_B5819W, desc="E-Ink -20V VGL charge pump rectifier")
    s.wire(pump_node, d6["1"])
    s.wire(d6["2"], (109.22, 114.30))
    s.label("EPD_VGL", (109.22, 114.30))


# ---------------------------------------------------------------------------
# Sheet 4: 20x SK6812MINI-E LED Bar & Level Shifter
# ---------------------------------------------------------------------------

def build_sheet_04(s: SheetBuilder):
    s.text("04 — 20x SK6812MINI-E REVERSE-MOUNT LED BAR (+5V_SW) & 3.3V->5V LEVEL SHIFTER", 20.32, 15.24, size=2.032, bold=True)

    # Level Shifter U4 (SN74AHCT1G125DBVR)
    s.text("3.3V -> 5V Data Level Shifter", 22.86, 27.94, bold=True)
    u4 = s.place("74xGxx:74AHCT1G125", "U4", "SN74AHCT1G125DBVR", 58.42, 48.26,
                 footprint=FP_SOT23_5, lcsc=LCSC_74AHCT1G125, desc="Single 3.3V->5V TTL Buffer SOT-23-5")
    s.pwr("+5V_SW", u4["5"][0], u4["5"][1] - 2.54)
    s.wire(u4["5"], (u4["5"][0], u4["5"][1] - 2.54))
    s.pwr("GND", u4["3"][0], u4["3"][1] + 2.54)
    s.wire(u4["3"], (u4["3"][0], u4["3"][1] + 2.54))
    # ~OE (pin 1) -> GND
    s.pwr("GND", u4["1"][0] - 5.08, u4["1"][1] + 2.54)
    s.wire_poly([u4["1"], (u4["1"][0] - 5.08, u4["1"][1]), (u4["1"][0] - 5.08, u4["1"][1] + 2.54)])
    # A (pin 2) <- R22 (1k back-powering protection when +5V_SW is OFF) <- LED_DATA
    r22 = s.place("Device:R", "R22", "1k", 38.10, u4["2"][1], rot=90,
                  footprint=FP_R0402, lcsc=LCSC_R1K_0402, desc="1k series resistor prevents back-powering +5V_SW when OFF")
    s.wire(u4["2"], r22["2"])
    s.wire(r22["1"], (25.40, u4["2"][1]))
    s.glabel("LED_DATA", (25.40, u4["2"][1]), rot=180, shape="input")
    # Y (pin 4) -> R13 (22R) -> LED_DIN_1
    r13 = s.place("Device:R", "R13", "22R", 81.28, u4["4"][1], rot=90,
                  footprint=FP_R0402, lcsc=LCSC_R22_0402, desc="LED data series damping 22R")
    s.wire(u4["4"], r13["1"])
    s.wire(r13["2"], (96.52, u4["4"][1]))
    s.label("LED_DIN_1", (96.52, u4["4"][1]))

    # Level shifter bypass C24 (100nF) + LED Bar Bulk Cap C45 (22uF)
    c24 = s.place("Device:C", "C24", "100nF", 114.30, 48.26, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="SN74AHCT1G125 bypass 100nF")
    s.pwr("+5V_SW", 114.30, 38.10)
    s.wire((114.30, 38.10), c24["1"])
    s.pwr("GND", 114.30, 58.42)
    s.wire(c24["2"], (114.30, 58.42))

    c45 = s.place("Device:C", "C45", "22uF", 129.54, 48.26, footprint=FP_C0805, lcsc=LCSC_C22U_0805, desc="LED Bar +5V_SW bulk cap 22uF")
    s.pwr("+5V_SW", 129.54, 38.10)
    s.wire((129.54, 38.10), c45["1"])
    s.pwr("GND", 129.54, 58.42)
    s.wire(c45["2"], (129.54, 58.42))

    # 20x SK6812MINI-E in 2 rows of 10 (LED1..LED10, LED11..LED20) + 20x 100nF decoupling (C25..C44)
    s.text("LED1 .. LED10 (Row 1 — 90deg Rotated, 4.5mm Pitch | Pin1=VSS Pin2=DIN Pin3=VDD Pin4=DOUT)", 22.86, 73.66, bold=True)
    s.text("LED11 .. LED20 (Row 2 — 90deg Rotated, 4.5mm Pitch | Pin1=VSS Pin2=DIN Pin3=VDD Pin4=DOUT)", 22.86, 154.94, bold=True)

    cap_num = 25
    for row_idx, row_y in enumerate((99.06, 180.34)):
        prev_dout = None
        for col in range(10):
            led_num = row_idx * 10 + col + 1
            lx = 48.26 + col * 35.56
            led = s.place("Piaf:SK6812MINI-E", f"LED{led_num}", "SK6812MINI-E", lx, row_y,
                          footprint=FP_SK6812, lcsc=LCSC_SK6812, desc=f"SK6812MINI-E Reverse-Mount RGB LED #{led_num}")
            # Power + GND (Pin 3 = VDD, Pin 1 = VSS/GND)
            s.pwr("+5V_SW", led["3"][0], led["3"][1] - 5.08)
            s.wire(led["3"], (led["3"][0], led["3"][1] - 5.08))
            s.pwr("GND", led["1"][0], led["1"][1] + 5.08)
            s.wire(led["1"], (led["1"][0], led["1"][1] + 5.08))

            # Local 100nF decoupling cap per LED (C25..C44)
            cx = lx + 15.24
            c = s.place("Device:C", f"C{cap_num}", "100nF", cx, row_y + 15.24,
                        footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc=f"LED{led_num} 100nF decoupling")
            cap_num += 1
            s.pwr("+5V_SW", cx, row_y + 7.62)
            s.wire((cx, row_y + 7.62), c["1"])
            s.pwr("GND", cx, row_y + 22.86)
            s.wire(c["2"], (cx, row_y + 22.86))

            # Data daisy-chain (Pin 2 = DIN, Pin 4 = DOUT)
            if led_num == 1:
                s.wire(led["2"], (led["2"][0] - 10.16, led["2"][1]))
                s.label("LED_DIN_1", (led["2"][0] - 10.16, led["2"][1]), rot=180)
            elif led_num == 11:
                s.wire(led["2"], (led["2"][0] - 10.16, led["2"][1]))
                s.label("LED_CHAIN_10", (led["2"][0] - 10.16, led["2"][1]), rot=180)
            else:
                s.wire(prev_dout, led["2"])

            if led_num == 10:
                s.wire(led["4"], (led["4"][0] + 10.16, led["4"][1]))
                s.label("LED_CHAIN_10", (led["4"][0] + 10.16, led["4"][1]))
            elif led_num == 20:
                s.no_connect(led["4"])

            prev_dout = led["4"]


# ---------------------------------------------------------------------------
# Sheet 5: Audio (MAX98357A), SEN66, VEML7700-TT & Buttons
# ---------------------------------------------------------------------------

def build_sheet_05(s: SheetBuilder):
    s.text("05 — I2S AUDIO (MAX98357A), SEN66, VEML7700-TT AMBIENT LIGHT & BUTTONS", 20.32, 15.24, size=2.032, bold=True)

    # --- Section A: MAX98357AETE+T I2S Class-D Mono Amp ---
    s.text("I2S Class-D Audio Amplifier (Powered by +5V_SW)", 22.86, 27.94, bold=True)
    u5 = s.place("Audio:MAX98357A", "U5", "MAX98357AETE+T", 81.28, 76.20,
                 footprint=FP_MAX98357A, lcsc=LCSC_MAX98357A, desc="MAX98357AETE+T I2S Class-D Mono Amp TQFN-16")

    # Power (+5V_SW) on pins 7, 8 + decoupling C46 (10uF), C47 (100nF)
    py_top = u5["7"][1] - 5.08
    s.wire(u5["7"], (u5["7"][0], py_top))
    s.wire(u5["8"], (u5["8"][0], py_top))
    s.wire((u5["7"][0], py_top), (u5["8"][0], py_top))
    s.pwr("+5V_SW", u5["7"][0], py_top - 5.08)
    s.wire((u5["7"][0], py_top), (u5["7"][0], py_top - 5.08))
    s.junction(u5["7"][0], py_top)

    c46 = s.place("Device:C", "C46", "10uF", 104.14, 53.34, footprint=FP_C0805, lcsc=LCSC_C10U_0805, desc="MAX98357A VDD 10uF")
    c47 = s.place("Device:C", "C47", "100nF", 114.30, 53.34, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="MAX98357A VDD 100nF")
    for c, cx in ((c46, 104.14), (c47, 114.30)):
        s.pwr("+5V_SW", cx, 43.18)
        s.wire((cx, 43.18), c["1"])
        s.pwr("GND", cx, 63.50)
        s.wire(c["2"], (cx, 63.50))

    # GND pins (3, 11, 15, 17)
    gy_bot = u5["3"][1] + 5.08
    for gp in ("3", "11", "15", "17"):
        s.wire(u5[gp], (u5[gp][0], gy_bot))
    s.wire((u5["3"][0], gy_bot), (u5["17"][0], gy_bot))
    s.junction(u5["11"][0], gy_bot)
    s.junction(u5["15"][0], gy_bot)
    s.pwr("GND", u5["15"][0], gy_bot + 2.54)
    s.wire((u5["15"][0], gy_bot), (u5["15"][0], gy_bot + 2.54))

    # I2S Signals: DIN(1), BCLK(16), LRCLK(14) with 1k series damping / anti-backpower resistors (staggered X for clean labels)
    i2s_specs = [
        ("1", "I2S_DIN", "R30", 53.34, u5["1"][1] - 5.08),
        ("16", "I2S_BCLK", "R31", 45.72, u5["16"][1]),
        ("14", "I2S_LRC", "R32", 58.42, u5["14"][1]),
    ]
    for pnum, lname, rref, rx, ry in i2s_specs:
        p = u5[pnum]
        r_ser = s.place("Device:R", rref, "1k", rx, ry, rot=90,
                        footprint=FP_R0402, lcsc=LCSC_R1K_0402, desc=f"{lname} 1k series resistor (anti-backpower & EMI damping)")
        s.wire_poly([p, (p[0] - 5.08, p[1]), (p[0] - 5.08, ry), r_ser["2"]])
        s.wire(r_ser["1"], (33.02, ry))
        s.glabel(lname, (33.02, ry), rot=180, shape="input")

    # ~SD_MODE (pin 4): R14 (470k series) to 3.3V AMP_SD + internal 100k pull-down -> 0.58V (0.16..0.77V = (L+R)/2 Mono Mix; 0V = Shutdown)
    r14 = s.place("Device:R", "R14", "470k", 45.72, u5["4"][1], rot=90,
                  footprint=FP_R0402, lcsc=LCSC_R470K_0402, desc="MAX98357A SD_MODE 470k series -> 0.58V @ 3.3V GPIO = (L+R)/2 Mono Mix (uses internal 100k PD)")
    s.wire(u5["4"], r14["2"])
    s.wire(r14["1"], (33.02, u5["4"][1]))
    s.glabel("AMP_SD", (33.02, u5["4"][1]), rot=180, shape="input")

    # GAIN_SLOT (pin 2) -> 0R to VDD (+5V_SW) = +6 dB gain (per MAX98357A Table 1)
    r29 = s.place("Device:R", "R29", "0R", 48.26, u5["2"][1] + 10.16,
                  footprint=FP_R0402, lcsc=LCSC_R0_0402, desc="MAX98357A GAIN_SLOT 0R to VDD (+5V_SW) = +6 dB gain (Table 1)")
    s.wire_poly([u5["2"], (48.26, u5["2"][1]), r29["1"]])
    s.pwr("+5V_SW", 48.26, u5["2"][1] + 17.78)
    s.wire(r29["2"], (48.26, u5["2"][1] + 17.78))

    # NC pins (5, 6, 12, 13)
    for nc in ("5", "6", "12", "13"):
        s.no_connect(u5[nc])

    # Speaker Connector J7 (JST-GH 2p, 8 ohm 1W)
    j7 = s.place("Connector_Generic:Conn_01x02", "J7", "SPEAKER_8R_1W", 124.46, 72.39, rot=180,
                 footprint=FP_JST_GH2, lcsc=LCSC_JST_GH2, desc="JST-GH 2p to 8 ohm 1W Flat Speaker")
    # rot=180: pin1 at (124.46-7.62, 72.39+1.27), pin2 at (124.46-7.62, 72.39-1.27)
    s.wire(u5["9"], j7["2"])
    s.wire(u5["10"], j7["1"])

    # --- Section B: I2C Bus Pull-ups (4.7k x2) ---
    s.text("I2C0 Bus Pull-ups (GPIO8/9)", 165.10, 27.94, bold=True)
    r16 = s.place("Device:R", "R16", "4.7k", 177.80, 45.72, footprint=FP_R0402, lcsc=LCSC_R4K7_0402, desc="I2C_SDA pull-up 4.7k")
    r17 = s.place("Device:R", "R17", "4.7k", 193.04, 45.72, footprint=FP_R0402, lcsc=LCSC_R4K7_0402, desc="I2C_SCL pull-up 4.7k")
    s.pwr("+3.3V", 177.80, 38.10)
    s.wire((177.80, 38.10), r16["1"])
    s.wire(r16["2"], (177.80, 53.34))
    s.glabel("I2C_SDA", (177.80, 53.34), rot=0, shape="bidirectional")
    s.pwr("+3.3V", 193.04, 38.10)
    s.wire((193.04, 38.10), r17["1"])
    s.wire(r17["2"], (193.04, 53.34))
    s.glabel("I2C_SCL", (193.04, 53.34), rot=0, shape="output")

    # --- Section C: Sensirion SEN66 Connector (J8, JST-GH 6p, I2C-only) ---
    s.text("Sensirion SEN66 Air Quality Sensor (I2C 0x6B, Pin5=GND, Pin6=VDD)", 165.10, 73.66, bold=True)
    j8 = s.place("Connector_Generic:Conn_01x06", "J8", "SEN66_JST-GH6", 177.80, 96.52,
                 footprint=FP_JST_GH6, lcsc=LCSC_JST_GH6, desc="JST-GH 6p to Sensirion SEN66 I2C-only (Pin1=VDD, Pin2=GND, Pin3=SDA, Pin4=SCL, Pin5=GND, Pin6=VDD)")
    # SEN66 I2C-only: Pin1=VDD(+3.3V), Pin2=GND, Pin3=SDA, Pin4=SCL, Pin5=GND, Pin6=VDD(+3.3V)
    s.pwr("+3.3V", j8["1"][0] + 5.08, j8["1"][1] - 5.08)
    s.wire_poly([j8["1"], (j8["1"][0] + 5.08, j8["1"][1]), (j8["1"][0] + 5.08, j8["1"][1] - 5.08)])
    s.pwr("GND", j8["2"][0] + 10.16, j8["2"][1] + 2.54)
    s.wire_poly([j8["2"], (j8["2"][0] + 10.16, j8["2"][1]), (j8["2"][0] + 10.16, j8["2"][1] + 2.54)])
    s.wire(j8["3"], (j8["3"][0] + 17.78, j8["3"][1]))
    s.glabel("I2C_SDA", (j8["3"][0] + 17.78, j8["3"][1]), rot=0, shape="bidirectional")
    s.wire(j8["4"], (j8["4"][0] + 17.78, j8["4"][1]))
    s.glabel("I2C_SCL", (j8["4"][0] + 17.78, j8["4"][1]), rot=0, shape="input")
    s.pwr("GND", j8["5"][0] + 5.08, j8["5"][1] + 2.54)
    s.wire_poly([j8["5"], (j8["5"][0] + 5.08, j8["5"][1]), (j8["5"][0] + 5.08, j8["5"][1] + 2.54)])
    s.pwr("+3.3V", j8["6"][0] + 12.70, j8["6"][1] + 5.08)
    s.wire_poly([j8["6"], (j8["6"][0] + 12.70, j8["6"][1]), (j8["6"][0] + 12.70, j8["6"][1] + 5.08)])

    # SEN66 Local Decoupling (handles 350mA fan + CO2 peak spikes)
    c48 = s.place("Device:C", "C48", "10uF", 226.06, 96.52, footprint=FP_C0805, lcsc=LCSC_C10U_0805, desc="SEN66 bulk 10uF")
    c49 = s.place("Device:C", "C49", "100nF", 236.22, 96.52, footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc="SEN66 bypass 100nF")
    for c, cx in ((c48, 226.06), (c49, 236.22)):
        s.pwr("+3.3V", cx, 86.36)
        s.wire((cx, 86.36), c["1"])
        s.pwr("GND", cx, 106.68)
        s.wire(c["2"], (cx, 106.68))

    # --- Section D: External VEML7700-TT ALS Daughterboard Connector (J10, JST-SH 4p, I2C 0x10) ---
    s.text("External VEML7700-TT ALS Daughterboard (JST-SH 4p, Midframe 14x12mm PCB)", 261.62, 73.66, bold=True)
    j10 = s.place("Connector_Generic:Conn_01x04", "J10", "ALS_JST-SH4", 279.40, 96.52,
                  footprint=FP_JST_SH4, lcsc=LCSC_JST_SH4, desc="JST-SH 4p to Midframe VEML7700-TT ALS Daughterboard (GND, 3V3, SDA, SCL)")
    s.pwr("GND", j10["1"][0] + 5.08, j10["1"][1] + 2.54)
    s.wire_poly([j10["1"], (j10["1"][0] + 5.08, j10["1"][1]), (j10["1"][0] + 5.08, j10["1"][1] + 2.54)])
    s.pwr("+3.3V", j10["2"][0] + 10.16, j10["2"][1] - 2.54)
    s.wire_poly([j10["2"], (j10["2"][0] + 10.16, j10["2"][1]), (j10["2"][0] + 10.16, j10["2"][1] - 2.54)])
    s.wire(j10["3"], (j10["3"][0] + 12.70, j10["3"][1]))
    s.glabel("I2C_SDA", (j10["3"][0] + 12.70, j10["3"][1]), rot=0, shape="bidirectional")
    s.wire(j10["4"], (j10["4"][0] + 12.70, j10["4"][1]))
    s.glabel("I2C_SCL", (j10["4"][0] + 12.70, j10["4"][1]), rot=0, shape="input")

    # --- Section E: Buttons Daughterboard Connector (J9, JST-SH 4p + 100R Contact/ESD Limit + RC Debounce) ---
    s.text("Buttons Daughterboard (JST-SH 4p: 1=GND 2=VIEW 3=LIGHT 4=ACTION | 100R Contact Limit + 100nF)", 22.86, 134.62, bold=True)
    j9 = s.place("Connector_Generic:Conn_01x04", "J9", "BTNS_JST-SH4", 35.56, 157.48,
                 footprint=FP_JST_SH4, lcsc=LCSC_JST_SH4, desc="JST-SH 4p to Buttons Daughterboard (1=GND, 2=VIEW, 3=LIGHT, 4=ACTION)")
    # Pin1 = GND
    s.pwr("GND", j9["1"][0] + 5.08, j9["1"][1] - 2.54)
    s.wire_poly([j9["1"], (j9["1"][0] + 5.08, j9["1"][1]), (j9["1"][0] + 5.08, j9["1"][1] - 2.54)])

    # Pin2 = BTN_VIEW (R34 100R + R18 10k + C51 100nF), Pin3 = BTN_LIGHT (R35 100R + R19 10k + C52 100nF), Pin4 = BTN_ACTION (R36 100R + R23 10k + C53 100nF)
    btn_specs = [
        ("2", "BTN_VIEW", "R34", "R18", "C51", 86.36, 152.40),
        ("3", "BTN_LIGHT", "R35", "R19", "C52", 124.46, 165.10),
        ("4", "BTN_ACTION", "R36", "R23", "C53", 162.56, 177.80),
    ]
    for pnum, lname, rser_ref, rref, cref, cx, bus_y in btn_specs:
        # Route straight down first at staggered X before going right to avoid crossing other nets
        turn_x = j9[pnum][0] + 10.16 + (int(pnum) - 2) * 5.08
        r_ser = s.place("Device:R", rser_ref, "100R", cx - 17.78, bus_y, rot=90,
                        footprint=FP_R0402, lcsc=LCSC_R100_0402, desc=f"{lname} 100R series contact-discharge & ESD limiter (33mA max)")
        s.wire_poly([j9[pnum], (turn_x, j9[pnum][1]), (turn_x, bus_y), r_ser["1"]])
        s.wire(r_ser["2"], (cx + 15.24, bus_y))
        s.glabel(lname, (cx + 15.24, bus_y), rot=0, shape="output")
        if rref:
            r = s.place("Device:R", rref, "10k", cx - 5.08, bus_y - 10.16,
                        footprint=FP_R0402, lcsc=LCSC_R10K_0402, desc=f"{lname} pull-up 10k")
            s.pwr("+3.3V", cx - 5.08, bus_y - 17.78)
            s.wire((cx - 5.08, bus_y - 17.78), r["1"])
            s.wire(r["2"], (cx - 5.08, bus_y))
            s.junction(cx - 5.08, bus_y)
        c = s.place("Device:C", cref, "100nF", cx + 5.08, bus_y + 10.16,
                    footprint=FP_C0402, lcsc=LCSC_C100N_0402, desc=f"{lname} hardware debounce 100nF")
        s.wire((cx + 5.08, bus_y), c["1"])
        s.junction(cx + 5.08, bus_y)
        s.pwr("GND", cx + 5.08, bus_y + 17.78)
        s.wire(c["2"], (cx + 5.08, bus_y + 17.78))


# ---------------------------------------------------------------------------
# Root Sheet & Project File
# ---------------------------------------------------------------------------

def build_root_sheet(s: SheetBuilder, sheets_meta: List[Tuple[str, str, str, int]]):
    s.text("PIAF MOTHERBOARD — V11 HARDWARE ARCHITECTURE (100% JLCPCB / LCSC, ZERO DNP)", 20.32, 17.78, size=2.286, bold=True)
    s.text(
        "Board: 104.5 x 67.6 mm (Top-Left 5.5x7.8mm Notch) 4-Layer FR4 (1.6mm JLC04161H-7628) | MCU: ESP32-S3-WROOM-1U-N8R2\n"
        "Power: Symmetric USB-C JST-GH 6p (2.0A PTC) + 2.5F Supercap + 2.7k/3.3k VBUS_SENSE + TI TPS63001 + AO3401A +5V_SW\n"
        "E-Ink: SSD1677 47uH/AO3422(55V)/2.2R | LEDs: 20x SK6812MINI-E | Audio: MAX98357A (+6dB, (L+R)/2 Mono) | SEN66 + ALS",
        20.32, 24.13, size=1.143, bold=False
    )

    positions = [
        (25.40, 48.26, 101.60, 33.02),
        (147.32, 48.26, 101.60, 33.02),
        (25.40, 96.52, 101.60, 33.02),
        (147.32, 96.52, 101.60, 33.02),
        (25.40, 144.78, 101.60, 33.02),
    ]
    for (name, fname, cuid, page), (x, y, w, h) in zip(sheets_meta, positions):
        s.sheet_box(name, fname, cuid, x, y, w, h, page)


def write_kicad_pro(path: Path):
    pro = {
        "board": {
            "3dviewports": [],
            "design_settings": {
                "rules": {
                    "min_clearance": 0.15,
                    "min_copper_edge_clearance": 0.30,
                    "min_hole_clearance": 0.25,
                    "min_hole_to_hole": 0.25,
                    "min_silk_clearance": 0.15,
                    "min_through_hole_diameter": 0.20,
                    "min_track_width": 0.15,
                    "min_via_annular_width": 0.10,
                    "min_via_diameter": 0.45,
                    "solder_mask_min_width": 0.10,
                }
            },
        },
        "boards": [],
        "cvpcb": {"equivalence_files": []},
        "erc": {
            "erc_exclusions": [],
            "meta": {"version": 0},
            "pin_map": [
                [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 2, 0, 1, 0, 0, 1, 0, 2, 2, 1, 2],
                [0, 0, 0, 0, 0, 0, 1, 0, 1, 0, 1, 2],
                [0, 1, 0, 0, 0, 0, 1, 1, 2, 1, 1, 2],
                [0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2],
                [1, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 2],
                [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 2],
                [0, 2, 1, 2, 0, 0, 1, 0, 2, 2, 2, 2],
                [0, 2, 0, 1, 0, 0, 1, 0, 2, 0, 1, 2],
                [0, 1, 1, 1, 0, 0, 1, 0, 2, 1, 1, 2],
                [2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2],
            ],
            "rule_severities": {
                "bus_definition_conflict": "error",
                "bus_entry_needed": "error",
                "bus_to_bus_conflict": "error",
                "bus_to_net_conflict": "error",
                "conflicting_netclass": "error",
                "different_unit_footprint": "error",
                "different_unit_net": "error",
                "duplicate_reference": "error",
                "duplicate_sheet_names": "error",
                "endpoint_off_grid": "warning",
                "extra_units": "error",
                "footprint_link_issues": "error",
                "global_label_dangling": "warning",
                "hier_label_mismatch": "error",
                "label_dangling": "error",
                "lib_symbol_issues": "ignore",
                "lib_symbol_mismatch": "ignore",
                "missing_bidi_pin": "warning",
                "missing_input_pin": "warning",
                "missing_power_pin": "error",
                "missing_unit": "warning",
                "multiple_net_names": "warning",
                "net_not_bus_member": "error",
                "no_connect_connected": "warning",
                "no_connect_dangling": "warning",
                "pin_not_connected": "error",
                "pin_not_driven": "error",
                "pin_to_pin": "warning",
                "power_pin_not_driven": "error",
                "similar_labels": "warning",
                "simulation_model_issue": "ignore",
                "single_global_label": "warning",
                "unannotated": "error",
                "unit_value_mismatch": "error",
                "unresolved_variable": "error",
                "wire_dangling": "error",
            },
        },
        "libraries": {"pinned_footprint_libs": [], "pinned_symbol_libs": []},
        "meta": {"filename": f"{PROJECT_NAME}.kicad_pro", "version": 3},
        "net_settings": {"classes": [{"name": "Default"}]},
        "pcbnew": {"last_paths": {}, "page_layout_descr_file": ""},
        "schematic": {
            "legacy_lib_dir": "",
            "legacy_lib_list": [],
            "meta": {"version": 1},
            "ngspice": {},
            "page_layout_descr_file": "",
            "plot_directory": "",
            "spice_current_sheet_as_root": False,
        },
        "sheets": [],
        "text_variables": {},
    }
    path.write_text(json.dumps(pro, indent=2) + "\n", encoding="utf-8")


def write_jlcpcb_bom(items: List[BomItem], path: Path):
    grouped: Dict[Tuple[str, str], List[BomItem]] = defaultdict(list)
    for it in items:
        grouped[(it.lcsc, it.footprint)].append(it)

    def ref_sort_key(r: str):
        prefix = "".join(ch for ch in r if ch.isalpha())
        num = "".join(ch for ch in r if ch.isdigit())
        return (prefix, int(num) if num else 0, r)

    rows = []
    for (lcsc, fp), group_items in sorted(
        grouped.items(),
        key=lambda kv: ref_sort_key(min((x.ref for x in kv[1]), key=ref_sort_key)),
    ):
        refs_sorted = sorted((x.ref for x in group_items), key=ref_sort_key)
        uniq_vals = list(dict.fromkeys(x.value for x in group_items))
        val = " / ".join(uniq_vals)
        rows.append((val, ",".join(refs_sorted), fp, lcsc, len(refs_sorted)))

    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for val, des, fp, lcsc, _cnt in rows:
            w.writerow([val, des, fp, lcsc])

    return rows


def _make_kicad_mod(name: str, descr: str, body_w: float, body_h: float, pads_sexp: str, attr: str = "smd") -> str:
    hw, hh = body_w / 2.0, body_h / 2.0
    cw, ch = hw + 0.25, hh + 0.25
    return (
        f'(footprint "{name}"\n'
        f'\t(version 20241229)\n'
        f'\t(generator "piaf_gen")\n'
        f'\t(generator_version "10.0")\n'
        f'\t(layer "F.Cu")\n'
        f'\t(descr "{esc(descr)}")\n'
        f'\t(attr {attr})\n'
        f'\t(property "Reference" "REF**" (at 0 {fmt(-(ch + 1.0))} 0) (layer "F.SilkS") (uuid "{det_uuid(f"fp:{name}:ref")}") (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t(property "Value" "{name}" (at 0 {fmt(ch + 1.0)} 0) (layer "F.Fab") (uuid "{det_uuid(f"fp:{name}:val")}") (effects (font (size 1 1) (thickness 0.15))))\n'
        f'\t(fp_rect (start {fmt(-hw)} {fmt(-hh)}) (end {fmt(hw)} {fmt(hh)}) (stroke (width 0.1) (type solid)) (fill none) (layer "F.Fab") (uuid "{det_uuid(f"fp:{name}:fab")}"))\n'
        f'\t(fp_rect (start {fmt(-cw)} {fmt(-ch)}) (end {fmt(cw)} {fmt(ch)}) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd") (uuid "{det_uuid(f"fp:{name}:crtyd")}"))\n'
        f'{pads_sexp}\n'
        f')\n'
    )


def write_custom_footprints(proj_dir: Path):
    pretty_dir = proj_dir / "libs" / "Piaf_Custom.pretty"
    pretty_dir.mkdir(parents=True, exist_ok=True)

    # 1. Jushuo AFC01-S24FCA-00 (C262669): 24-pin 0.5mm pitch bottom-contact FPC
    fpc_pads = []
    for i in range(24):
        px = round(-5.75 + i * 0.50, 4)
        fpc_pads.append(
            f'\t(pad "{i+1}" smd rect (at {fmt(px)} -1.65) (size 0.30 1.30) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "{det_uuid(f"fpc:p{i+1}")}"))'
        )
    for mp_idx, mx in enumerate((-7.35, 7.35), 1):
        fpc_pads.append(
            f'\t(pad "MP" smd rect (at {fmt(mx)} 1.35) (size 1.80 2.20) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "{det_uuid(f"fpc:mp{mp_idx}")}"))'
        )
    (pretty_dir / "Jushuo_AFC01-S24FCA-00_1x24-1MP_P0.5mm_Horizontal.kicad_mod").write_text(
        _make_kicad_mod(
            "Jushuo_AFC01-S24FCA-00_1x24-1MP_P0.5mm_Horizontal",
            "Jushuo AFC01-S24FCA-00 24p 0.5mm Bottom-Contact FPC (LCSC C262669)",
            16.5, 5.4, "\n".join(fpc_pads),
        ),
        encoding="utf-8",
    )

    # 2. Sunlord MWSA0503S-100MT (C408412): 5.4 x 5.2 mm shielded power inductor
    ind_pads = "\n".join([
        f'\t(pad "1" smd roundrect (at -2.00 0) (size 1.50 2.50) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("mwsa:p1")}"))',
        f'\t(pad "2" smd roundrect (at 2.00 0) (size 1.50 2.50) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("mwsa:p2")}"))',
    ])
    (pretty_dir / "L_MWSA0503S_5.4x5.2mm.kicad_mod").write_text(
        _make_kicad_mod(
            "L_MWSA0503S_5.4x5.2mm",
            "Sunlord MWSA0503S-100MT 10uH 3.5A Molded Power Inductor 5.4x5.2mm (LCSC C408412)",
            5.4, 5.2, ind_pads,
        ),
        encoding="utf-8",
    )

    # 4. XKB TS-1187A-B-A-B (C318884): 5.1 x 5.1 mm 4-pad SMD tactile switch (pairs 1-1 & 2-2)
    sw_pads = "\n".join([
        f'\t(pad "1" smd roundrect (at -2.60 -1.85) (size 1.15 0.90) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("sw:p1a")}"))',
        f'\t(pad "1" smd roundrect (at 2.60 -1.85) (size 1.15 0.90) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("sw:p1b")}"))',
        f'\t(pad "2" smd roundrect (at -2.60 1.85) (size 1.15 0.90) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("sw:p2a")}"))',
        f'\t(pad "2" smd roundrect (at 2.60 1.85) (size 1.15 0.90) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.15) (uuid "{det_uuid("sw:p2b")}"))',
    ])
    (pretty_dir / "SW_SMD_TS-1187A_5.1x5.1mm.kicad_mod").write_text(
        _make_kicad_mod(
            "SW_SMD_TS-1187A_5.1x5.1mm",
            "XKB TS-1187A-B-A-B 5.1x5.1mm SMD Tactile Switch (LCSC C318884)",
            5.1, 5.1, sw_pads,
        ),
        encoding="utf-8",
    )

    # 5. SMD Test Pad Strips (1x4 and 1x6 @ 2.54mm pitch — bare copper SMD pads, zero DNP BOM)
    for n_pads, tp_name in ((4, "TestPad_1x04_P2.54mm_SMD"), (6, "TestPad_1x06_P2.54mm_SMD")):
        tp_pads = []
        x0 = -((n_pads - 1) / 2.0) * 2.54
        for i in range(n_pads):
            px = round(x0 + i * 2.54, 4)
            tp_pads.append(
                f'\t(pad "{i+1}" smd roundrect (at {fmt(px)} 0) (size 1.50 2.00) (layers "F.Cu" "F.Mask") (roundrect_rratio 0.25) (uuid "{det_uuid(f"tp{n_pads}:p{i+1}")}"))'
            )
        (pretty_dir / f"{tp_name}.kicad_mod").write_text(
            _make_kicad_mod(
                tp_name,
                f"1x{n_pads} 2.54mm Pitch SMD Test Pad Strip (No Component / Zero DNP)",
                n_pads * 2.54, 2.40, "\n".join(tp_pads),
                attr="board_only exclude_from_pos_files exclude_from_bom",
            ),
            encoding="utf-8",
        )

    # Project fp-lib-table
    (proj_dir / "fp-lib-table").write_text(
        '(fp_lib_table\n'
        '  (version 7)\n'
        '  (lib (name "Piaf_Custom")(type "KiCad")(uri "${KIPRJMOD}/libs/Piaf_Custom.pretty")(options "")(descr "Piaf custom LCSC datasheet footprints"))\n'
        ')\n',
        encoding="utf-8",
    )


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_custom_footprints(OUT_DIR)
    libs = build_symbol_library()

    root_uuid = det_uuid("sheet:root")
    sheets_spec = [
        ("01_Power_Supercap", "01_power_supercap.kicad_sch", det_uuid("sheet:01"), 2, "Piaf — 01 Power, Supercap & 3.3V Buck-Boost", build_sheet_01, "A3"),
        ("02_MCU_ESP32S3", "02_mcu_esp32s3.kicad_sch", det_uuid("sheet:02"), 3, "Piaf — 02 ESP32-S3-WROOM-1, USB & Expansion", build_sheet_02, "A3"),
        ("03_EInk_SSD1677", "03_eink_ssd1677.kicad_sch", det_uuid("sheet:03"), 4, "Piaf — 03 E-Ink GDEY0426T82 ±20V Boost & FPC", build_sheet_03, "A3"),
        ("04_LEDs_SK6812", "04_leds_sk6812.kicad_sch", det_uuid("sheet:04"), 5, "Piaf — 04 20x SK6812MINI-E LED Bar & Level Shifter", build_sheet_04, "A3"),
        ("05_Audio_Sensors_Btns", "05_audio_sensors_btns.kicad_sch", det_uuid("sheet:05"), 6, "Piaf — 05 I2S Audio, SEN66, VEML7700 & Buttons", build_sheet_05, "A3"),
    ]

    # Root sheet
    root = SheetBuilder(
        filename=f"{PROJECT_NAME}.kicad_sch",
        title="Piaf Motherboard — Root Architecture",
        sheet_uuid=root_uuid,
        root_uuid=root_uuid,
        page_num=1,
        libs=libs,
        paper="A4",
        is_root=True,
    )
    build_root_sheet(root, [(nm, fn, uid, pg) for nm, fn, uid, pg, _, _, _ in sheets_spec])
    (OUT_DIR / f"{PROJECT_NAME}.kicad_sch").write_text(root.render(), encoding="utf-8")

    # Child sheets
    all_bom: List[BomItem] = []
    for _nm, fname, suid, page, title, builder_fn, paper in sheets_spec:
        sb = SheetBuilder(
            filename=fname,
            title=title,
            sheet_uuid=suid,
            root_uuid=root_uuid,
            page_num=page,
            libs=libs,
            paper=paper,
            is_root=False,
        )
        builder_fn(sb)
        (OUT_DIR / fname).write_text(sb.render(), encoding="utf-8")
        all_bom.extend(sb.bom)

    # Project file
    write_kicad_pro(OUT_DIR / f"{PROJECT_NAME}.kicad_pro")

    # JLCPCB BOM CSV
    rows = write_jlcpcb_bom(all_bom, BOM_CSV_PATH)
    total_parts = sum(r[4] for r in rows)
    print(f"Generated KiCad 10 project in {OUT_DIR}")
    print(f"Total components: {total_parts} across {len(rows)} unique BOM lines -> {BOM_CSV_PATH}")


if __name__ == "__main__":
    main()
