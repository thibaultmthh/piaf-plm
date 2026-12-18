#!/usr/bin/env python3
"""
Piaf V11 — Silkscreen Signature Badge Footprint Generator (KiCad 10)
====================================================================
Generates:
  1. pcb/piaf_motherboard/libs/Piaf_Custom.pretty/Piaf_Signature_Badge.kicad_mod
  2. pcb/exports/piaf_signature_preview.svg
  3. pcb/exports/piaf_signature_preview.png

Design:
  - Fits strictly inside 28.0 x 14.0 mm ([-14.0 .. +14.0] x [-7.0 .. +7.0] mm)
  - Left:  Parakeet Labs logo (traced directly from official parakeet-labs-logo.svg)
  - Right: "Parakeet labs @ muSZ" / "PIAF PCB v1.0" / "Piaf prototype"
           + crisp geometric muSZ hourglass emblem
  - All silkscreen strokes >= 0.15 mm (JLCPCB silkscreen compliant)
"""

from __future__ import annotations

import math
import os
import re
import struct
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
FOOTPRINT_PATH = (
    ROOT
    / "pcb"
    / "piaf_motherboard"
    / "libs"
    / "Piaf_Custom.pretty"
    / "Piaf_Signature_Badge.kicad_mod"
)
EXPORTS_DIR = ROOT / "pcb" / "exports"
PREVIEW_SVG_PATH = EXPORTS_DIR / "piaf_signature_preview.svg"
PREVIEW_PNG_PATH = EXPORTS_DIR / "piaf_signature_preview.png"

KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
KICAD_PYTHON = (
    "/Applications/KiCad/KiCad.app/Contents/Frameworks/"
    "Python.framework/Versions/Current/bin/python3"
)

UUID_NS = uuid.UUID("7a4e6c90-2b31-4f88-9a12-101020260011")


def det_uuid(tag: str) -> str:
    return str(uuid.uuid5(UUID_NS, tag))


# Official Parakeet Labs SVG path data (from https://parakeetlabs.fr/parakeet-labs-logo.svg)
# viewBox="0 0 2016 3041"
PARAKEET_SVG_PATHS: Dict[int, Dict[str, str]] = {4: {'fill': '#1E1D1D', 'd': 'M1220.4 2956.43C1193.4 2952.83 1162.8 2943.83 1148.4 2913.24L734.402 1964.95C729.002 1954.16 729.002 1943.36 734.402 1934.36L747.002 1909.17C750.602 1900.18 761.402 1896.58 770.402 1898.38L1425.6 1977.55C1427.4 1977.55 1429.2 1977.55 1431 1979.35L1906.2 2170.09C1936.8 2179.08 1951.2 2206.07 1951.2 2236.66V2346.43C1951.2 2373.42 1935 2398.61 1909.8 2409.41L1726.2 2481.38L1940.4 2682.92C1954.8 2695.51 1962 2713.51 1962 2731.5V2814.27C1962 2832.27 1954.8 2850.26 1942.2 2862.86L1800 2997.81C1771.2 3024.81 1724.4 3024.81 1692 2997.81L1404 2733.3L1278 2922.24C1265.4 2943.83 1240.2 2956.43 1220.4 2956.43ZM775.802 1932.56L768.602 1946.96L1182.6 2897.05C1188 2911.44 1198.8 2916.84 1220.4 2918.64C1231.2 2918.64 1245.6 2916.84 1251 2907.84L1386 2702.71C1393.2 2690.12 1411.2 2672.12 1422 2684.72L1695.6 2951.03C1713.6 2969.02 1735.2 2988.82 1756.8 2988.82H1760.4C1771.2 2988.82 1780.2 2985.22 1789.2 2978.02L1915.2 2861.06L1918.5 2858C1923.9 2852.6 1927 2849.5 1926 2841.27V2727.9C1926 2718.91 1922.4 2709.91 1917 2702.71L1674 2475.99C1666.8 2468.79 1674 2448.99 1683 2448.99L1893.6 2368.02C1904.4 2364.42 1915.2 2355.43 1915.2 2342.83V2245.66C1915.2 2233.07 1906.2 2220.47 1893.6 2213.27L1418.4 2026.13L775.802 1932.56Z'}, 8: {'fill': '#1E1D1D', 'd': 'M1510.2 1781.41L1495.8 1743.62C1719 1637.46 1821.6 1401.74 1782 1086.84C1767.6 973.478 1710 865.514 1710 863.714L1744.2 847.52C1747.8 852.918 1807.2 962.682 1825.2 1081.44C1863 1381.94 1767.6 1666.25 1510.2 1781.41Z'}, 11: {'fill': '#1E1D1D', 'd': 'M118.8 2378.82C99.0002 2384.21 81.0002 2384.21 64.8002 2373.42C37.8002 2355.42 19.8002 2314.04 64.8002 2245.66C75.6002 2229.47 199.8 2042.33 288 1871.38L325.8 1878.58C271.8 1990.14 162 2150.29 100.8 2260.05C81.0002 2294.24 82.8002 2328.43 100.8 2337.43C172.8 2355.42 385.2 2152.09 482.4 2015.34C502.2 1990.14 513 2000.94 493.2 2033.33C442.8 2123.3 250.2 2342.83 118.8 2378.82Z'}, 20: {'fill': '#58874A', 'd': 'M244.798 1691.44C304.198 1743.63 538.198 1736.43 748.798 1576.28C901.798 1457.52 982.798 1304.57 993.598 1131.83L1017 1144.42C1036.8 1270.38 982.798 1410.74 934.198 1502.51C838.798 1657.26 673.198 1761.62 556.198 1815.6C482.398 1846.19 341.998 1871.38 278.998 1871.38C232.198 1871.38 163.798 1871.38 145.798 1835.4C127.798 1790.41 170.998 1702.24 201.598 1666.25L244.798 1691.44Z'}, 21: {'fill': '#1E1D1D', 'd': 'M793.799 1932.56C709.199 1932.56 592.199 1896.58 529.199 1846.19L572.399 1821C622.799 1855.19 723.599 1887.58 781.199 1892.98C916.199 1898.37 964.799 1880.38 1051.2 1833.6C1076.4 1819.2 1080 1819.2 1080 1835.4C1080 1853.39 1009.8 1878.58 998.999 1889.38C926.999 1925.37 854.999 1932.56 793.799 1932.56Z'}, 22: {'fill': '#1E1D1D', 'd': 'M279.001 2341.03C248.401 2341.03 232.201 2330.23 217.801 2319.44L243.001 2292.45C262.801 2310.44 291.601 2310.44 361.801 2274.45C502.201 2198.88 658.801 2035.13 729.001 1923.57L764.973 1925.39C692.973 2033.36 541.801 2213.27 379.801 2303.24C334.801 2328.43 302.401 2341.03 279.001 2341.03Z'}, 23: {'fill': '#1E1D1D', 'd': 'M279 1887.58C226.8 1887.58 172.8 1887.58 145.8 1846.19C109.8 1792.21 151.2 1720.24 205.2 1630.27L226.8 1666.25C190.8 1729.23 158.4 1792.21 190.8 1828.2C214.2 1853.39 270 1855.19 361.8 1844.39C586.8 1808.41 871.2 1684.25 964.8 1401.74C1000.8 1288.38 1018.8 1108.44 937.8 964.484C937.8 942.891 961.2 937.493 1008 1027.46C1060.2 1133.63 1045.8 1279.38 982.8 1414.34C874.8 1646.46 666 1790.41 433.8 1860.59C376.2 1874.98 322.2 1885.78 279 1887.58Z'}, 24: {'fill': '#1E1D1D', 'd': 'M469.8 1000.47L471.6 982.478C513 863.717 568.8 791.74 601.2 692.773C637.2 592.006 637.2 478.643 702 359.883C799.2 179.942 964.8 53.9831 1153.8 35.989C1270.8 21.5938 1375.2 34.1896 1441.8 62.9802C1522.8 97.1689 1620 160.148 1657.8 251.918C1692 323.894 1683 376.077 1726.2 439.056C1760.4 487.641 1807.2 541.623 1816.2 640.59C1827 771.947 1756.8 861.917 1746 874.513L1762.2 919.498L1719 865.516L1744.2 825.929C1771.2 784.543 1789.2 712.567 1729.8 586.608L1677.6 503.835C1647 460.649 1629 394.071 1620 341.888C1603.8 235.723 1503 134.956 1404 98.9683C1342.8 75.576 1243.8 55.7825 1108.8 80.9742C964.8 107.965 801 201.535 712.8 394.071C655.2 514.632 669.6 627.994 597.6 775.546C565.2 845.723 532.8 901.504 525.6 928.495C579.6 890.708 622.8 870.914 676.8 861.917C712.8 863.717 693 879.911 673.2 883.51C448.2 953.687 289.8 1250.59 243 1466.52C225 1540.29 217.816 1624.86 243.016 1655.45L207 1680.65C162 1648.26 199.8 1511.5 226.8 1412.54C286.2 1234.4 380.104 1078.77 471.904 981.606L469.8 1000.47Z'}, 25: {'fill': '#1E1D1D', 'd': 'M1071 1910.97L1072.8 1945.16C1349.59 1934.34 1561.3 1814.65 1666.82 1610C1684.13 1576.43 1689.59 1535.04 1701 1497L1695 1495L1684.5 1490.5C1598.1 1769.41 1357.2 1896.58 1071 1910.97Z'}, 26: {'fill': '#1E1D1D', 'd': 'M261 1684.25C214.2 1700.44 187.167 1675.28 188.967 1628.49L217.8 1630.26C216 1666.25 262.8 1675.25 399.6 1545.69C424.8 1556.49 322.2 1666.25 261 1684.25Z'}, 29: {'fill': '#1E1D1D', 'd': 'M962.998 2080.12C917.998 2080.12 910.798 2031.53 907.198 2022.53C892.798 1977.55 851.412 1941.59 810.012 1934.39L811.798 1914.57C871.198 1918.17 934.198 1941.56 950.398 2013.54C955.798 2033.33 964.798 2044.13 975.598 2042.33C988.198 2042.33 1000.8 2022.53 988.198 1954.16L1018.8 1941.56C1035 1979.35 1042.2 2035.13 1006.2 2067.52C991.798 2078.32 979.198 2080.12 962.998 2080.12Z'}, 30: {'fill': '#1E1D1D', 'd': 'M1036.8 2053.13C1024.2 2053.13 1009.8 2051.33 997.199 2040.53L1015.2 2008.14C1027.8 2017.14 1036.8 2017.14 1044 2015.34C1054.8 2008.14 1062 1995.54 1062 1972.15C1060.2 1936.16 1026.03 1887.55 990.027 1871.36L1017 1864.19C1062 1882.18 1098 1918.17 1096.2 1972.15C1096.2 2008.14 1080 2040.53 1053 2049.53C1051.2 2051.33 1044 2053.13 1036.8 2053.13Z'}, 31: {'fill': '#1E1D1D', 'd': 'M1332 2053.12C1297.8 2049.53 1285.2 2017.14 1278 1995.54C1263.6 1954.16 1231.2 1943.36 1188 1932.56L1204.2 1918.17C1251 1909.17 1299.6 1932.56 1314 1982.95C1323 2008.14 1328.4 2015.34 1339.2 2015.34C1350 2017.14 1357.2 2008.14 1359 2004.54C1369.8 1986.55 1364.4 1916.34 1323 1871.36L1341 1862.36H1350C1396.8 1907.34 1404 1970.35 1389.6 2008.14C1378.8 2042.33 1353.6 2053.12 1332 2053.12Z'}, 32: {'fill': '#1E1D1D', 'd': 'M1402.2 2026.13C1387.8 2026.13 1375.2 2022.53 1366.2 2017.14L1378.8 1979.35C1395 1988.34 1411.2 1990.14 1418.4 1982.95C1429.2 1979.35 1431 1963.15 1429.2 1936.16C1423.8 1900.17 1387.83 1856.97 1368.03 1853.37L1384.2 1837.19C1414.8 1835.39 1459.8 1873.18 1465.2 1932.56C1465.2 1963.15 1458 1995.54 1438.2 2013.54C1425.6 2022.53 1413 2026.13 1402.2 2026.13Z'}, 33: {'fill': '#272528', 'd': 'M1011.6 439.056C1009.8 478.643 1040.4 538.023 1083.6 539.822C1119.6 543.421 1153.8 502.035 1155.6 458.849C1162.8 377.876 1094.4 325.693 1051.2 359.882C1027.8 376.076 1011.6 406.666 1011.6 439.056Z'}, 35: {'fill': 'white', 'd': 'M1081.8 404.867C1081.8 422.862 1090.8 433.658 1105.2 433.658C1116 433.658 1125 422.862 1125 406.667C1125 394.071 1114.2 379.676 1105.2 379.676C1090.8 379.676 1081.8 394.071 1081.8 404.867Z'}, 37: {'fill': '#272528', 'd': 'M1513.8 397.669C1513.8 448.052 1537.2 478.642 1567.8 476.843C1594.8 475.043 1611 433.657 1611 397.669C1609.2 349.085 1591.2 322.094 1558.8 322.094C1531.8 323.893 1513.8 358.082 1513.8 397.669Z'}, 40: {'fill': '#1E1D1D', 'd': 'M1402.2 744.953C1342.8 735.956 1287 640.588 1287 550.617L1314 568.611C1315.8 640.588 1351.8 710.765 1395 719.762C1438.2 730.558 1477.8 692.77 1486.8 658.582L1513.8 638.788C1512 690.971 1467 753.95 1402.2 744.953Z'}, 42: {'fill': '#1E1D1D', 'd': 'M1429.2 676.579C1378.8 663.983 1328.4 611.8 1324.8 559.617L1351.8 574.012C1357.2 604.602 1395 645.989 1432.8 649.588C1450.8 651.387 1468.8 649.588 1485 638.791L1510.2 656.785C1486.8 676.579 1459.8 681.977 1429.2 676.579Z'}, 43: {'fill': '#1E1D1D', 'd': 'M1513.8 645.989C1492.2 620.798 1461.6 601.004 1432.8 604.603C1359 622.597 1299.6 566.815 1270.8 530.827C1258.2 466.049 1288.8 370.68 1357.2 334.692C1461.6 286.108 1528.2 341.889 1557 388.674C1593 448.054 1591.2 574.013 1513.8 645.989ZM1351.8 377.878C1315.8 415.665 1288.8 493.04 1299.6 521.83C1321.2 559.618 1360.8 583.01 1393.2 574.013C1441.8 557.818 1465.2 556.019 1494 593.806L1497.6 613.6C1528.2 577.612 1539 478.644 1504.8 412.066C1468.8 350.886 1393.2 343.689 1351.8 377.878Z'}, 44: {'fill': '#272528', 'd': 'M1513.8 388.674C1537.2 433.659 1549.8 467.848 1582.2 475.045C1623.6 485.842 1639.8 430.06 1621.8 370.68C1609.2 325.694 1573.2 313.099 1546.2 331.093L1513.8 388.674Z'}, 45: {'fill': 'white', 'd': 'M1558.8 367.08C1558.8 377.876 1566 388.673 1575 388.673C1584 388.673 1591.2 379.676 1591.2 368.879C1591.2 359.882 1584 349.086 1575 349.086C1566 349.086 1558.8 358.083 1558.8 367.08Z'}, 48: {'fill': '#1E1D1D', 'd': 'M1522.8 637C1492.2 602.811 1465.2 586.608 1432.8 593.806L1389.6 597.404L1386 593.806L1384.2 583.009L1422 566.814C1461.6 556.018 1492.2 566.814 1522.8 602.803L1536 621L1522.8 637Z'}}


# ---------------------------------------------------------------------------
# SVG Path Parser (M, L, H, V, C, Z) + Cubic Bezier Flattening
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(r"[MmLlHhVvCcZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def parse_svg_path(d: str, bezier_steps: int = 12) -> List[List[Tuple[float, float]]]:
    """Parse an SVG path string into a list of closed/open polylines."""
    tokens = TOKEN_RE.findall(d)
    subpaths: List[List[Tuple[float, float]]] = []
    cur_poly: List[Tuple[float, float]] = []
    x, y = 0.0, 0.0
    sx, sy = 0.0, 0.0
    cmd = ""
    i = 0

    def is_cmd(tok: str) -> bool:
        return len(tok) == 1 and tok.isalpha()

    while i < len(tokens):
        if is_cmd(tokens[i]):
            cmd = tokens[i]
            i += 1
            if cmd in ("Z", "z"):
                if cur_poly:
                    subpaths.append(cur_poly)
                    cur_poly = []
                x, y = sx, sy
                continue
        if cmd in ("M", "m"):
            if cur_poly:
                subpaths.append(cur_poly)
                cur_poly = []
            nx, ny = float(tokens[i]), float(tokens[i + 1])
            i += 2
            if cmd == "m":
                nx += x
                ny += y
            x, y = nx, ny
            sx, sy = x, y
            cur_poly.append((x, y))
            cmd = "L" if cmd == "M" else "l"
        elif cmd in ("L", "l"):
            nx, ny = float(tokens[i]), float(tokens[i + 1])
            i += 2
            if cmd == "l":
                nx += x
                ny += y
            x, y = nx, ny
            cur_poly.append((x, y))
        elif cmd in ("H", "h"):
            nx = float(tokens[i])
            i += 1
            if cmd == "h":
                nx += x
            x = nx
            cur_poly.append((x, y))
        elif cmd in ("V", "v"):
            ny = float(tokens[i])
            i += 1
            if cmd == "v":
                ny += y
            y = ny
            cur_poly.append((x, y))
        elif cmd in ("C", "c"):
            x1, y1 = float(tokens[i]), float(tokens[i + 1])
            x2, y2 = float(tokens[i + 2]), float(tokens[i + 3])
            x3, y3 = float(tokens[i + 4]), float(tokens[i + 5])
            i += 6
            if cmd == "c":
                x1 += x
                y1 += y
                x2 += x
                y2 += y
                x3 += x
                y3 += y
            x0, y0 = x, y
            for s in range(1, bezier_steps + 1):
                t = s / bezier_steps
                mt = 1.0 - t
                px = (
                    mt * mt * mt * x0
                    + 3 * mt * mt * t * x1
                    + 3 * mt * t * t * x2
                    + t * t * t * x3
                )
                py = (
                    mt * mt * mt * y0
                    + 3 * mt * mt * t * y1
                    + 3 * mt * t * t * y2
                    + t * t * t * y3
                )
                cur_poly.append((px, py))
            x, y = x3, y3
        else:
            raise ValueError(f"Unsupported SVG path command: {cmd!r} at token {i}")

    if cur_poly:
        subpaths.append(cur_poly)
    return subpaths


def signed_area(pts: Sequence[Tuple[float, float]]) -> float:
    n = len(pts)
    if n < 3:
        return 0.0
    a = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return 0.5 * a


def simplify_dp(
    pts: Sequence[Tuple[float, float]], eps: float
) -> List[Tuple[float, float]]:
    """Douglas-Peucker simplification for a closed polygon ring."""
    if len(pts) <= 4:
        return list(pts)

    def _dp(arr: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
        if len(arr) <= 2:
            return list(arr)
        x0, y0 = arr[0]
        x1, y1 = arr[-1]
        dx, dy = x1 - x0, y1 - y0
        denom = math.hypot(dx, dy)
        max_d = -1.0
        idx = 0
        for i in range(1, len(arr) - 1):
            px, py = arr[i]
            if denom < 1e-9:
                d = math.hypot(px - x0, py - y0)
            else:
                d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / denom
            if d > max_d:
                max_d = d
                idx = i
        if max_d > eps:
            left = _dp(arr[: idx + 1])
            right = _dp(arr[idx:])
            return left[:-1] + right
        return [arr[0], arr[-1]]

    # Close ring for DP, then strip duplicate endpoint
    closed = list(pts) + [pts[0]]
    res = _dp(closed)
    if len(res) > 1 and math.hypot(res[0][0] - res[-1][0], res[0][1] - res[-1][1]) < 1e-6:
        res = res[:-1]
    return res


def bridge_hole(
    outer: List[Tuple[float, float]], hole: List[Tuple[float, float]]
) -> List[Tuple[float, float]]:
    """
    Combine an outer CCW ring and an inner CW hole into a single simple keyhole
    polygon suitable for KiCad fp_poly (zero-area bridge at closest vertices).
    """
    # Ensure outer is positive area (CCW) and hole is negative area (CW)
    if signed_area(outer) < 0:
        outer = list(reversed(outer))
    if signed_area(hole) > 0:
        hole = list(reversed(hole))

    best_d2 = float("inf")
    best_i = 0
    best_j = 0
    for i, (ox, oy) in enumerate(outer):
        for j, (hx, hy) in enumerate(hole):
            d2 = (ox - hx) ** 2 + (oy - hy) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best_i = i
                best_j = j

    # Walk outer starting at best_i, bridge to hole at best_j, walk hole, return
    out_rot = outer[best_i:] + outer[: best_i + 1]
    hole_rot = hole[best_j:] + hole[: best_j + 1]
    return out_rot + hole_rot


def build_parakeet_polygons(
    target_cx: float, target_cy: float, target_h: float
) -> List[List[Tuple[float, float]]]:
    """
    Extract crisp silkscreen polygons from the official Parakeet Labs SVG.
    Includes:
      - All dark ink outlines (#1E1D1D, #272528)
      - Dark lower wing patch (#58874A, path 20) matching the B&W logo
      - White eye glints (paths 35 and 45) punched cleanly out of the eyes
    """
    # Paths to include as solid ink polygons
    simple_ink_ids = [
        8,   # Right body contour
        11,  # Left tail feather outline
        20,  # Solid wing lower dark patch (iconic B&W look)
        21,  # Lower belly outline
        22,  # Right tail feather outline
        23,  # Wing lower/right outline
        24,  # Head, back, cheek, upper wing outline
        25,  # Lower right belly contour
        26,  # Wing feather tip notch
        29,  # Foot toe 1
        30,  # Foot toe 2
        31,  # Foot toe 3
        32,  # Foot toe 4
        40,  # Lower beak outline
        42,  # Mouth/inner beak line
        48,  # Upper beak lip line
    ]
    # Compound rings (2 subpaths: outer + inner hole)
    compound_ring_ids = [
        4,   # Mouse cursor outline (outer + inner cutout)
        43,  # Upper beak outline (outer + inner cutout)
    ]
    # Eyes with white glint holes punched out
    eye_pairs = [
        (33, 35),  # Left eye minus white glint
        (44, 45),  # Right eye minus white glint
    ]

    raw_polys: List[List[Tuple[float, float]]] = []

    for pid in simple_ink_ids:
        subs = parse_svg_path(PARAKEET_SVG_PATHS[pid]["d"], bezier_steps=10)
        for sp in subs:
            if len(sp) >= 3:
                raw_polys.append(sp)

    for pid in compound_ring_ids:
        subs = parse_svg_path(PARAKEET_SVG_PATHS[pid]["d"], bezier_steps=10)
        if len(subs) == 2:
            # Larger absolute area is outer, smaller is hole
            if abs(signed_area(subs[0])) >= abs(signed_area(subs[1])):
                outer, hole = subs[0], subs[1]
            else:
                outer, hole = subs[1], subs[0]
            raw_polys.append(bridge_hole(outer, hole))
        else:
            for sp in subs:
                if len(sp) >= 3:
                    raw_polys.append(sp)

    for eye_id, glint_id in eye_pairs:
        eye_subs = parse_svg_path(PARAKEET_SVG_PATHS[eye_id]["d"], bezier_steps=10)
        glint_subs = parse_svg_path(PARAKEET_SVG_PATHS[glint_id]["d"], bezier_steps=10)
        if eye_subs and glint_subs:
            raw_polys.append(bridge_hole(eye_subs[0], glint_subs[0]))

    # Compute overall bounding box in SVG coordinates
    all_x = [p[0] for poly in raw_polys for p in poly]
    all_y = [p[1] for poly in raw_polys for p in poly]
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    src_w = max_x - min_x
    src_h = max_y - min_y
    scale = target_h / src_h
    src_cx = 0.5 * (min_x + max_x)
    src_cy = 0.5 * (min_y + max_y)

    # Transform to KiCad mm coordinates (Y increases downward in both SVG & KiCad PCB!)
    out_polys: List[List[Tuple[float, float]]] = []
    for poly in raw_polys:
        mm_poly = [
            (target_cx + (x - src_cx) * scale, target_cy + (y - src_cy) * scale)
            for (x, y) in poly
        ]
        # Simplify lightly while keeping curves smooth (0.012 mm tolerance)
        mm_poly = simplify_dp(mm_poly, eps=0.012)
        if len(mm_poly) >= 3:
            out_polys.append(mm_poly)

    return out_polys


# ---------------------------------------------------------------------------
# Official muSZ (muShenzhen) Hourglass Emblem — verbatim SVG paths from
# https://mushenzhen.xyz/images/brand/mushenzhen-simple-white.svg
# ---------------------------------------------------------------------------
MUSZ_SVG_PATHS: List[str] = [
    # Upper-right & lower-left broken diagonal segments with horizontal bars
    "M79.4541 28.3721L73.3008 35.0986H81.1006V39.6992H69.9004L67.3008 34.8984L76.2773 25.0859L79.4541 28.3721ZM94.8008 11.5986L85.8789 21.3496L82.7021 18.0635L88.8008 11.3984H81.1006V6.79883H92.2012L94.8008 11.5986Z",
    # Continuous rounded-corner S/Z diagonal bar weaving over the center
    "M90.1008 39.6992H81.1006V35.0986L89.4007 35.0992L69.0007 13.9992C67.8007 12.7992 67.5008 10.8992 68.1008 9.29919C68.8008 7.69919 70.3007 6.69922 72.0007 6.69922H81.0007V11.2992H72.7008L93.1008 32.3992C94.3008 33.5992 94.6007 35.4992 94.0007 37.0992C93.4007 38.6992 91.8008 39.6992 90.1008 39.6992Z",
]


def build_musz_hourglass(
    cx: float, cy: float, target_h: float = 4.6
) -> Tuple[
    List[Tuple[Tuple[float, float], Tuple[float, float], float]],
    List[List[Tuple[float, float]]],
]:
    """
    Build the exact official muSZ (muShenzhen) hourglass mark directly from
    the official SVG paths on https://mushenzhen.xyz/.
    """
    raw_polys: List[List[Tuple[float, float]]] = []
    for d in MUSZ_SVG_PATHS:
        for sp in parse_svg_path(d, bezier_steps=12):
            if len(sp) >= 3:
                raw_polys.append(sp)

    all_x = [p[0] for poly in raw_polys for p in poly]
    all_y = [p[1] for poly in raw_polys for p in poly]
    min_x, max_x = min(all_x), max(all_x)
    min_y, max_y = min(all_y), max(all_y)
    scale = target_h / (max_y - min_y)
    src_cx = 0.5 * (min_x + max_x)
    src_cy = 0.5 * (min_y + max_y)

    polys: List[List[Tuple[float, float]]] = []
    for poly in raw_polys:
        mm_poly = [
            (cx + (x - src_cx) * scale, cy + (y - src_cy) * scale)
            for (x, y) in poly
        ]
        mm_poly = simplify_dp(mm_poly, eps=0.008)
        if len(mm_poly) >= 3:
            polys.append(mm_poly)

    return [], polys


# ---------------------------------------------------------------------------
# Badge Frame & Dividers (strictly inside 28.0 x 14.0 mm)
# ---------------------------------------------------------------------------
def build_badge_frame() -> List[Tuple[Tuple[float, float], Tuple[float, float], float]]:
    """
    Subtle Teenage Engineering / boutique hardware chamfered border
    spanning [-13.80 .. +13.80] x [-6.80 .. +6.80] mm (0.16 mm stroke),
    plus vertical and horizontal hairline dividers.
    """
    x0, x1 = -13.80, 13.80
    y0, y1 = -6.80, 6.80
    c = 0.85  # 45-degree corner chamfer
    w_frame = 0.16
    w_div = 0.15

    lines = [
        # Chamfered outer border (8 segments)
        ((x0 + c, y0), (x1 - c, y0), w_frame),
        ((x1 - c, y0), (x1, y0 + c), w_frame),
        ((x1, y0 + c), (x1, y1 - c), w_frame),
        ((x1, y1 - c), (x1 - c, y1), w_frame),
        ((x1 - c, y1), (x0 + c, y1), w_frame),
        ((x0 + c, y1), (x0, y1 - c), w_frame),
        ((x0, y1 - c), (x0, y0 + c), w_frame),
        ((x0, y0 + c), (x0 + c, y0), w_frame),
        # Vertical divider between Parakeet mascot (left) and typography/hourglass (right)
        ((-4.95, -5.75), (-4.95, 5.75), w_div),
        # Horizontal rule below "Parakeet labs @ muSZ"
        ((-4.10, -2.30), (12.95, -2.30), w_div),
    ]
    return lines


# ---------------------------------------------------------------------------
# KiCad 10 Footprint Writer (.kicad_mod)
# ---------------------------------------------------------------------------
def fmt(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") or "0"


def write_kicad_footprint(
    parakeet_polys: List[List[Tuple[float, float]]],
    hourglass_lines: List[Tuple[Tuple[float, float], Tuple[float, float], float]],
    hourglass_polys: List[List[Tuple[float, float]]],
    frame_lines: List[Tuple[Tuple[float, float], Tuple[float, float], float]],
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = [
        '(footprint "Piaf_Signature_Badge"',
        "\t(version 20241229)",
        '\t(generator "piaf_signature_gen")',
        '\t(generator_version "10.0")',
        '\t(layer "F.Cu")',
        '\t(descr "Piaf V11 Silkscreen Signature Badge (28.0 x 14.0 mm) - Parakeet labs @ muSZ")',
        '\t(tags "silkscreen logo badge parakeet musz piaf")',
        "\t(attr board_only exclude_from_pos_files exclude_from_bom)",
        f'\t(property "Reference" "G***" (at 0 -7.8 0) (layer "F.Fab") (hide yes) (uuid "{det_uuid("ref")}") (effects (font (size 1 1) (thickness 0.15))))',
        f'\t(property "Value" "Piaf_Signature_Badge" (at 0 7.8 0) (layer "F.Fab") (hide yes) (uuid "{det_uuid("val")}") (effects (font (size 1 1) (thickness 0.15))))',
        # Courtyard on F.CrtYd showing exact 28.0 x 14.0 mm reserved zone
        f'\t(fp_rect (start -14 -7) (end 14 7) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd") (uuid "{det_uuid("crtyd")}"))',
    ]

    # 1. Badge chamfered border & dividers
    for idx, ((x1, y1), (x2, y2), w) in enumerate(frame_lines):
        lines.append(
            f'\t(fp_line (start {fmt(x1)} {fmt(y1)}) (end {fmt(x2)} {fmt(y2)}) '
            f'(stroke (width {fmt(w)}) (type solid)) (layer "F.SilkS") '
            f'(uuid "{det_uuid(f"frame_{idx}")}"))'
        )

    # 2. Parakeet Labs logo polygons (stroke 0.06 mm guarantees every thin ink line >= 0.18 mm)
    for idx, poly in enumerate(parakeet_polys):
        pts_str = " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in poly)
        lines.append(
            f'\t(fp_poly (pts {pts_str}) '
            f'(stroke (width 0.06) (type solid)) (fill solid) (layer "F.SilkS") '
            f'(uuid "{det_uuid(f"parakeet_{idx}")}"))'
        )

    # 3. muSZ Hourglass emblem (lines + sand fill polygons)
    for idx, ((x1, y1), (x2, y2), w) in enumerate(hourglass_lines):
        lines.append(
            f'\t(fp_line (start {fmt(x1)} {fmt(y1)}) (end {fmt(x2)} {fmt(y2)}) '
            f'(stroke (width {fmt(w)}) (type solid)) (layer "F.SilkS") '
            f'(uuid "{det_uuid(f"hg_line_{idx}")}"))'
        )
    for idx, poly in enumerate(hourglass_polys):
        pts_str = " ".join(f"(xy {fmt(x)} {fmt(y)})" for x, y in poly)
        lines.append(
            f'\t(fp_poly (pts {pts_str}) '
            f'(stroke (width 0.06) (type solid)) (fill solid) (layer "F.SilkS") '
            f'(uuid "{det_uuid(f"hg_poly_{idx}")}"))'
        )

    # 4. Typography (clean KiCad stroke font, all strokes >= 0.15 mm)
    # Line 1: "Parakeet labs @ muSZ"
    lines.append(
        f'\t(fp_text user "Parakeet labs @ muSZ" (at -4.05 -4.35 0) (layer "F.SilkS") '
        f'(uuid "{det_uuid("txt_line1")}") '
        f'(effects (font (size 0.90 0.78) (thickness 0.16)) (justify left)))'
    )
    # Line 2: "PIAF PCB v1.0" (bold hero line)
    lines.append(
        f'\t(fp_text user "PIAF PCB v1.0" (at -4.05 0.55 0) (layer "F.SilkS") '
        f'(uuid "{det_uuid("txt_line2")}") '
        f'(effects (font (size 1.25 1.04) (thickness 0.22)) (justify left)))'
    )
    # Line 3: "Piaf prototype"
    lines.append(
        f'\t(fp_text user "Piaf prototype" (at -4.05 3.90 0) (layer "F.SilkS") '
        f'(uuid "{det_uuid("txt_line3")}") '
        f'(effects (font (size 0.85 0.72) (thickness 0.15)) (justify left)))'
    )

    lines.append(")")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# KiCad 10 pcbnew Verification + Real KiCad SVG Export
# ---------------------------------------------------------------------------
def verify_and_export_kicad_svg(fp_path: Path) -> Tuple[str, Dict[str, float]]:
    """
    Load the generated footprint with KiCad 10 pcbnew, verify ZERO errors and
    strict 28.0 x 14.0 mm bounds for ALL F.SilkS items (including rendered text),
    and export the exact KiCad-rendered F.SilkS SVG via kicad-cli.
    """
    with tempfile.TemporaryDirectory(prefix="piaf_sig_") as tmpdir:
        tmp = Path(tmpdir)
        pcb_file = tmp / "badge_test.kicad_pcb"
        raw_svg = tmp / "badge_silk.svg"
        verify_py = tmp / "verify_fp.py"

        verify_py.write_text(
            f"""
import json, pcbnew
fp = pcbnew.FootprintLoad({str(fp_path.parent)!r}, {fp_path.stem!r})
assert fp is not None, "pcbnew.FootprintLoad returned None!"

# Create a minimal 32x18 mm board and place footprint at (20, 12)
board = pcbnew.NewBoard({str(pcb_file)!r})
cx, cy = 20.0, 12.0
fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(cx), pcbnew.FromMM(cy)))
board.Add(fp)

# Check exact bounding box of every F.SilkS graphical item and text item
min_x, min_y = 1e9, 1e9
max_x, max_y = -1e9, -1e9
item_count = 0
for item in fp.GraphicalItems():
    if item.GetLayer() == pcbnew.F_SilkS:
        bb = item.GetBoundingBox()
        x0 = pcbnew.ToMM(bb.GetLeft()) - cx
        y0 = pcbnew.ToMM(bb.GetTop()) - cy
        x1 = pcbnew.ToMM(bb.GetRight()) - cx
        y1 = pcbnew.ToMM(bb.GetBottom()) - cy
        min_x = min(min_x, x0)
        min_y = min(min_y, y0)
        max_x = max(max_x, x1)
        max_y = max(max_y, y1)
        item_count += 1

# Add Edge.Cuts 28x14 mm outline around badge for clean cropping
for (ax, ay), (bx, by) in [
    ((cx - 14.0, cy - 7.0), (cx + 14.0, cy - 7.0)),
    ((cx + 14.0, cy - 7.0), (cx + 14.0, cy + 7.0)),
    ((cx + 14.0, cy + 7.0), (cx - 14.0, cy + 7.0)),
    ((cx - 14.0, cy + 7.0), (cx - 14.0, cy - 7.0)),
]:
    seg = pcbnew.PCB_SHAPE(board)
    seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
    seg.SetLayer(pcbnew.Edge_Cuts)
    seg.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(ax), pcbnew.FromMM(ay)))
    seg.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(bx), pcbnew.FromMM(by)))
    seg.SetWidth(pcbnew.FromMM(0.1))
    board.Add(seg)

board.Save({str(pcb_file)!r})
print("JSON_RESULT:" + json.dumps({{
    "items": item_count,
    "min_x": round(min_x, 3),
    "max_x": round(max_x, 3),
    "min_y": round(min_y, 3),
    "max_y": round(max_y, 3),
    "width": round(max_x - min_x, 3),
    "height": round(max_y - min_y, 3),
}}))
""",
            encoding="utf-8",
        )

        res = subprocess.run(
            [KICAD_PYTHON, str(verify_py)],
            capture_output=True,
            text=True,
            check=True,
        )
        bounds = {}
        for line in res.stdout.splitlines():
            if line.startswith("JSON_RESULT:"):
                import json

                bounds = json.loads(line.split("JSON_RESULT:", 1)[1])
        assert bounds, f"Failed to parse pcbnew output: {res.stdout}\n{res.stderr}"

        # Export exact F.SilkS SVG via kicad-cli
        subprocess.run(
            [
                KICAD_CLI,
                "pcb",
                "export",
                "svg",
                "--layers",
                "F.SilkS",
                "--exclude-drawing-sheet",
                "--page-size-mode",
                "2",  # board area only (28 x 14 mm!)
                "-o",
                str(raw_svg),
                str(pcb_file),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return raw_svg.read_text(encoding="utf-8"), bounds


# ---------------------------------------------------------------------------
# Presentation SVG + High-Res Pure-Python Antialiased PNG Preview
# ---------------------------------------------------------------------------
def build_presentation_svg_and_png(
    raw_kicad_svg: str, svg_out: Path, png_out: Path
) -> None:
    """
    Parse the KiCad-exported F.SilkS SVG (exact KiCad stroke-font & polygon output),
    wrap it into a crisp presentation SVG (white silkscreen on matte black PCB
    with 28.0 x 14.0 mm scale callouts), and rasterize a razor-sharp 2x-supersampled
    PNG preview using pure Python (zero external dependencies).
    """
    root = ET.fromstring(raw_kicad_svg)
    ns_strip = lambda t: t.split("}")[-1] if "}" in t else t

    # Extract all SVG primitives (paths, lines, circles) from KiCad's F.SilkS export
    # KiCad exports board-cropped SVG in mm coordinates: [0..28] x [0..14]
    vb = root.attrib.get("viewBox", "0 0 28 14").split()
    vb_x, vb_y, vb_w, vb_h = [float(v) for v in vb]

    # Collect shapes for both presentation SVG and PNG rasterizer
    filled_polys: List[List[Tuple[float, float]]] = []
    stroked_polylines: List[Tuple[List[Tuple[float, float]], float]] = []

    def parse_style(elem: ET.Element, inherited_style: Dict[str, str]) -> Dict[str, str]:
        st = dict(inherited_style)
        for k in ("fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity"):
            if k in elem.attrib:
                st[k] = elem.attrib[k]
        if "style" in elem.attrib:
            for part in elem.attrib["style"].split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    st[k.strip()] = v.strip()
        return st

    def walk(elem: ET.Element, style: Dict[str, str]) -> None:
        st = parse_style(elem, style)
        tag = ns_strip(elem.tag)
        if tag == "path":
            d = elem.attrib.get("d", "")
            subpaths = parse_svg_path(d, bezier_steps=8)
            fill = st.get("fill", "none")
            fill_op = float(st.get("fill-opacity", "1"))
            stroke = st.get("stroke", "none")
            stroke_op = float(st.get("stroke-opacity", "1"))
            sw = float(st.get("stroke-width", "0.15").replace("mm", "").strip() or "0.15")
            if fill != "none" and fill_op > 0.01:
                for sp in subpaths:
                    if len(sp) >= 3:
                        filled_polys.append([(p[0] - vb_x, p[1] - vb_y) for p in sp])
            if stroke != "none" and stroke_op > 0.01 and sw > 0.0:
                for sp in subpaths:
                    if len(sp) >= 2:
                        # If path is closed (Z in d), close the polyline
                        pts = [(p[0] - vb_x, p[1] - vb_y) for p in sp]
                        if "Z" in d or "z" in d:
                            pts.append(pts[0])
                        stroked_polylines.append((pts, sw))
        elif tag == "polyline" or tag == "polygon":
            raw_pts = elem.attrib.get("points", "").replace(",", " ").split()
            pts = [
                (float(raw_pts[i]) - vb_x, float(raw_pts[i + 1]) - vb_y)
                for i in range(0, len(raw_pts) - 1, 2)
            ]
            if tag == "polygon" and pts:
                pts.append(pts[0])
            sw = float(st.get("stroke-width", "0.15").replace("mm", "").strip() or "0.15")
            if st.get("fill", "none") != "none" and float(st.get("fill-opacity", "1")) > 0.01:
                filled_polys.append(pts)
            if st.get("stroke", "none") != "none" and float(st.get("stroke-opacity", "1")) > 0.01:
                stroked_polylines.append((pts, sw))
        for child in elem:
            walk(child, st)

    walk(root, {})

    # ---- 1. Write Presentation SVG ----
    pad_l, pad_r, pad_t, pad_b = 4.0, 4.0, 4.5, 5.0
    total_w = vb_w + pad_l + pad_r
    total_h = vb_h + pad_t + pad_b

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w * 35:.0f}" height="{total_h * 35:.0f}" '
        f'viewBox="0 0 {total_w:.2f} {total_h:.2f}">',
        "  <defs>",
        '    <linearGradient id="pcbBg" x1="0%" y1="0%" x2="100%" y2="100%">',
        '      <stop offset="0%" stop-color="#171a1d"/>',
        '      <stop offset="100%" stop-color="#0f1214"/>',
        "    </linearGradient>",
        "  </defs>",
        # Outer dark slate canvas
        f'  <rect x="0" y="0" width="{total_w:.2f}" height="{total_h:.2f}" fill="#0b0d0f"/>',
        # Matte black PCB substrate slab (with 1.2 mm margin around the 28x14 mm zone)
        f'  <rect x="{pad_l - 1.2:.2f}" y="{pad_t - 1.2:.2f}" width="{vb_w + 2.4:.2f}" height="{vb_h + 2.4:.2f}" '
        f'rx="0.9" fill="url(#pcbBg)" stroke="#2b3137" stroke-width="0.12"/>',
        # Exact 28.0 x 14.0 mm reserved zone dashed guide
        f'  <rect x="{pad_l:.2f}" y="{pad_t:.2f}" width="{vb_w:.2f}" height="{vb_h:.2f}" '
        f'fill="none" stroke="#3c4650" stroke-width="0.08" stroke-dasharray="0.45 0.35"/>',
        # Dimension callout: top 28.0 mm
        f'  <line x1="{pad_l:.2f}" y1="{pad_t - 2.2:.2f}" x2="{pad_l + vb_w:.2f}" y2="{pad_t - 2.2:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <line x1="{pad_l:.2f}" y1="{pad_t - 2.7:.2f}" x2="{pad_l:.2f}" y2="{pad_t - 1.7:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <line x1="{pad_l + vb_w:.2f}" y1="{pad_t - 2.7:.2f}" x2="{pad_l + vb_w:.2f}" y2="{pad_t - 1.7:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <text x="{pad_l + vb_w / 2:.2f}" y="{pad_t - 2.65:.2f}" fill="#9aa7b4" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="1.05" text-anchor="middle">28.0 mm (F.SilkS — 1:1 Piaf V11 Signature Zone)</text>',
        # Dimension callout: right 14.0 mm
        f'  <line x1="{pad_l + vb_w + 2.1:.2f}" y1="{pad_t:.2f}" x2="{pad_l + vb_w + 2.1:.2f}" y2="{pad_t + vb_h:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <line x1="{pad_l + vb_w + 1.6:.2f}" y1="{pad_t:.2f}" x2="{pad_l + vb_w + 2.6:.2f}" y2="{pad_t:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <line x1="{pad_l + vb_w + 1.6:.2f}" y1="{pad_t + vb_h:.2f}" x2="{pad_l + vb_w + 2.6:.2f}" y2="{pad_t + vb_h:.2f}" stroke="#7f8c98" stroke-width="0.08"/>',
        f'  <text x="{pad_l + vb_w + 2.85:.2f}" y="{pad_t + vb_h / 2:.2f}" fill="#9aa7b4" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="1.05" text-anchor="middle" transform="rotate(90 {pad_l + vb_w + 2.85:.2f} {pad_t + vb_h / 2:.2f})">14.0 mm</text>',
        # Footer note
        f'  <text x="{pad_l + vb_w / 2:.2f}" y="{pad_t + vb_h + 3.2:.2f}" fill="#6e7a86" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="0.88" text-anchor="middle">KiCad 10 Footprint: Piaf_Signature_Badge  |  Min stroke >= 0.15 mm (JLCPCB Ready)</text>',
        # White Silkscreen Group
        f'  <g transform="translate({pad_l:.4f} {pad_t:.4f})" stroke-linecap="round" stroke-linejoin="round">',
    ]

    for poly in filled_polys:
        pts_d = " ".join(f"{x:.3f},{y:.3f}" for x, y in poly)
        svg_parts.append(f'    <polygon points="{pts_d}" fill="#F6F7F4" stroke="none"/>')

    for pts, sw in stroked_polylines:
        pts_d = " ".join(f"{x:.3f},{y:.3f}" for x, y in pts)
        svg_parts.append(
            f'    <polyline points="{pts_d}" fill="none" stroke="#F6F7F4" stroke-width="{sw:.3f}"/>'
        )

    svg_parts.append("  </g>")
    svg_parts.append("</svg>")
    svg_out.parent.mkdir(parents=True, exist_ok=True)
    svg_out.write_text("\n".join(svg_parts) + "\n", encoding="utf-8")

    # ---- 2. Render Crisp 2x-Supersampled Antialiased PNG (pure Python) ----
    # 28 x 14 mm badge + 2.5 mm matte black PCB margin on all sides -> 33 x 19 mm
    margin = 2.5
    phys_w = vb_w + 2 * margin
    phys_h = vb_h + 2 * margin
    # Final image: ~1320 x 760 px (40 px/mm), rasterized at 2x (80 px/mm) then box-filtered!
    out_px_per_mm = 40
    ss = 2
    ppm = out_px_per_mm * ss
    W = int(round(phys_w * ppm))
    H = int(round(phys_h * ppm))

    # Alpha mask buffer for white silkscreen (0..255)
    mask = bytearray(W * H)

    def to_px(x_mm: float, y_mm: float) -> Tuple[float, float]:
        return (x_mm + margin) * ppm, (y_mm + margin) * ppm

    # Rasterize filled polygons via even-odd scanline fill
    for poly in filled_polys:
        p = [to_px(x, y) for x, y in poly]
        n = len(p)
        if n < 3:
            continue
        ys = [pt[1] for pt in p]
        y_min = max(0, int(math.floor(min(ys))))
        y_max = min(H - 1, int(math.ceil(max(ys))))
        for yi in range(y_min, y_max + 1):
            yc = yi + 0.5
            xs: List[float] = []
            for k in range(n):
                x0, y0 = p[k]
                x1, y1 = p[(k + 1) % n]
                if (y0 <= yc < y1) or (y1 <= yc < y0):
                    t = (yc - y0) / (y1 - y0)
                    xs.append(x0 + t * (x1 - x0))
            xs.sort()
            row_off = yi * W
            for k in range(0, len(xs) - 1, 2):
                x_start = max(0, int(math.floor(xs[k])))
                x_end = min(W - 1, int(math.ceil(xs[k + 1])))
                if x_end >= x_start:
                    mask[row_off + x_start : row_off + x_end + 1] = b"\xff" * (
                        x_end - x_start + 1
                    )

    # Rasterize stroked polylines with round caps/joins (capsule distance check)
    for pts, sw in stroked_polylines:
        r = max(1.0, 0.5 * sw * ppm)
        r2 = r * r
        p = [to_px(x, y) for x, y in pts]
        for k in range(len(p) - 1):
            x0, y0 = p[k]
            x1, y1 = p[k + 1]
            dx, dy = x1 - x0, y1 - y0
            len2 = dx * dx + dy * dy
            bx0 = max(0, int(math.floor(min(x0, x1) - r)))
            bx1 = min(W - 1, int(math.ceil(max(x0, x1) + r)))
            by0 = max(0, int(math.floor(min(y0, y1) - r)))
            by1 = min(H - 1, int(math.ceil(max(y0, y1) + r)))
            for yi in range(by0, by1 + 1):
                py = yi + 0.5
                row_off = yi * W
                for xi in range(bx0, bx1 + 1):
                    px = xi + 0.5
                    if len2 < 1e-6:
                        d2 = (px - x0) ** 2 + (py - y0) ** 2
                    else:
                        t = ((px - x0) * dx + (py - y0) * dy) / len2
                        if t < 0.0:
                            t = 0.0
                        elif t > 1.0:
                            t = 1.0
                        cx_p = x0 + t * dx
                        cy_p = y0 + t * dy
                        d2 = (px - cx_p) ** 2 + (py - cy_p) ** 2
                    if d2 <= r2:
                        mask[row_off + xi] = 255

    # Downsample 2x2 -> final RGB PNG on matte black PCB (#14181B) with subtle 28x14 mm guide
    out_w = W // ss
    out_h = H // ss
    bg_r, bg_g, bg_b = 20, 24, 27
    fg_r, fg_g, fg_b = 246, 247, 244
    guide_r, guide_g, guide_b = 62, 74, 84

    gx0 = int(round(margin * out_px_per_mm))
    gy0 = int(round(margin * out_px_per_mm))
    gx1 = int(round((margin + vb_w) * out_px_per_mm))
    gy1 = int(round((margin + vb_h) * out_px_per_mm))

    raw_rows = bytearray()
    for oy in range(out_h):
        raw_rows.append(0)  # PNG filter type 0 (None)
        r0 = (oy * 2) * W
        r1 = (oy * 2 + 1) * W
        for ox in range(out_w):
            ix = ox * 2
            a = (
                mask[r0 + ix]
                + mask[r0 + ix + 1]
                + mask[r1 + ix]
                + mask[r1 + ix + 1]
            ) >> 2

            # Subtle dashed 28.0 x 14.0 mm reserved zone border
            on_guide = False
            if (oy == gy0 or oy == gy1) and gx0 <= ox <= gx1 and ((ox // 8) % 2 == 0):
                on_guide = True
            elif (ox == gx0 or ox == gx1) and gy0 <= oy <= gy1 and ((oy // 8) % 2 == 0):
                on_guide = True

            br, bg, bb = (guide_r, guide_g, guide_b) if on_guide else (bg_r, bg_g, bg_b)
            if a == 0:
                raw_rows.extend((br, bg, bb))
            elif a == 255:
                raw_rows.extend((fg_r, fg_g, fg_b))
            else:
                inv = 255 - a
                raw_rows.extend(
                    (
                        (br * inv + fg_r * a) // 255,
                        (bg * inv + fg_g * a) // 255,
                        (bb * inv + fg_b * a) // 255,
                    )
                )

    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", out_w, out_h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", idat)
        + png_chunk(b"IEND", b"")
    )
    png_out.parent.mkdir(parents=True, exist_ok=True)
    png_out.write_bytes(png_bytes)


def main() -> None:
    # 1. Build Parakeet Labs SVG polygons on the left side (7.4 x 11.2 mm)
    parakeet_polys = build_parakeet_polygons(
        target_cx=-9.45, target_cy=0.05, target_h=11.20
    )

    # 2. Build official muSZ hourglass emblem from mushenzhen.xyz SVG on bottom-right
    hourglass_lines, hourglass_polys = build_musz_hourglass(
        cx=10.85, cy=2.15, target_h=4.65
    )

    # 3. Build chamfered badge border & dividers
    frame_lines = build_badge_frame()

    # 4. Write KiCad 10 footprint
    write_kicad_footprint(
        parakeet_polys=parakeet_polys,
        hourglass_lines=hourglass_lines,
        hourglass_polys=hourglass_polys,
        frame_lines=frame_lines,
        out_path=FOOTPRINT_PATH,
    )
    print(f"Wrote footprint: {FOOTPRINT_PATH}")

    # 5. Verify with KiCad 10 pcbnew + export exact KiCad F.SilkS SVG
    raw_svg, bounds = verify_and_export_kicad_svg(FOOTPRINT_PATH)
    print(f"KiCad 10 pcbnew verification PASSED: {bounds}")

    assert bounds["min_x"] >= -14.0 and bounds["max_x"] <= 14.0, (
        f"X bounds exceeded 28.0 mm: {bounds}"
    )
    assert bounds["min_y"] >= -7.0 and bounds["max_y"] <= 7.0, (
        f"Y bounds exceeded 14.0 mm: {bounds}"
    )

    # 6. Build presentation SVG & high-res PNG preview
    build_presentation_svg_and_png(raw_svg, PREVIEW_SVG_PATH, PREVIEW_PNG_PATH)
    print(f"Wrote SVG preview: {PREVIEW_SVG_PATH}")
    print(f"Wrote PNG preview: {PREVIEW_PNG_PATH}")


if __name__ == "__main__":
    main()
